"""
Protocol adapters for OpenMaris.

Provides A2A (Agent-to-Agent) and MCP (Model Context Protocol)
support for exposing agents and tools to external systems.
"""

from .a2a import AgentCard, FormalA2AClient, FormalA2AServer, MessageMonitor
from .mcp import MCPServer

# Kept from the pre-1.1.2 API.
A2AServer = FormalA2AServer

__all__ = [
    # A2A
    "FormalA2AServer",
    "FormalA2AClient",
    "MessageMonitor",
    "AgentCard",
    "A2AServer",
    # MCP
    "MCPServer",
]
