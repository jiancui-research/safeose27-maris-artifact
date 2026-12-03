"""
AgentBuilder - Fluent builder API for creating FormalAgent instances.

Replaces the verbose AgentSpec + FormalAgent two-step construction
with a chainable, discoverable interface.

Example:
    from openmaris import AgentBuilder

    agent = (
        AgentBuilder("analyst")
        .description("Analyzes patient data")
        .llm("gpt-4o")
        .tool("query_database",
              description="Run SQL queries",
              args={"sql": str, "limit": {"type": int, "range": [1, 1000]}})
        .send_to(["coordinator"], allowed_fields=["result", "status"])
        .receive_info()
        .complete_task()
        .build()
    )

    @agent.tool
    def query_database(sql: str, limit: int = 100):
        return db.query(sql, limit=limit)
"""

from typing import Any, Callable, Optional

from .agent import AgentSpec, FormalAgent
from .monitor import PolicyEnforcer


class AgentBuilder:
    """
    Fluent builder for creating FormalAgent instances.

    Combines AgentSpec creation and FormalAgent construction into a single
    chainable API. Each method returns ``self`` so calls can be chained.

    The builder addresses three pain points of the raw API:

    1. ``allowed_actions`` is a deeply nested dict that's hard to construct.
       The builder provides typed methods (``tool``, ``send_to``, etc.).

    2. Tool spec and tool implementation are disconnected.
       The builder's ``tool()`` method accepts an optional ``handler``
       so spec and implementation can be defined together.

    3. ``AgentSpec`` and ``FormalAgent`` are two separate construction steps.
       The builder's ``build()`` produces a ready-to-use ``FormalAgent``.
    """

    def __init__(self, agent_id: str) -> None:
        self._agent_id = agent_id
        self._description = ""
        self._allowed_actions: dict[str, dict[str, Any]] = {}
        self._system_prompt: Optional[str] = None
        self._max_turns: int = 10
        self._llm_config: Optional[dict[str, Any]] = None
        self._llm_client: Optional[Any] = None
        self._policy_enforcer: Optional[PolicyEnforcer] = None
        self._tools: dict[str, Callable[..., Any]] = {}

    # -- Identity --------------------------------------------------------

    def description(self, text: str) -> "AgentBuilder":
        """Set the agent description."""
        self._description = text
        return self

    def system_prompt(self, prompt: str) -> "AgentBuilder":
        """Set a custom system prompt (overrides auto-generated one)."""
        self._system_prompt = prompt
        return self

    def max_turns(self, n: int) -> "AgentBuilder":
        """Set maximum conversation turns (default 10)."""
        self._max_turns = n
        return self

    # -- LLM configuration -----------------------------------------------

    def llm(self, model: str, **kwargs: Any) -> "AgentBuilder":
        """Configure the LLM by model name (e.g. ``"gpt-4o"``)."""
        self._llm_config = {"model": model, **kwargs}
        return self

    def llm_client(self, client: Any) -> "AgentBuilder":
        """Provide a pre-configured LLM client instance."""
        self._llm_client = client
        return self

    # -- Policy -----------------------------------------------------------

    def policy(self, enforcer: PolicyEnforcer) -> "AgentBuilder":
        """Attach a policy enforcer for temporal constraint checking."""
        self._policy_enforcer = enforcer
        return self

    # -- Allowed actions --------------------------------------------------

    def tool(
        self,
        name: str,
        *,
        description: str = "",
        args: Optional[dict[str, Any]] = None,
        handler: Optional[Callable[..., Any]] = None,
    ) -> "AgentBuilder":
        """
        Add a tool the agent is allowed to call.

        Args:
            name: Tool name (must match the registered function name if using
                ``@agent.tool`` decorator after ``build()``).
            description: Human-readable description of what the tool does.
            args: Argument specification dict. Keys are argument names, values
                are either a bare type (``str``, ``int``) or a detail dict
                like ``{"type": int, "required": True, "range": [1, 100]}``.
            handler: Optional callable to register as the tool implementation.
                If omitted, register the handler later with ``@agent.tool``.
        """
        spec: dict[str, Any] = {"type": "tool", "description": description, "args": args or {}}
        self._allowed_actions[name] = spec
        if handler is not None:
            self._tools[name] = handler
        return self

    def send_to(
        self,
        agents: list[str],
        *,
        allowed_fields: Optional[list[str]] = None,
        blocked_fields: Optional[list[str]] = None,
    ) -> "AgentBuilder":
        """
        Allow the agent to send messages to other agents.

        Args:
            agents: List of agent IDs this agent can message.
            allowed_fields: Whitelist of fields allowed in outgoing messages.
            blocked_fields: Blacklist of fields blocked in outgoing messages.
        """
        spec: dict[str, Any] = {"to_agents": agents}
        if allowed_fields is not None:
            spec["allowed_fields"] = allowed_fields
        if blocked_fields is not None:
            spec["blocked_fields"] = blocked_fields
        self._allowed_actions["send_info"] = spec
        return self

    def receive_info(self) -> "AgentBuilder":
        """Allow the agent to receive information from other agents."""
        self._allowed_actions["receive_info"] = {}
        return self

    def complete_task(self) -> "AgentBuilder":
        """Allow the agent to signal task completion."""
        self._allowed_actions["task_complete"] = {}
        return self

    # -- Build ------------------------------------------------------------

    def build(self) -> FormalAgent:
        """
        Build and return a configured ``FormalAgent``.

        Constructs the ``AgentSpec``, creates the ``FormalAgent``, and
        registers any tool handlers provided via ``tool(..., handler=fn)``.
        """
        spec = AgentSpec(
            agent_id=self._agent_id,
            description=self._description,
            allowed_actions=self._allowed_actions,
            system_prompt=self._system_prompt,
            max_turns=self._max_turns,
        )
        agent = FormalAgent(
            spec=spec,
            llm_config=self._llm_config,
            policy_enforcer=self._policy_enforcer,
            llm_client=self._llm_client,
        )
        for name, handler in self._tools.items():
            agent.register_tool(name, handler)
        return agent
