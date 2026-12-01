"""In-memory tests for the MCP server."""

from mcp import Client

from cfdi_mcp.server import mcp


async def test_instructions_mention_pyme():
    async with Client(mcp) as client:
        assert client.instructions is not None
        assert "PYME" in client.instructions


async def test_ping_returns_pong():
    async with Client(mcp) as client:
        result = await client.call_tool("ping", {})
        assert result.is_error is False
        assert result.content[0].text == "pong"


async def test_ping_is_read_only():
    async with Client(mcp) as client:
        tools = (await client.list_tools()).tools
        ping = next(t for t in tools if t.name == "ping")
        assert ping.annotations is not None
        assert ping.annotations.read_only_hint is True
