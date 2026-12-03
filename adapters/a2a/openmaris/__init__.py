"""
OpenMaris - Framework-agnostic formal verification for multi-agent systems

Provides pre-execution validation using MFOTL policies with support for
A2A and MCP protocols.
"""

from .action import (
    A2AMessageAction,
    Action,
    ReceiveInfoAction,
    SendInfoAction,
    TaskCompleteAction,
    ToolCallAction,
)
from .agent import AgentSpec, ChatResult, FormalAgent, Message
from .builder import AgentBuilder
from .monitor import BuiltInReferenceMonitor, FormatChecker, PolicyEnforcer
from .policy import ActionConfig, ActionDefinition, ActionGenerator

__version__ = "0.1.0"

__all__ = [
    # Core
    "FormalAgent",
    "AgentSpec",
    "Message",
    "ChatResult",
    # Builder
    "AgentBuilder",
    # Actions
    "Action",
    "SendInfoAction",
    "ToolCallAction",
    "TaskCompleteAction",
    "ReceiveInfoAction",
    "A2AMessageAction",
    # Monitor
    "BuiltInReferenceMonitor",
    "FormatChecker",
    "PolicyEnforcer",
    # Artifact generation
    "ActionGenerator",
    "ActionDefinition",
    "ActionConfig",
]
