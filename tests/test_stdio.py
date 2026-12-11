"""Start the real server over stdio, as .mcp.json does, and call tools on the synthetic data.

The server subprocess gets a network guard: a sitecustomize module, in a temporary folder
added to PYTHONPATH only here, makes every real DNS lookup or socket connection fail and
writes a line to a log. The test checks that the guard was loaded and never had to block.
"""

import subprocess
import sys
from pathlib import Path

import anyio
from conftest import SYNTHETIC_DIR
from mcp import Client
from mcp.client.stdio import StdioServerParameters, stdio_client

from cfdi_lens.messages import tool_message

SEVEN_TOOLS = {
    "list_invoices",
    "get_invoice",
    "summarize_period",
    "find_duplicates",
    "ar_aging",
    "check_efos",
    "check_cfdi_status",
}
TIME_LIMIT_SECONDS = 10

GUARD = '''\
"""Test-only network guard for a cfdi-lens server subprocess (tests/test_stdio.py)."""
import os
import socket

_LOG = os.environ["CFDI_TEST_NETWORK_GUARD_LOG"]


def _write(line):
    with open(_LOG, "a", encoding="utf-8") as log:
        log.write(line + "\\n")


def _refuse(*args, **kwargs):
    _write("blocked")
    raise OSError("network disabled for this test")


socket.socket.connect = _refuse
socket.socket.connect_ex = _refuse
socket.create_connection = _refuse
socket.getaddrinfo = _refuse
_write("loaded")
'''


def server_command() -> tuple[str, list[str]]:
    """The cfdi-lens entry point that .mcp.json runs, or python -m as a fallback."""
    script = Path(sys.executable).with_name("cfdi-lens")
    if script.exists():
        return str(script), []
    return sys.executable, ["-m", "cfdi_lens.server"]


def guarded_env(tmp_path, expected) -> tuple[dict[str, str], Path]:
    guard_dir = tmp_path / "guard"
    guard_dir.mkdir()
    (guard_dir / "sitecustomize.py").write_text(GUARD, encoding="utf-8")
    log = tmp_path / "guard.log"
    env = {
        "PYTHONPATH": str(guard_dir),
        "CFDI_TEST_NETWORK_GUARD_LOG": str(log),
        "CFDI_DATA_DIR": str(SYNTHETIC_DIR),
        "CFDI_OWN_RFC": expected["own_rfc"],
        "CFDI_CACHE_DIR": str(tmp_path / "cache"),
        "CFDI_ENABLE_STATUS_CHECK": "0",
    }
    return env, log


def test_the_guard_blocks_a_real_connection(tmp_path, expected):
    env, log = guarded_env(tmp_path, expected)
    probe = "import socket; socket.create_connection(('127.0.0.1', 9), timeout=1)"
    result = subprocess.run(
        [sys.executable, "-c", probe],
        env=env,
        capture_output=True,
        text=True,
        timeout=TIME_LIMIT_SECONDS,
        check=False,
    )
    assert result.returncode != 0
    assert "network disabled for this test" in result.stderr
    assert log.read_text(encoding="utf-8").split() == ["loaded", "blocked"]


async def test_server_over_stdio_lists_and_calls_tools(tmp_path, expected):
    env, log = guarded_env(tmp_path, expected)
    command, args = server_command()
    params = StdioServerParameters(command=command, args=args, env=env, cwd=str(tmp_path))
    stderr_path = tmp_path / "server-stderr.txt"
    with stderr_path.open("w", encoding="utf-8") as stderr, anyio.fail_after(TIME_LIMIT_SECONDS):
        async with Client(stdio_client(params, errlog=stderr)) as client:
            server_info = client.server_info
            tools = (await client.list_tools()).tools
            listed = await client.call_tool(
                "list_invoices",
                {"date_from": "2000-01-01", "date_to": "2099-12-31", "limit": 200},
            )
            status = await client.call_tool(
                "check_cfdi_status", {"uuid": expected["scenarios"]["ppd_two_payments"]}
            )

    assert server_info is not None
    assert server_info.name == "cfdi-lens"
    assert {tool.name for tool in tools} == SEVEN_TOOLS
    for tool in tools:
        assert tool.annotations.read_only_hint is True, tool.name
        open_world = True if tool.name == "check_cfdi_status" else None
        assert tool.annotations.open_world_hint is open_world, tool.name

    assert listed.is_error is False, listed.content[0].text
    data = listed.structured_content
    assert data["count"] == data["total_matches"] == expected["invoice_count"]

    assert status.is_error is True
    assert status.content[0].text == (
        "Error executing tool check_cfdi_status: " + tool_message("status_check_disabled")
    )

    assert log.read_text(encoding="utf-8").split() == ["loaded"]  # guard on, nothing blocked
    server_stderr = stderr_path.read_text(encoding="utf-8")
    assert "Duplicate UUID" in server_stderr  # the capture works: the loader logged here
    assert "HTTP Request" not in server_stderr
