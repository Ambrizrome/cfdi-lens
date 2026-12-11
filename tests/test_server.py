"""In-memory tests for the MCP server."""

import pytest
from conftest import REPO_ROOT
from mcp import Client

from cfdi_lens.server import mcp


async def test_instructions_mention_pyme():
    async with Client(mcp) as client:
        assert client.instructions is not None
        assert "PYME" in client.instructions


async def test_server_name_is_cfdi_lens():
    async with Client(mcp) as client:
        assert client.server_info is not None
        assert client.server_info.name == "cfdi-lens"


async def test_server_version_matches_pyproject():
    """Fails after a version bump until the package is reinstalled (metadata is stale)."""
    tomllib = pytest.importorskip("tomllib")  # Python 3.11+
    project = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    async with Client(mcp) as client:
        assert client.server_info is not None
        assert client.server_info.version == project["project"]["version"]


EXPECTED_TOOLS = {
    "list_invoices",
    "get_invoice",
    "ar_aging",
    "summarize_period",
    "find_duplicates",
    "check_cfdi_status",
    "check_efos",
}
# Tools that reach an external service; every other tool reads only the local folder.
OPEN_WORLD_TOOLS = {"check_cfdi_status"}


async def test_every_tool_is_read_only():
    async with Client(mcp) as client:
        tools = (await client.list_tools()).tools
        assert {tool.name for tool in tools} == EXPECTED_TOOLS
        for tool in tools:
            assert tool.annotations is not None, tool.name
            assert tool.annotations.read_only_hint is True, tool.name
            assert tool.output_schema is not None, tool.name


async def test_only_the_status_check_is_open_world():
    async with Client(mcp) as client:
        tools = (await client.list_tools()).tools
        for tool in tools:
            expected = True if tool.name in OPEN_WORLD_TOOLS else None
            assert tool.annotations.open_world_hint is expected, tool.name
