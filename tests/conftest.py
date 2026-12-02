"""Shared fixtures."""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SYNTHETIC_DIR = REPO_ROOT / "data" / "synthetic"


@pytest.fixture(scope="session")
def synthetic_dir() -> Path:
    return SYNTHETIC_DIR


@pytest.fixture(scope="session")
def expected() -> dict:
    return json.loads((SYNTHETIC_DIR / "expected.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def generator():
    """The scripts/generate_synthetic.py module (scripts/ is not a package)."""
    path = REPO_ROOT / "scripts" / "generate_synthetic.py"
    spec = importlib.util.spec_from_file_location("generate_synthetic", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look up their module here
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def synthetic_env(monkeypatch, expected):
    """Point the server at data/synthetic with the generator's own RFC; fresh store."""
    from cfdi_mcp.store import reset_store

    monkeypatch.setenv("CFDI_DATA_DIR", str(SYNTHETIC_DIR))
    monkeypatch.setenv("CFDI_OWN_RFC", expected["own_rfc"])
    reset_store()
    yield
    reset_store()


async def call_tool(name: str, arguments: dict):
    """Call one tool through a fresh in-memory MCP client (no network)."""
    from mcp import Client

    from cfdi_mcp.server import mcp

    async with Client(mcp) as client:
        return await client.call_tool(name, arguments)
