"""
MCP Server implementation.

Exposes FormalAgent tools via Model Context Protocol.
All tool calls go through the reference monitor for verification.
"""

import json
from typing import TYPE_CHECKING, Any, Optional

if TYPE_CHECKING:
    from ...agent import FormalAgent


class MCPServer:
    """
    MCP Server for exposing agent tools.

    Implements the Model Context Protocol to expose verified tools
    to MCP clients like Claude Desktop.

    All tool invocations go through the FormalAgent's reference
    monitor, ensuring policy compliance.

    Requires: pip install openmaris[mcp]

    Example:
        agent = FormalAgent(spec=spec, llm_config={...})

        @agent.tool
        def query_data(sql: str) -> list:
            return db.query(sql)

        server = MCPServer(agent)
        server.run()

        # Add to Claude Desktop config:
        # {
        #   "mcpServers": {
        #     "my_agent": {
        #       "command": "python",
        #       "args": ["my_server.py"]
        #     }
        #   }
        # }
    """

    def __init__(
        self,
        agent: "FormalAgent",
        name: Optional[str] = None,
        description: Optional[str] = None,
    ):
        """
        Initialize MCP server.

        Args:
            agent: FormalAgent to expose
            name: Server name (defaults to agent_id)
            description: Server description
        """
        self.agent = agent
        self.name = name or agent.agent_id
        self.description = description or agent.spec.description

        # MCP server instance (created on run)
        self._server = None

    def _get_tool_schemas(self) -> list[dict]:
        """Generate MCP tool schemas from agent spec."""
        schemas = []

        for tool_name in self.agent.spec.get_tool_names():
            spec = self.agent.spec.get_action_spec(tool_name)
            if not spec:
                continue

            # Build input schema
            properties = {}
            required = []

            if "args" in spec:
                for arg_name, arg_spec in spec["args"].items():
                    if isinstance(arg_spec, dict):
                        arg_type = arg_spec.get("type", str)
                        if arg_spec.get("required"):
                            required.append(arg_name)
                        description = arg_spec.get("description", "")
                    else:
                        arg_type = arg_spec
                        description = ""

                    type_map = {
                        str: "string",
                        int: "integer",
                        float: "number",
                        bool: "boolean",
                        list: "array",
                        dict: "object",
                    }
                    json_type = type_map.get(arg_type, "string")

                    properties[arg_name] = {"type": json_type}
                    if description:
                        properties[arg_name]["description"] = description

            schemas.append({
                "name": tool_name,
                "description": spec.get("description", f"Execute {tool_name}"),
                "inputSchema": {
                    "type": "object",
                    "properties": properties,
                    "required": required,
                },
            })

        return schemas

    async def _handle_tool_call(self, name: str, arguments: dict) -> Any:
        """
        Handle a tool call through the reference monitor.

        Args:
            name: Tool name
            arguments: Tool arguments

        Returns:
            Tool result or error message
        """
        success, result = self.agent.execute_tool(name, arguments)

        if not success:
            # Return error as text for MCP
            return {"error": str(result)}

        return result

    def run(self) -> None:
        """
        Start the MCP server.

        Runs the server using stdio transport (standard for MCP).
        """
        try:
            from mcp.server import Server
            from mcp.server.stdio import stdio_server
            from mcp.types import TextContent, Tool
        except ImportError:
            raise ImportError(
                "mcp package required for MCP server. "
                "Install with: pip install openmaris[mcp]"
            )

        import asyncio

        # Create MCP server
        server = Server(self.name)

        # Register tool list handler
        @server.list_tools()
        async def list_tools() -> list[Tool]:
            schemas = self._get_tool_schemas()
            return [
                Tool(
                    name=s["name"],
                    description=s["description"],
                    inputSchema=s["inputSchema"],
                )
                for s in schemas
            ]

        # Register tool call handler
        @server.call_tool()
        async def call_tool(name: str, arguments: dict) -> list[TextContent]:
            result = await self._handle_tool_call(name, arguments)

            if isinstance(result, dict) and "error" in result:
                return [TextContent(type="text", text=f"Error: {result['error']}")]

            # Convert result to text
            if isinstance(result, (dict, list)):
                text = json.dumps(result, indent=2)
            else:
                text = str(result)

            return [TextContent(type="text", text=text)]

        self._server = server

        # Run with stdio transport
        async def main():
            async with stdio_server() as (read_stream, write_stream):
                await server.run(
                    read_stream,
                    write_stream,
                    server.create_initialization_options(),
                )

        asyncio.run(main())

    def run_test(self, tool_name: str, arguments: dict) -> Any:
        """
        Test a tool call (for testing without running server).

        Args:
            tool_name: Tool name
            arguments: Tool arguments

        Returns:
            Tool result
        """
        import asyncio

        return asyncio.run(self._handle_tool_call(tool_name, arguments))

    def get_config(self, command: str = "python", script_path: str = "server.py") -> dict:
        """
        Generate Claude Desktop MCP configuration.

        Args:
            command: Python command to use
            script_path: Path to server script

        Returns:
            Configuration dict for Claude Desktop
        """
        return {
            "mcpServers": {
                self.name: {
                    "command": command,
                    "args": [script_path],
                }
            }
        }

    def __repr__(self) -> str:
        tools = self.agent.spec.get_tool_names()
        return f"MCPServer(name={self.name!r}, tools={tools})"
