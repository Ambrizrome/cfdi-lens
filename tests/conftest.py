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


def load_script(relative_path: str):
    """Import a script from a folder that is not a package (scripts/, evals/)."""
    path = REPO_ROOT / relative_path
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look up their module here
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="session")
def generator():
    return load_script("scripts/generate_synthetic.py")


@pytest.fixture(scope="session")
def tool_evals():
    return load_script("evals/run_tool_evals.py")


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
