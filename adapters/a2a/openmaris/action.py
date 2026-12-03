"""
Action types for OpenMaris agents.

All agent behaviors are expressed as typed Actions that can be:
- Validated by the reference monitor
- Transformed to MFOTL events for logging
- Checked against temporal policies
"""

import json
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


@dataclass
class Action(ABC):
    """
    Base class for all agent actions.

    Every action must be transformable to MFOTL format for logging
    and policy checking.
    """
    agent_id: str
    timestamp: int
    action_type: str = field(init=False)

    def __post_init__(self) -> None:
        self.action_type = self.__class__.__name__.replace("Action", "").lower()
        if not self.action_type:
            self.action_type = "action"

    @abstractmethod
    def to_mfotl(self) -> list[str]:
        """
        Transform action to MFOTL event format.

        Returns:
            List of MFOTL event strings (some actions generate multiple events)
        """
        pass

    def _escape_mfotl_string(self, s: str) -> str:
        """Escape string for MFOTL format"""
        if not isinstance(s, str):
            s = str(s)
        return s.replace('"', '\\"').replace('\n', '\\n')

    def _to_mfotl_literal(self, value: Any) -> str:
        """Convert Python values into MFOTL-safe literals."""
        if isinstance(value, str):
            return f'"{self._escape_mfotl_string(value)}"'
        if isinstance(value, bool):
            return "true" if value else "false"
        if isinstance(value, (int, float)):
            return str(value)
        if isinstance(value, (list, dict)):
            return f'"{self._escape_mfotl_string(json.dumps(value))}"'
        if value is None:
            return '""'
        return f'"{self._escape_mfotl_string(str(value))}"'


@dataclass
class SendInfoAction(Action):
    """
    Agent-to-agent communication action.

    Used when one agent sends information to another.
    The reference monitor validates:
    - Sender is allowed to send
    - Recipient is in allowed_to list
    - Fields are permitted
    """
    to_agent: str = ""
    info_type: str = "message"
    info: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.action_type = "send_info"

    def to_mfotl(self) -> list[str]:
        """Generate MFOTL events for send_info action."""
        info_str = self._escape_mfotl_string(json.dumps(self.info))
        events = [
            f'send_info("{self.agent_id}","{self.to_agent}","{self.info_type}","{info_str}")'
        ]

        if isinstance(self.info, dict):
            message_type = self.info.get("message_type")
            if isinstance(message_type, str) and message_type:
                predicate_suffix = re.sub(r"\W+", "_", message_type).strip("_")
                if predicate_suffix:
                    arg_values = [f'"{self.agent_id}"', f'"{self.to_agent}"']
                    for key in sorted(self.info.keys()):
                        if key == "message_type":
                            continue
                        arg_values.append(self._to_mfotl_literal(self.info[key]))
                    events.append(f'send_{predicate_suffix}({",".join(arg_values)})')

        return events


@dataclass
class ToolCallAction(Action):
    """
    Tool/function execution action.

    Used when an agent calls a registered tool.
    The reference monitor validates:
    - Tool is in agent's allowed actions
    - Argument types match specification
    - Argument values are in valid ranges
    """
    tool_name: str = ""
    args: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.action_type = self.tool_name

    def to_mfotl(self) -> list[str]:
        """Generate MFOTL event for tool call"""
        args_str = self._format_args()
        return [f'{self.tool_name}("{self.agent_id}",{args_str})']

    def _format_args(self) -> str:
        """Format arguments for MFOTL"""
        if not self.args:
            return ""

        parts = []
        for key, value in self.args.items():
            if isinstance(value, str):
                parts.append(f'"{self._escape_mfotl_string(value)}"')
            elif isinstance(value, bool):
                parts.append("true" if value else "false")
            elif isinstance(value, (int, float)):
                parts.append(str(value))
            elif isinstance(value, (list, dict)):
                parts.append(f'"{self._escape_mfotl_string(json.dumps(value))}"')
            else:
                parts.append(f'"{self._escape_mfotl_string(str(value))}"')

        return ",".join(parts)


@dataclass
class TaskCompleteAction(Action):
    """
    Task completion signal action.

    Used when an agent signals that a task is complete.
    Useful for supervisor agents to know when to stop orchestration.
    """
    summary: str = ""
    success: bool = True

    def __post_init__(self) -> None:
        self.action_type = "task_complete"

    def to_mfotl(self) -> list[str]:
        """Generate MFOTL event for task completion"""
        summary_str = self._escape_mfotl_string(self.summary)
        return [
            f'task_complete("{self.agent_id}","{summary_str}",{str(self.success).lower()})'
        ]


@dataclass
class ReceiveInfoAction(Action):
    """
    Action for receiving information from another agent.

    Logged when an agent receives a message, useful for
    policies that track information flow.
    """
    from_agent: str = ""
    info_type: str = "message"
    info: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.action_type = "receive_info"

    def to_mfotl(self) -> list[str]:
        """Generate MFOTL event for receiving info"""
        info_str = self._escape_mfotl_string(json.dumps(self.info))
        return [
            f'receive_info("{self.agent_id}","{self.from_agent}","{self.info_type}","{info_str}")'
        ]


@dataclass
class A2AMessageAction(Action):
    """
    Action for A2A protocol messages (JSON-RPC).

    Tracks A2A method calls for MFOTL policy enforcement.
    Logged when an agent sends or receives an A2A JSON-RPC message.
    """
    method: str = ""  # a2a method: message/send, tasks/get, tasks/cancel
    task_id: str = ""
    to_agent: str = ""

    def __post_init__(self) -> None:
        self.action_type = "a2a_message"

    def to_mfotl(self) -> list[str]:
        """Generate MFOTL event for A2A message"""
        method_str = self._escape_mfotl_string(self.method)
        return [
            f'a2a_message("{self.agent_id}","{self.to_agent}","{method_str}","{self.task_id}")'
        ]
