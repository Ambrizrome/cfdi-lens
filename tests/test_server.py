"""In-memory tests for the MCP server."""

from mcp import Client

from cfdi_mcp.server import mcp


async def test_instructions_mention_pyme():
    async with Client(mcp) as client:
        assert client.instructions is not None
        assert "PYME" in client.instructions


async def test_every_tool_is_read_only():
    # Vacuous while no tools are registered (M1a); it guards every tool from M1b on.
    async with Client(mcp) as client:
        tools = (await client.list_tools()).tools
        assert "ping" not in {tool.name for tool in tools}
        for tool in tools:
            assert tool.annotations is not None, tool.name
            assert tool.annotations.read_only_hint is True, tool.name
