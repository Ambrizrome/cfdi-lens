"""MCP server instance, tool registration and entry point."""

from mcp.server import MCPServer

from cfdi_mcp.instructions import INSTRUCTIONS

mcp = MCPServer("cfdi-mcp", instructions=INSTRUCTIONS, version="0.0.1")


def main() -> None:
    """Run the server over stdio."""
    mcp.run("stdio")


if __name__ == "__main__":
    main()
