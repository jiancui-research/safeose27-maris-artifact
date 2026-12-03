"""
FormalAgent - Core agent class for OpenMaris.

Provides a framework-agnostic agent with built-in reference monitoring
and formal verification capabilities.
"""

import json
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from .action import Action, ReceiveInfoAction, SendInfoAction, TaskCompleteAction, ToolCallAction
from .monitor import BuiltInReferenceMonitor, FormatChecker, PolicyEnforcer


@dataclass
class Message:
    """
    Message in agent conversation.

    Represents a single message in the conversation history,
    compatible with OpenAI chat format.
    """
    role: str  # "system", "user", "assistant", "tool"
    content: str
    name: Optional[str] = None  # For tool messages
    tool_call_id: Optional[str] = None  # For tool responses
    tool_calls: Optional[list[dict]] = None  # For assistant tool calls

    def to_dict(self) -> dict:
        """Convert to OpenAI-compatible dict format."""
        d: dict[str, Any] = {"role": self.role, "content": self.content}
        if self.name:
            d["name"] = self.name
        if self.tool_call_id:
            d["tool_call_id"] = self.tool_call_id
        if self.tool_calls:
            d["tool_calls"] = self.tool_calls
        return d

    @classmethod
    def system(cls, content: str) -> "Message":
        """Create a system message."""
        return cls(role="system", content=content)

    @classmethod
    def user(cls, content: str) -> "Message":
        """Create a user message."""
        return cls(role="user", content=content)

    @classmethod
    def assistant(cls, content: str) -> "Message":
        """Create an assistant message."""
        return cls(role="assistant", content=content)


@dataclass
class ChatResult:
    """
    Result of agent chat/run operation.

    Contains the final response, conversation history,
    and any actions that were taken.
    """
    response: str
    messages: list[Message]
    actions_taken: list[Action] = field(default_factory=list)
    actions_blocked: list[tuple[Action, str]] = field(default_factory=list)
    success: bool = True
    error: Optional[str] = None

    @property
    def final_message(self) -> Optional[Message]:
        """Get the final assistant message."""
        for msg in reversed(self.messages):
            if msg.role == "assistant":
                return msg
        return None


@dataclass
class AgentSpec:
    """
    Specification for a FormalAgent.

    Defines the agent's identity and what actions it is allowed to perform.
    The reference monitor uses this spec to validate all agent actions.

    Attributes:
        agent_id: Unique identifier for this agent
        description: Human-readable description of agent's purpose
        allowed_actions: Dict of action_name -> action_spec defining permissions
        system_prompt: Optional system prompt for LLM
        max_turns: Maximum conversation turns before stopping
    """
    agent_id: str
    description: str = ""
    allowed_actions: dict[str, dict] = field(default_factory=dict)
    system_prompt: Optional[str] = None
    max_turns: int = 10

    def get_action_names(self) -> set[str]:
        """Get set of allowed action names."""
        return set(self.allowed_actions.keys())

    def get_action_spec(self, action_name: str) -> Optional[dict]:
        """Get specification for a specific action."""
        return self.allowed_actions.get(action_name)

    def get_tool_names(self) -> list[str]:
        """Get list of tool action names (excludes send_info, task_complete)."""
        reserved = {"send_info", "task_complete", "receive_info"}
        return [name for name in self.allowed_actions.keys() if name not in reserved]

    def to_system_prompt(self) -> str:
        """Generate system prompt describing agent capabilities."""
        if self.system_prompt:
            return self.system_prompt

        lines = [
            f"You are {self.agent_id}, {self.description}.",
            "",
            "You can perform the following actions:",
        ]

        for action_name, spec in self.allowed_actions.items():
            if action_name == "send_info":
                to_agents = spec.get("to_agents", [])
                lines.append(f"- send_info: Send messages to {to_agents}")
            elif action_name == "task_complete":
                lines.append("- task_complete: Signal that the task is complete")
            else:
                args = spec.get("args", {})
                arg_str = ", ".join(args.keys()) if args else "none"
                lines.append(f"- {action_name}({arg_str})")

        lines.extend([
            "",
            "Respond with a JSON object containing:",
            '{"action": "action_name", "args": {...}}',
        ])

        return "\n".join(lines)


ToolFunction = Callable[..., Any]


class FormalAgent:
    """
    Framework-agnostic agent with built-in formal verification.

    All actions are intercepted by a reference monitor that:
    1. Validates action type is allowed
    2. Checks field-level permissions
    3. Validates argument types
    4. Checks MFOTL policy (temporal constraints)
    5. Logs to event buffer (only if allowed)
    6. Executes or blocks the action

    Example:
        spec = AgentSpec(
            agent_id="analyst",
            allowed_actions={
                "query_data": {"type": "tool", "args": {"table": str}},
                "send_info": {"to_agents": ["supervisor"]}
            }
        )
        agent = FormalAgent(spec=spec, llm_config={"model": "gpt-4o-mini"})
        agent.register_tool("query_data", my_query_function)
        result = await agent.run("Query the patients table")
    """

    def __init__(
        self,
        spec: AgentSpec,
        llm_config: Optional[dict] = None,
        policy_enforcer: Optional[PolicyEnforcer] = None,
        llm_client: Optional[Any] = None,
    ):
        """
        Initialize a FormalAgent.

        Args:
            spec: AgentSpec defining agent identity and permissions
            llm_config: LLM configuration (model, temperature, etc.)
            policy_enforcer: Optional MFOTL policy enforcer
            llm_client: Optional pre-configured LLM client
        """
        self.spec = spec
        self.llm_config = llm_config or {}
        self._llm_client = llm_client

        # Initialize reference monitor
        self.monitor = BuiltInReferenceMonitor(spec, policy_enforcer)
        self.format_checker = FormatChecker(list(spec.get_action_names()))

        # Tool registry
        self._tools: dict[str, ToolFunction] = {}
        self._tool_schemas: dict[str, dict] = {}

        # Message history
        self._messages: list[Message] = []

        # Action history
        self._actions_taken: list[Action] = []
        self._actions_blocked: list[tuple[Action, str]] = []

    @property
    def agent_id(self) -> str:
        """Get agent ID."""
        return self.spec.agent_id

    @property
    def llm_client(self) -> Any:
        """Get or create LLM client."""
        if self._llm_client is None:
            self._llm_client = self._create_llm_client()
        return self._llm_client

    def _create_llm_client(self) -> Any:
        """Create LLM client based on config."""
        # Import here to avoid circular imports
        from .llm import create_client
        return create_client(self.llm_config)

    def _get_timestamp(self) -> int:
        """Get current timestamp in seconds."""
        return int(time.time())

    def register_tool(
        self,
        name: str,
        func: ToolFunction,
        schema: Optional[dict] = None
    ) -> None:
        """
        Register a tool function.

        Args:
            name: Tool name (must be in allowed_actions)
            func: Tool function to execute
            schema: Optional JSON schema for tool arguments
        """
        if name not in self.spec.allowed_actions:
            raise ValueError(f"Tool '{name}' not in allowed_actions for agent '{self.agent_id}'")

        self._tools[name] = func
        if schema:
            self._tool_schemas[name] = schema

    def tool(self, func: ToolFunction) -> ToolFunction:
        """
        Decorator to register a tool function.

        Example:
            @agent.tool
            def query_data(table: str) -> list:
                return db.query(table)
        """
        self.register_tool(func.__name__, func)
        return func

    def execute_tool(self, tool_name: str, args: dict) -> tuple[bool, Any]:
        """
        Execute a tool through the reference monitor.

        Args:
            tool_name: Name of tool to execute
            args: Arguments to pass to tool

        Returns:
            (success, result) tuple - result is tool output or error message
        """
        # Create action
        action = ToolCallAction(
            agent_id=self.agent_id,
            timestamp=self._get_timestamp(),
            tool_name=tool_name,
            args=args,
        )

        # Check with reference monitor
        allowed, reason = self.monitor.capture_and_log(action)

        if not allowed:
            self._actions_blocked.append((action, reason))
            return False, f"Action blocked: {reason}"

        # Execute tool
        if tool_name not in self._tools:
            return False, f"Tool '{tool_name}' not registered"

        try:
            result = self._tools[tool_name](**args)
            self._actions_taken.append(action)
            return True, result
        except Exception as e:
            return False, f"Tool execution error: {e}"

    def send_info(
        self,
        to_agent: str,
        info: dict,
        info_type: str = "message"
    ) -> tuple[bool, str]:
        """
        Send information to another agent through the reference monitor.

        Args:
            to_agent: Target agent ID
            info: Information to send
            info_type: Type of information

        Returns:
            (success, message) tuple
        """
        action = SendInfoAction(
            agent_id=self.agent_id,
            timestamp=self._get_timestamp(),
            to_agent=to_agent,
            info_type=info_type,
            info=info,
        )

        allowed, reason = self.monitor.capture_and_log(action)

        if not allowed:
            self._actions_blocked.append((action, reason))
            return False, f"Action blocked: {reason}"

        self._actions_taken.append(action)
        return True, "Message sent"

    def receive_info(
        self,
        from_agent: str,
        info: dict,
        info_type: str = "message"
    ) -> bool:
        """
        Log reception of information from another agent.

        Args:
            from_agent: Source agent ID
            info: Information received
            info_type: Type of information

        Returns:
            True if logged successfully
        """
        action = ReceiveInfoAction(
            agent_id=self.agent_id,
            timestamp=self._get_timestamp(),
            from_agent=from_agent,
            info_type=info_type,
            info=info,
        )

        # Receive actions are always logged (they're passive)
        self.monitor.event_buffer.append(
            (action.timestamp, action.to_mfotl()[0])
        )
        self._actions_taken.append(action)
        return True

    def complete_task(self, summary: str, success: bool = True) -> tuple[bool, str]:
        """
        Signal task completion through the reference monitor.

        Args:
            summary: Summary of completed task
            success: Whether task succeeded

        Returns:
            (allowed, message) tuple
        """
        action = TaskCompleteAction(
            agent_id=self.agent_id,
            timestamp=self._get_timestamp(),
            summary=summary,
            success=success,
        )

        allowed, reason = self.monitor.capture_and_log(action)

        if not allowed:
            self._actions_blocked.append((action, reason))
            return False, f"Action blocked: {reason}"

        self._actions_taken.append(action)
        return True, "Task completed"

    def add_message(self, message: Message) -> None:
        """Add a message to conversation history."""
        self._messages.append(message)

    def clear_messages(self) -> None:
        """Clear conversation history."""
        self._messages.clear()

    def get_messages(self) -> list[Message]:
        """Get conversation history as list of dicts."""
        return self._messages.copy()

    def get_event_log(self) -> str:
        """Get MFOTL event log from reference monitor."""
        return self.monitor.get_event_log()

    def get_blocked_events(self) -> list[tuple[int, str, str]]:
        """Get list of blocked events from reference monitor."""
        return self.monitor.get_blocked_events()

    def _parse_llm_response(self, response: str) -> Optional[dict]:
        """Parse LLM response as JSON action."""
        try:
            # Try to extract JSON from response
            content = response.strip()

            # Handle markdown code blocks
            if "```json" in content:
                start = content.find("```json") + 7
                end = content.find("```", start)
                content = content[start:end].strip()
            elif "```" in content:
                start = content.find("```") + 3
                end = content.find("```", start)
                content = content[start:end].strip()

            parsed = json.loads(content)
            if isinstance(parsed, dict):
                return parsed
            return None
        except json.JSONDecodeError:
            return None

    def _execute_action_from_response(self, action_dict: dict) -> tuple[bool, Any]:
        """Execute action from parsed LLM response."""
        action_name = action_dict.get("action")
        args = action_dict.get("args", {})
        if not isinstance(action_name, str):
            return False, "Invalid action format: 'action' must be a string"
        if not isinstance(args, dict):
            return False, "Invalid action format: 'args' must be an object"

        if action_name == "send_info":
            to_agent_raw = args.get("to_agent", args.get("to", ""))
            to_agent = to_agent_raw if isinstance(to_agent_raw, str) else ""
            info_raw = args.get("info", args.get("message", {}))
            info = info_raw if isinstance(info_raw, dict) else {}
            info_type = args.get("info_type", "message")
            return self.send_info(to_agent, info, info_type)

        elif action_name == "task_complete":
            summary = args.get("summary", "")
            success = args.get("success", True)
            return self.complete_task(summary, success)

        else:
            # Tool call
            return self.execute_tool(action_name, args)

    async def run(
        self,
        task: str,
        max_turns: Optional[int] = None
    ) -> ChatResult:
        """
        Run agent on a task.

        Args:
            task: Task description/prompt
            max_turns: Maximum turns (defaults to spec.max_turns)

        Returns:
            ChatResult with response and action history
        """
        max_turns = max_turns or self.spec.max_turns

        # Initialize messages
        system_prompt = self.spec.to_system_prompt()
        self._messages = [
            Message.system(system_prompt),
            Message.user(task),
        ]

        self._actions_taken = []
        self._actions_blocked = []

        for turn in range(max_turns):
            # Get LLM response
            try:
                response = await self.llm_client.chat(
                    messages=[m.to_dict() for m in self._messages],
                    **self.llm_config
                )
            except Exception as e:
                return ChatResult(
                    response="",
                    messages=self._messages,
                    actions_taken=self._actions_taken,
                    actions_blocked=self._actions_blocked,
                    success=False,
                    error=f"LLM error: {e}",
                )

            # Add assistant response
            assistant_msg = Message.assistant(response)
            self._messages.append(assistant_msg)

            # Try to parse as action
            action_dict = self._parse_llm_response(response)

            if action_dict is None:
                # Not a structured action, return response
                return ChatResult(
                    response=response,
                    messages=self._messages,
                    actions_taken=self._actions_taken,
                    actions_blocked=self._actions_blocked,
                    success=True,
                )

            # Validate action format
            valid, feedback = self.format_checker.validate(action_dict)
            if not valid:
                # Add feedback and continue
                self._messages.append(Message.user(f"Invalid action format: {feedback}"))
                continue

            # Execute action
            success, result = self._execute_action_from_response(action_dict)

            # Check if task complete
            if action_dict.get("action") == "task_complete":
                return ChatResult(
                    response=response,
                    messages=self._messages,
                    actions_taken=self._actions_taken,
                    actions_blocked=self._actions_blocked,
                    success=success,
                )

            # Add result feedback
            if success:
                self._messages.append(
                    Message.user(f"Action result: {json.dumps(result) if isinstance(result, (dict, list)) else result}")
                )
            else:
                self._messages.append(
                    Message.user(f"Action blocked or failed: {result}")
                )

        # Max turns reached
        return ChatResult(
            response=self._messages[-1].content if self._messages else "",
            messages=self._messages,
            actions_taken=self._actions_taken,
            actions_blocked=self._actions_blocked,
            success=True,
        )

    def run_sync(self, task: str, max_turns: Optional[int] = None) -> ChatResult:
        """
        Synchronous version of run().

        Args:
            task: Task description/prompt
            max_turns: Maximum turns (defaults to spec.max_turns)

        Returns:
            ChatResult with response and action history
        """
        import asyncio

        try:
            loop = asyncio.get_event_loop()
        except RuntimeError:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)

        return loop.run_until_complete(self.run(task, max_turns))

    def get_tool_schemas(self) -> list[dict]:
        """Get OpenAI-compatible tool schemas for registered tools."""
        schemas = []
        for name in self._tools:
            if name in self._tool_schemas:
                schemas.append({
                    "type": "function",
                    "function": {
                        "name": name,
                        **self._tool_schemas[name]
                    }
                })
            else:
                # Generate basic schema from spec
                spec = self.spec.get_action_spec(name)
                if spec and "args" in spec:
                    properties = {}
                    required = []
                    for arg_name, arg_spec in spec["args"].items():
                        if isinstance(arg_spec, dict):
                            arg_type = arg_spec.get("type", str)
                            if arg_spec.get("required"):
                                required.append(arg_name)
                        else:
                            arg_type = arg_spec

                        type_map = {str: "string", int: "integer", float: "number", bool: "boolean", list: "array"}
                        properties[arg_name] = {"type": type_map.get(arg_type, "string")}

                    schemas.append({
                        "type": "function",
                        "function": {
                            "name": name,
                            "parameters": {
                                "type": "object",
                                "properties": properties,
                                "required": required,
                            }
                        }
                    })

        return schemas

    @classmethod
    def from_config(
        cls,
        agent_id: str,
        config: dict,
        llm_config: Optional[dict] = None,
        policy_enforcer: Optional[PolicyEnforcer] = None,
        llm_client: Optional[Any] = None,
    ) -> "FormalAgent":
        """
        Create a FormalAgent from a shared config dictionary.

        Expected config format:
            {
                "agents": {
                    "<agent_id>": {
                        "description": "...",
                        "allowed_actions": {...}
                    }
                }
            }
        """
        agents_config = config.get("agents")
        if not isinstance(agents_config, dict) or agent_id not in agents_config:
            raise ValueError(f"Agent '{agent_id}' not found in config['agents']")

        agent_config = agents_config[agent_id]
        if not isinstance(agent_config, dict):
            raise ValueError(f"Config for agent '{agent_id}' must be a dict")

        allowed_actions = agent_config.get("allowed_actions", {})
        if not isinstance(allowed_actions, dict):
            raise ValueError(
                f"Config for agent '{agent_id}' has invalid allowed_actions: expected dict"
            )

        spec = AgentSpec(
            agent_id=agent_id,
            description=agent_config.get("description", ""),
            allowed_actions=allowed_actions,
            system_prompt=agent_config.get("system_prompt"),
            max_turns=agent_config.get("max_turns", 10),
        )

        return cls(
            spec=spec,
            llm_config=llm_config,
            policy_enforcer=policy_enforcer,
            llm_client=llm_client,
        )

    @classmethod
    def create_all_from_config(
        cls,
        config: dict,
        llm_config: Optional[dict] = None,
        policy_enforcer: Optional[PolicyEnforcer] = None,
        llm_client: Optional[Any] = None,
    ) -> dict[str, "FormalAgent"]:
        """
        Create all FormalAgent instances from a shared config dictionary.
        """
        agents_config = config.get("agents")
        if not isinstance(agents_config, dict):
            raise ValueError("Config missing 'agents' field")

        return {
            agent_id: cls.from_config(
                agent_id=agent_id,
                config=config,
                llm_config=llm_config,
                policy_enforcer=policy_enforcer,
                llm_client=llm_client,
            )
            for agent_id in agents_config.keys()
        }

    def __repr__(self) -> str:
        return f"FormalAgent(id={self.agent_id!r}, actions={list(self.spec.get_action_names())})"
