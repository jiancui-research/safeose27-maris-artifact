"""
MCP Client for consuming external MCP tools with formal verification.

Uses the official MCP SDK to connect to MCP servers, but wraps all tool
calls through OpenMaris reference monitor for policy enforcement.

Usage:
    from openmaris import FormalAgent, AgentSpec
    from openmaris.protocols.mcp import MCPToolBinder

    # 1. Create agent with permissions for MCP tools
    spec = AgentSpec(
        agent_id="my_agent",
        allowed_actions={
            "query_database": {"type": "tool", "args": {"sql": str}},
            "read_file": {"type": "tool", "args": {"path": str}},
        }
    )
    agent = FormalAgent(spec=spec, llm_config={...})

    # 2. Bind MCP tools to agent (tools now go through reference monitor)
    binder = MCPToolBinder(agent)
    await binder.bind_stdio_server("python", ["my_mcp_server.py"])

    # 3. Use tools normally - reference monitor validates before execution
    success, result = await agent.call_mcp_tool("query_database", {"sql": "SELECT *"})
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Callable, Optional

if TYPE_CHECKING:
    from ...agent import FormalAgent


@dataclass
class BoundMCPTool:
    """
    An MCP tool bound to an agent with formal verification.

    When called, validates through reference monitor before
    calling the actual MCP server.
    """
    name: str
    description: str
    input_schema: dict
    agent: "FormalAgent"
    _call_fn: Callable  # Async function to call MCP tool

    async def __call__(self, **arguments: Any) -> tuple[bool, Any]:
        """
        Call the MCP tool through the reference monitor.

        Returns:
            (success, result) - success is False if blocked by policy
        """
        # 1. Validate through reference monitor
        success, validation_result = self.agent.execute_tool(self.name, arguments)

        if not success:
            return False, validation_result  # Policy blocked

        # 2. Call actual MCP server
        try:
            result = await self._call_fn(self.name, arguments)
            return True, result
        except Exception as e:
            return False, f"MCP call error: {e}"


class MCPToolBinder:
    """
    Binds MCP tools to a FormalAgent with formal verification.

    Connects to MCP servers using the official MCP SDK and wraps
    tool calls through the agent's reference monitor.

    Example:
        agent = FormalAgent(spec=spec, llm_config={...})
        binder = MCPToolBinder(agent)

        # Connect to stdio MCP server
        await binder.bind_stdio_server("python", ["server.py"])

        # Or connect to HTTP MCP server
        await binder.bind_http_server("http://localhost:8080")

        # Tools are now available and verified
        for name, tool in binder.tools.items():
            print(f"{name}: {tool.description}")

        # Call a tool (goes through reference monitor)
        success, result = await binder.call("query_database", sql="SELECT *")
    """

    def __init__(self, agent: "FormalAgent"):
        """
        Initialize MCP tool binder.

        Args:
            agent: FormalAgent to bind tools to
        """
        self.agent = agent
        self.tools: dict[str, BoundMCPTool] = {}
        self._session = None
        self._client = None

    async def bind_stdio_server(
        self,
        command: str,
        args: list[str],
        env: Optional[dict[str, str]] = None,
    ) -> dict[str, BoundMCPTool]:
        """
        Connect to an MCP server via stdio and bind its tools.

        Args:
            command: Command to run (e.g., "python", "node")
            args: Arguments (e.g., ["server.py"])
            env: Optional environment variables

        Returns:
            Dict of tool_name -> BoundMCPTool
        """
        try:
            from mcp import StdioServerParameters, stdio_client
            from mcp.client.session import ClientSession
        except ImportError:
            raise ImportError(
                "MCP SDK required. Install with: pip install mcp"
            )

        # Create server parameters
        server_params = StdioServerParameters(
            command=command,
            args=args,
            env=env,
        )

        # Connect to server
        read_stream, write_stream = await stdio_client(server_params).__aenter__()
        self._session = ClientSession(read_stream, write_stream)
        await self._session.initialize()

        # List and bind tools
        return await self._bind_tools_from_session()

    async def bind_http_server(
        self,
        url: str,
        headers: Optional[dict[str, str]] = None,
    ) -> dict[str, BoundMCPTool]:
        """
        Connect to an MCP server via HTTP and bind its tools.

        Args:
            url: MCP server URL
            headers: Optional HTTP headers (for auth)

        Returns:
            Dict of tool_name -> BoundMCPTool
        """
        try:
            from mcp import Client
        except ImportError:
            raise ImportError(
                "MCP SDK required. Install with: pip install mcp"
            )

        self._client = Client(url)
        await self._client.__aenter__()
        self._session = self._client.session

        return await self._bind_tools_from_session()

    async def bind_in_memory_server(self, server: Any) -> dict[str, BoundMCPTool]:
        """
        Bind tools from an in-memory MCP server (for testing).

        Args:
            server: MCPServer instance

        Returns:
            Dict of tool_name -> BoundMCPTool
        """
        try:
            from mcp import Client
        except ImportError:
            raise ImportError(
                "MCP SDK required. Install with: pip install mcp"
            )

        self._client = Client(server)
        await self._client.__aenter__()
        self._session = self._client.session

        return await self._bind_tools_from_session()

    async def _bind_tools_from_session(self) -> dict[str, BoundMCPTool]:
        """Bind tools from active MCP session."""
        if not self._session:
            raise RuntimeError("No active MCP session")

        # List available tools
        tools_result = await self._session.list_tools()

        for tool in tools_result.tools:
            # Create bound tool
            bound_tool = BoundMCPTool(
                name=tool.name,
                description=tool.description or "",
                input_schema=tool.input_schema,
                agent=self.agent,
                _call_fn=self._make_call_fn(),
            )

            self.tools[tool.name] = bound_tool

            # Register with agent if tool is in allowed_actions
            if tool.name in self.agent.spec.allowed_actions:
                # Create a sync wrapper for the MCP tool
                self.agent._tools[tool.name] = self._make_sync_wrapper(tool.name)

        return self.tools

    def _make_call_fn(self) -> Callable:
        """Create async function to call MCP tool."""
        session = self._session

        async def call_tool(name: str, arguments: dict) -> Any:
            result = await session.call_tool(name, arguments)

            # Extract result content
            if result.structured_content:
                return result.structured_content

            # Fall back to text content
            if result.content:
                texts = [c.text for c in result.content if hasattr(c, 'text')]
                return texts[0] if len(texts) == 1 else texts

            return None

        return call_tool

    def _make_sync_wrapper(self, tool_name: str) -> Callable:
        """Create sync wrapper for agent tool registration."""
        call_fn = self._make_call_fn()

        async def wrapper(**kwargs):
            return await call_fn(tool_name, kwargs)

        return wrapper

    async def call(self, tool_name: str, **arguments: Any) -> tuple[bool, Any]:
        """
        Call an MCP tool with formal verification.

        Args:
            tool_name: Name of tool to call
            **arguments: Tool arguments

        Returns:
            (success, result) tuple
        """
        if tool_name not in self.tools:
            return False, f"Tool '{tool_name}' not bound"

        return await self.tools[tool_name](**arguments)

    async def close(self):
        """Close MCP connection."""
        if self._client:
            await self._client.__aexit__(None, None, None)
        if self._session:
            # Session cleanup if needed
            pass

    def generate_allowed_actions(self) -> dict:
        """
        Generate allowed_actions dict from bound MCP tools.

        Useful for creating or updating AgentSpec.

        Returns:
            Dict suitable for AgentSpec.allowed_actions
        """
        actions = {}

        for name, tool in self.tools.items():
            # Convert JSON schema to OpenMaris arg format
            schema = tool.input_schema
            properties = schema.get("properties", {})
            required = schema.get("required", [])

            args = {}
            for prop_name, prop_schema in properties.items():
                prop_type = prop_schema.get("type", "string")

                type_map = {
                    "string": str,
                    "integer": int,
                    "number": float,
                    "boolean": bool,
                    "array": list,
                    "object": dict,
                }

                arg_spec: dict = {"type": type_map.get(prop_type, str)}

                if prop_name in required:
                    arg_spec["required"] = True

                if "description" in prop_schema:
                    arg_spec["description"] = prop_schema["description"]

                args[prop_name] = arg_spec

            actions[name] = {
                "type": "tool",
                "source": "mcp",
                "description": tool.description,
                "args": args,
            }

        return actions

    def __repr__(self) -> str:
        return f"MCPToolBinder(tools={list(self.tools.keys())})"


# Convenience function for quick binding
async def bind_mcp_tools(
    agent: "FormalAgent",
    command: str,
    args: list[str],
) -> MCPToolBinder:
    """
    Convenience function to bind MCP tools to an agent.

    Example:
        binder = await bind_mcp_tools(agent, "python", ["server.py"])
        success, result = await binder.call("my_tool", arg1="value")
    """
    binder = MCPToolBinder(agent)
    await binder.bind_stdio_server(command, args)
    return binder
