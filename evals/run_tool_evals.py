"""Tool-level evals: call the expected tools and check the facts in their output.

No model, no API key, no network. For every case in evals/cases.json this runner calls
each expected tool through the in-memory MCP client against data/synthetic, joins the
outputs as text, and checks must_contain / must_not_contain. The SAT status check is off,
except in a case with mock_sat_status: there it is on, and a mock transport answers with
that synthetic SOAP file. check_efos reads a copy of the synthetic 69-B list placed in a
temporary CFDI_CACHE_DIR, with a meta.json dated now; nothing is downloaded.

Usage:
    .venv/bin/python evals/run_tool_evals.py [CASES_JSON]
"""

from __future__ import annotations

import asyncio
import gzip
import json
import os
import re
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import httpx
from mcp import Client

from cfdi_lens.server import mcp
from cfdi_lens.store import reset_store
from cfdi_lens.trust.efos import reset_local_copy
from cfdi_lens.trust.status import StatusClient, set_status_client

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CASES = REPO_ROOT / "evals" / "cases.json"
SYNTHETIC_DIR = REPO_ROOT / "data" / "synthetic"


@dataclass
class CaseResult:
    case_id: str
    failures: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return not self.failures


@contextmanager
def synthetic_environment() -> Iterator[None]:
    """Point the server at the synthetic data, then restore the previous environment."""
    expected = json.loads((SYNTHETIC_DIR / "expected.json").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory(prefix="cfdi-evals-cache-") as cache:
        write_efos_copy(Path(cache), SYNTHETIC_DIR / expected["efos"]["listado_completo"]["file"])
        wanted = {
            "CFDI_DATA_DIR": str(SYNTHETIC_DIR),
            "CFDI_OWN_RFC": expected["own_rfc"],
            "CFDI_ENABLE_STATUS_CHECK": "0",  # on only inside mocked_sat_status
            "CFDI_CACHE_DIR": cache,
        }
        with environment(wanted):
            reset_store()
            reset_local_copy()
            try:
                yield
            finally:
                reset_store()
                reset_local_copy()


def write_efos_copy(cache: Path, source: Path) -> None:
    """A local 69-B copy as the refresh command leaves it, from the synthetic list."""
    directory = cache / "69b"
    directory.mkdir()
    (directory / "listado_completo.csv").write_bytes(source.read_bytes())
    downloaded_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    (directory / "meta.json").write_text(json.dumps({"downloaded_at": downloaded_at}))


@contextmanager
def environment(wanted: dict[str, str]) -> Iterator[None]:
    """Set environment variables, then restore their previous values."""
    previous = {name: os.environ.get(name) for name in wanted}
    os.environ.update(wanted)
    try:
        yield
    finally:
        for name, value in previous.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


@contextmanager
def mocked_sat_status(response_path: str | None) -> Iterator[None]:
    """Turn the status check on and answer every SAT query with one synthetic file.

    A new client per case, so no cached answer crosses cases. Without a path, nothing changes.
    """
    if response_path is None:
        yield
        return
    body = gzip.compress((REPO_ROOT / response_path).read_bytes())

    def answer(request: httpx.Request) -> httpx.Response:
        headers = {"Content-Type": "text/xml; charset=utf-8", "Content-Encoding": "gzip"}
        return httpx.Response(200, headers=headers, content=iter([body]))

    client = StatusClient(
        transport=httpx.MockTransport(answer), monotonic=lambda: 0.0, sleep=lambda _: None
    )
    with environment({"CFDI_ENABLE_STATUS_CHECK": "1"}):
        set_status_client(client)
        try:
            yield
        finally:
            set_status_client(None)


def output_text(result) -> str:
    """One tool result as text: structured JSON, or the error message prefixed ERROR."""
    if result.is_error:
        return "ERROR: " + " ".join(block.text for block in result.content)
    return json.dumps(result.structured_content, ensure_ascii=False)


def normalized(text: str) -> str:
    """Drop whitespace after ':' and ',' so a fact does not depend on json.dumps spacing."""
    return re.sub(r"([:,])\s+", r"\1", text)


async def run_case(client: Client, case: dict) -> CaseResult:
    outcome = CaseResult(case["id"])
    texts = []
    with mocked_sat_status(case.get("mock_sat_status")):
        for call in case["expected_tool_calls"]:
            result = await client.call_tool(call["tool"], call["arguments"])
            texts.append(output_text(result))
    text = normalized("\n".join(texts))
    for fact in case["must_contain"]:
        if normalized(fact) not in text:
            outcome.failures.append(f"missing: {fact}")
    for fact in case["must_not_contain"]:
        if normalized(fact) in text:
            outcome.failures.append(f"must not contain: {fact}")
    return outcome


async def run_cases(cases_path: Path = DEFAULT_CASES) -> list[CaseResult]:
    cases = json.loads(cases_path.read_text(encoding="utf-8"))["cases"]
    with synthetic_environment():
        async with Client(mcp) as client:
            return [await run_case(client, case) for case in cases]


def main(argv: list[str]) -> int:
    cases_path = Path(argv[1]) if len(argv) > 1 else DEFAULT_CASES
    results = asyncio.run(run_cases(cases_path))
    for outcome in results:
        print(f"{'PASS' if outcome.passed else 'FAIL'}  {outcome.case_id}")
        for failure in outcome.failures:
            print(f"      {failure}")
    passed = sum(outcome.passed for outcome in results)
    print(f"{passed}/{len(results)} cases passed")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
