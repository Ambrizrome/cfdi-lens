"""MCP server instance, tool registration and entry point."""

from mcp.server import MCPServer
from mcp.types import ToolAnnotations

from cfdi_mcp.instructions import INSTRUCTIONS

mcp = MCPServer("cfdi-mcp", instructions=INSTRUCTIONS, version="0.0.1")


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
def ping() -> str:
    """Health check. Returns "pong"."""
    return "pong"


def main() -> None:
    """Run the server over stdio."""
    mcp.run("stdio")


if __name__ == "__main__":
    main()
