"""In-memory tests for the MCP server."""

from mcp import Client

from cfdi_mcp.server import mcp


async def test_instructions_mention_pyme():
    async with Client(mcp) as client:
        assert client.instructions is not None
        assert "PYME" in client.instructions


EXPECTED_TOOLS = {
    "list_invoices",
    "get_invoice",
    "ar_aging",
    "summarize_period",
    "find_duplicates",
}


async def test_every_tool_is_read_only():
    async with Client(mcp) as client:
        tools = (await client.list_tools()).tools
        assert {tool.name for tool in tools} == EXPECTED_TOOLS
        for tool in tools:
            assert tool.annotations is not None, tool.name
            assert tool.annotations.read_only_hint is True, tool.name
            assert tool.output_schema is not None, tool.name
