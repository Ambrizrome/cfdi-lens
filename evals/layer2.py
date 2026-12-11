"""Layer 2 agent evals: a real model answers each question with this server's tools.

Development only. The owner runs it by hand (PLAN.md §7 and §12); pytest never calls the API,
the tests inject a fake client. For every case in evals/layer2_cases.json the runner gives
the model the server's instructions and the tools the server announces, runs each tool call
the model makes against the real server (started over stdio on data/synthetic), and grades
the model's final answer with fixed checks, no model judge: tools that must be called, texts
that must appear, and words that must not appear.

The Anthropic SDK resolves the credentials itself: an `ant auth login` session or an exported
ANTHROPIC_API_KEY. This runner never reads .env and never prints credentials. The server
subprocess gets only the CFDI_ variables set here plus the few the MCP SDK passes on (HOME,
PATH, SHELL and similar), so no API credential reaches it.

Usage, from the repository root:
    .venv/bin/python -m evals.layer2 [--limit N] [--case ID] [--out PATH] [--yes]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
import tempfile
import unicodedata
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import date
from functools import partial
from pathlib import Path

import anyio
from mcp import Client
from mcp.client.stdio import StdioServerParameters, stdio_client

from evals.run_tool_evals import write_efos_copy

REPO_ROOT = Path(__file__).resolve().parent.parent
SYNTHETIC_DIR = REPO_ROOT / "data" / "synthetic"
DEFAULT_CASES = REPO_ROOT / "evals" / "layer2_cases.json"
RESULTS_DIR = REPO_ROOT / "evals" / "results"

DEFAULT_MODEL = "claude-opus-5-5"
DEFAULT_EFFORT = "medium"
EFFORTS = ("low", "medium", "high", "xhigh", "max")
MAX_TOOL_TURNS = 8  # model responses that call tools, per case
MAX_TOKENS = 8_000  # per response, thinking included
TRANSCRIPT_TEXT_LIMIT = 2_000  # characters of each tool result kept in the transcript

# USD per million tokens (input, output), from the model table of the claude-api skill,
# cached 2026-11-03 [reported]. Check current pricing before relying on it.
PRICES_PER_MTOK = {
    "claude-opus-5-5": (4.00, 20.00),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-haiku-5-5": (0.10, 0.50),
}
PRICING_NOTE = "price table in evals/layer2.py; check current pricing before relying on it"
# Rough planning figures per case, not measured: about two requests, each carrying the server
# instructions and the seven tool definitions (about 3,500 tokens), plus the tool results.
ROUGH_TOKENS_PER_CASE = (15_000, 3_000)

STATUSES = ("pass", "fail", "refused", "max_turns", "error")


class ConfigError(Exception):
    """A setting that stops the run before anything is sent."""


@dataclass(frozen=True)
class Settings:
    model: str = DEFAULT_MODEL
    effort: str = DEFAULT_EFFORT
    max_tokens: int = MAX_TOKENS
    max_tool_turns: int = MAX_TOOL_TURNS


@dataclass
class CaseResult:
    case_id: str
    status: str = "error"
    failures: list[str] = field(default_factory=list)
    tools_called: list[str] = field(default_factory=list)
    tool_turns: int = 0
    stop_reasons: list[str | None] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    refusal: dict | None = None
    answer: str = ""
    transcript: list[dict] = field(default_factory=list)

    def record(self, response) -> None:
        """Log one model response: stop_reason, token usage and its blocks."""
        self.stop_reasons.append(response.stop_reason)
        self.input_tokens += response.usage.input_tokens
        self.output_tokens += response.usage.output_tokens
        self.transcript.append(
            {
                "role": "assistant",
                "stop_reason": response.stop_reason,
                "content": [block_summary(block) for block in response.content],
            }
        )

    def to_json(self) -> dict:
        return {
            "id": self.case_id,
            "status": self.status,
            "failures": self.failures,
            "tools_called": self.tools_called,
            "tool_turns": self.tool_turns,
            "stop_reasons": self.stop_reasons,
            "tokens": {"input": self.input_tokens, "output": self.output_tokens},
            "refusal": self.refusal,
            "answer": self.answer,
            "transcript": self.transcript,
        }


# --- grading -------------------------------------------------------------------------------


def folded(text: str) -> str:
    """Text for matching: lower case, no accents, no thousands commas, single spaces.

    "$23,200.00" becomes "$23200.00", so an amount from expected.json matches however the
    model groups its digits, but only with the same decimals.
    """
    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(char for char in text if not unicodedata.combining(char))
    text = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text)
    return re.sub(r"\s+", " ", text)


def alternatives(item: str | list[str]) -> list[str]:
    """A check item: one text, or a list of texts of which any one is enough."""
    return [item] if isinstance(item, str) else item


def grade_answer(case: dict, answer: str, tools_called: list[str]) -> list[str]:
    """The failed checks of one final answer; an empty list means it passed.

    required_tools and must_contain items are one text or a list of alternatives. A
    must_not_contain text fails the case wherever it appears, even quoted or negated.
    """
    failures = []
    for item in case["required_tools"]:
        options = alternatives(item)
        if not any(tool in tools_called for tool in options):
            failures.append(f"tool not called: {' | '.join(options)}")
    text = folded(answer)
    for fact in case["must_contain"]:
        options = alternatives(fact)
        if not any(folded(option) in text for option in options):
            failures.append(f"missing: {' | '.join(options)}")
    for word in case.get("must_not_contain", []):
        if folded(word) in text:
            failures.append(f"must not contain: {word}")
    return failures


# --- server and tools ----------------------------------------------------------------------


def server_command() -> tuple[str, list[str]]:
    """The cfdi-lens entry point that .mcp.json runs, or python -m as a fallback."""
    script = Path(sys.executable).with_name("cfdi-lens")
    if script.exists():
        return str(script), []
    return sys.executable, ["-m", "cfdi_lens.server"]


@asynccontextmanager
async def connect_server() -> AsyncIterator[Client]:
    """Start the real server over stdio on data/synthetic, with the status check off.

    check_efos reads a copy of the synthetic 69-B list in a temporary CFDI_CACHE_DIR.
    """
    expected = json.loads((SYNTHETIC_DIR / "expected.json").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory(prefix="cfdi-layer2-") as work:
        cache = Path(work) / "cache"
        cache.mkdir()
        write_efos_copy(cache, SYNTHETIC_DIR / expected["efos"]["listado_completo"]["file"])
        env = {
            "CFDI_DATA_DIR": str(SYNTHETIC_DIR),
            "CFDI_OWN_RFC": expected["own_rfc"],
            "CFDI_CACHE_DIR": str(cache),
            "CFDI_ENABLE_STATUS_CHECK": "0",  # always off: nothing is sent to SAT
        }
        command, args = server_command()
        params = StdioServerParameters(command=command, args=args, env=env, cwd=work)
        with (Path(work) / "server-stderr.txt").open("w", encoding="utf-8") as errlog:
            async with Client(stdio_client(params, errlog=errlog)) as client:
                yield client


def api_tool(tool) -> dict:
    """An MCP tool as a Claude API tool definition."""
    return {
        "name": tool.name,
        "description": tool.description or "",
        "input_schema": tool.input_schema,
    }


def tool_result_text(result) -> str:
    """What the model gets back from a tool: its text blocks, or else its structured JSON."""
    texts = [block.text for block in result.content if block.type == "text"]
    if texts:
        return "\n".join(texts)
    return json.dumps(result.structured_content, ensure_ascii=False)


def clipped(text: str) -> str:
    if len(text) <= TRANSCRIPT_TEXT_LIMIT:
        return text
    omitted = len(text) - TRANSCRIPT_TEXT_LIMIT
    return f"{text[:TRANSCRIPT_TEXT_LIMIT]} [... {omitted} characters omitted]"


def block_summary(block) -> dict:
    """A response block for the transcript; thinking blocks keep only their type."""
    if block.type == "text":
        return {"type": "text", "text": block.text}
    if block.type == "tool_use":
        return {"type": "tool_use", "id": block.id, "name": block.name, "input": block.input}
    return {"type": block.type}


async def call_tool(client: Client, block, outcome: CaseResult) -> dict:
    """Run one tool_use against the server; a tool error goes back with is_error."""
    outcome.tools_called.append(block.name)
    result = await client.call_tool(block.name, block.input)
    text = tool_result_text(result)
    outcome.transcript.append(
        {
            "role": "tool",
            "tool_use_id": block.id,
            "name": block.name,
            "is_error": bool(result.is_error),
            "text": clipped(text),
        }
    )
    tool_result = {"type": "tool_result", "tool_use_id": block.id, "content": text}
    if result.is_error:
        tool_result["is_error"] = True
    return tool_result


# --- the loop ------------------------------------------------------------------------------


async def run_case(
    api, client: Client, system: str, tools: list[dict], case: dict, settings: Settings
) -> CaseResult:
    """One question, a new conversation: a manual tool-use loop with a cap on tool turns.

    A refusal is recorded as refused and never retried, on this or any other model.
    """
    outcome = CaseResult(case["id"])
    messages: list[dict] = [{"role": "user", "content": case["question"]}]
    outcome.transcript.append({"role": "user", "text": case["question"]})
    request = {
        "model": settings.model,
        "max_tokens": settings.max_tokens,
        "system": system,
        "tools": tools,
        "messages": messages,
        "output_config": {"effort": settings.effort},
    }
    try:
        while True:
            response = await anyio.to_thread.run_sync(partial(api.messages.create, **request))
            outcome.record(response)
            if response.stop_reason == "refusal":
                outcome.status = "refused"
                details = response.stop_details
                outcome.refusal = {
                    "category": getattr(details, "category", None),
                    "explanation": getattr(details, "explanation", None),
                }
                return outcome
            if response.stop_reason == "end_turn":
                outcome.answer = "\n".join(
                    block.text for block in response.content if block.type == "text"
                )
                outcome.failures = grade_answer(case, outcome.answer, outcome.tools_called)
                outcome.status = "fail" if outcome.failures else "pass"
                return outcome
            tool_uses = [block for block in response.content if block.type == "tool_use"]
            if response.stop_reason != "tool_use" or not tool_uses:
                outcome.failures.append(f"unexpected stop_reason: {response.stop_reason}")
                return outcome
            if outcome.tool_turns == settings.max_tool_turns:
                outcome.status = "max_turns"
                outcome.failures.append(
                    f"the model asked for more than {settings.max_tool_turns} tool turns"
                )
                return outcome
            outcome.tool_turns += 1
            messages.append({"role": "assistant", "content": response.content})
            results = [await call_tool(client, block, outcome) for block in tool_uses]
            messages.append({"role": "user", "content": results})
    except Exception as exc:  # noqa: BLE001 - recorded as this case's error; the run goes on
        outcome.status = "error"
        outcome.failures.append(f"{type(exc).__name__}: {exc}"[:300])
        return outcome


async def run_cases(
    api,
    cases: list[dict],
    settings: Settings,
    connect: Callable = connect_server,
    progress: Callable[[CaseResult], None] | None = None,
) -> list[CaseResult]:
    """Every case against one server, each in its own conversation."""
    results = []
    async with connect() as client:
        system = client.instructions or ""
        tools = [api_tool(tool) for tool in (await client.list_tools()).tools]
        for case in cases:
            outcome = await run_case(api, client, system, tools, case, settings)
            results.append(outcome)
            if progress is not None:
                progress(outcome)
    return results


# --- settings, cost and report -------------------------------------------------------------


def check_data_dir(env=os.environ) -> Path:
    """The data folder, which must be this repository's data/synthetic.

    An unset CFDI_DATA_DIR means data/synthetic. Any other value must resolve (~ expanded,
    symlinks followed) to it: the tool results go to the Claude API, so real invoices never
    may.
    """
    raw = env.get("CFDI_DATA_DIR")
    if raw and Path(raw).expanduser().resolve() != SYNTHETIC_DIR.resolve():
        raise ConfigError(
            "CFDI_DATA_DIR must be this repository's data/synthetic: the layer 2 runner sends "
            "tool results to the Claude API, so it runs only on synthetic data."
        )
    return SYNTHETIC_DIR


def settings_from_env(env=os.environ) -> Settings:
    model = env.get("CFDI_EVAL_MODEL") or DEFAULT_MODEL
    effort = env.get("CFDI_EVAL_EFFORT") or DEFAULT_EFFORT
    if effort not in EFFORTS:
        raise ConfigError(f"CFDI_EVAL_EFFORT must be one of: {', '.join(EFFORTS)}.")
    return Settings(model=model, effort=effort)


def select_cases(cases: list[dict], ids: list[str] | None, limit: int | None) -> list[dict]:
    if ids:
        unknown = sorted(set(ids) - {case["id"] for case in cases})
        if unknown:
            raise ConfigError(f"unknown case id: {', '.join(unknown)}")
        cases = [case for case in cases if case["id"] in ids]
    return cases[:limit] if limit else cases


def estimated_cost(model: str, input_tokens: int, output_tokens: int) -> float | None:
    """USD from the module price table, or None for a model that is not in it."""
    if model not in PRICES_PER_MTOK:
        return None
    input_price, output_price = PRICES_PER_MTOK[model]
    return round((input_tokens * input_price + output_tokens * output_price) / 1_000_000, 4)


def money(amount: float | None) -> str:
    return "unknown (model not in the price table)" if amount is None else f"${amount:.2f}"


def banner(settings: Settings, case_count: int) -> str:
    input_tokens, output_tokens = ROUGH_TOKENS_PER_CASE
    rough = estimated_cost(settings.model, input_tokens * case_count, output_tokens * case_count)
    return (
        "Layer 2 evals with a real model (development only).\n"
        f"Model: {settings.model} (CFDI_EVAL_MODEL), effort: {settings.effort} "
        f"(CFDI_EVAL_EFFORT), cases: {case_count}.\n"
        f"Caps: {settings.max_tool_turns} tool turns per case, {settings.max_tokens} "
        "output tokens per response, no fallback model.\n"
        f"Rough cost: about {money(rough)} (planning figure; {PRICING_NOTE}).\n"
        "Warning: this sends each question, the server instructions and the tool results "
        "to the Claude API. The server reads only data/synthetic (synthetic data) and the "
        "SAT status check is off."
    )


def summary(results: list[CaseResult], settings: Settings) -> dict:
    input_tokens = sum(outcome.input_tokens for outcome in results)
    output_tokens = sum(outcome.output_tokens for outcome in results)
    return {
        "date": date.today().isoformat(),
        "model": settings.model,
        "effort": settings.effort,
        "max_tokens": settings.max_tokens,
        "max_tool_turns": settings.max_tool_turns,
        "cases": len(results),
        "by_status": {status: sum(r.status == status for r in results) for status in STATUSES},
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "estimated_cost_usd": estimated_cost(settings.model, input_tokens, output_tokens),
        "pricing_note": PRICING_NOTE,
    }


def default_out_path(model: str) -> Path:
    safe_model = re.sub(r"[^A-Za-z0-9._-]", "_", model)
    return RESULTS_DIR / f"layer2-{date.today().isoformat()}-{safe_model}.json"


def print_case(outcome: CaseResult) -> None:
    print(f"{outcome.status.upper():9} {outcome.case_id}", flush=True)
    for failure in outcome.failures:
        print(f"          {failure}", flush=True)


def default_client():
    """The real API client. The SDK finds the credentials (ant auth login or the API key)."""
    try:
        import anthropic
    except ImportError as exc:
        raise ConfigError(
            "the anthropic package is not installed; install the evals extra: "
            'uv pip install --python .venv/bin/python -e ".[evals]"'
        ) from exc
    return anthropic.Anthropic()


def positive_int(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return value


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m evals.layer2", description=__doc__.split("\n")[0]
    )
    parser.add_argument("--limit", type=positive_int, help="run only the first N cases")
    parser.add_argument("--case", action="append", metavar="ID", help="run this case (repeatable)")
    parser.add_argument("--out", type=Path, help="results JSON (default: evals/results/...)")
    parser.add_argument("--yes", action="store_true", help="do not ask for confirmation")
    return parser.parse_args(argv)


def main(
    argv: list[str] | None = None,
    *,
    make_client: Callable = default_client,
    ask: Callable[[str], str] = input,
    connect: Callable = connect_server,
) -> int:
    args = parse_args(argv)
    try:
        check_data_dir()
        settings = settings_from_env()
        all_cases = json.loads(DEFAULT_CASES.read_text(encoding="utf-8"))["cases"]
        cases = select_cases(all_cases, args.case, args.limit)
    except ConfigError as exc:
        print(f"layer2: {exc}", file=sys.stderr)
        return 2

    print(banner(settings, len(cases)))
    if not args.yes:
        try:
            answer = ask("Send them? Type y to continue: ")
        except EOFError:
            answer = ""
        if answer.strip().lower() != "y":
            print("Cancelled: nothing was sent.")
            return 1

    try:
        api = make_client()
    except ConfigError as exc:
        print(f"layer2: {exc}", file=sys.stderr)
        return 2
    results = asyncio.run(run_cases(api, cases, settings, connect=connect, progress=print_case))

    report = {"summary": summary(results, settings), "cases": [r.to_json() for r in results]}
    out = args.out or default_out_path(settings.model)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    totals = report["summary"]
    passed = totals["by_status"]["pass"]
    others = ", ".join(f"{s} {n}" for s, n in totals["by_status"].items() if s != "pass")
    print(f"{passed}/{len(results)} cases passed ({others})")
    print(
        f"Tokens: input {totals['input_tokens']}, output {totals['output_tokens']}; "
        f"estimated cost {money(totals['estimated_cost_usd'])} ({PRICING_NOTE})"
    )
    print(f"Results: {out}")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
