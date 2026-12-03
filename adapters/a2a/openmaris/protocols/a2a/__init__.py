"""
A2A (Agent-to-Agent) Protocol support for OpenMaris.

Extends the official a2a-sdk (>=1.1.2) with an OpenMaris reference monitor, so
that every message crossing a process boundary is checked against the policy
before it has effect.

    FormalA2AServer   expose an agent over A2A; checks the inbound message and
                      the reply
    FormalA2AClient   call a remote agent; checks before the network call
    MessageMonitor    the single enforcement point all three hooks go through

Reference: https://a2a-protocol.org
"""

from a2a.types import (
    AgentCapabilities,
    AgentCard,
    AgentInterface,
    AgentSkill,
    Message,
    Task,
    TaskState,
    TaskStatus,
)

from .agent_card import generate_agent_card, message_types
from .client import (
    A2AAgentBinder,
    A2ACallError,
    FormalA2AClient,
    TaskResult,
    bind_a2a_agents,
)
from .monitor import FROM_FIELD, MessageMonitor
from .server import FormalA2AServer, FormalAgentExecutor

# Kept from the pre-1.1.2 API.
A2AServer = FormalA2AServer

__all__ = [
    # SDK types
    "AgentCard",
    "AgentSkill",
    "AgentCapabilities",
    "AgentInterface",
    "Task",
    "TaskState",
    "TaskStatus",
    "Message",
    # Server
    "FormalA2AServer",
    "FormalAgentExecutor",
    "A2AServer",
    # Client
    "FormalA2AClient",
    "A2AAgentBinder",
    "A2ACallError",
    "TaskResult",
    "bind_a2a_agents",
    # Enforcement
    "MessageMonitor",
    "FROM_FIELD",
    # Agent card
    "generate_agent_card",
    "message_types",
]
