"""The layer 2 runner, driven by a fake API client.

No test creates a real Anthropic client or opens the network: the fake stands in for
anthropic.Anthropic, and the conftest socket guard stays on. The tools run against the real
server, in memory or over stdio.
"""

import json
from contextlib import asynccontextmanager
from types import SimpleNamespace

import anyio
import pytest
from conftest import SYNTHETIC_DIR
from mcp import Client
from mcp.client import stdio as mcp_stdio

from cfdi_lens.instructions import INSTRUCTIONS
from cfdi_lens.messages import tool_message
from cfdi_lens.server import mcp
from evals import layer2
from evals.run_tool_evals import synthetic_environment

CASE = next(
    case
    for case in json.loads(layer2.DEFAULT_CASES.read_text(encoding="utf-8"))["cases"]
    if case["id"] == "no_fabrication_ppd_no_payment_registered"
)
GOOD_ANSWER = "La factura D8AAA1F6 está sin pago registrado; su saldo es de $23,200.00."
AGING = {"as_of_date": "2026-04-30"}
TIME_LIMIT_SECONDS = 20
DEFAULTS = layer2.Settings()


def text(value):
    return SimpleNamespace(type="text", text=value)


def tool_use(block_id, name, arguments):
    return SimpleNamespace(type="tool_use", id=block_id, name=name, input=arguments)


def response(stop_reason, *blocks, stop_details=None):
    usage = SimpleNamespace(input_tokens=1000, output_tokens=100)
    return SimpleNamespace(
        content=list(blocks), stop_reason=stop_reason, stop_details=stop_details, usage=usage
    )


class FakeAPI:
    """Stands in for anthropic.Anthropic: messages.create returns scripted responses."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.requests = []
        self.messages = self

    def create(self, **request):
        self.requests.append({**request, "messages": list(request["messages"])})
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


@asynccontextmanager
async def in_memory_server():
    with synthetic_environment():
        async with Client(mcp) as client:
            yield client


async def run(api, case=CASE, settings=DEFAULTS):
    (outcome,) = await layer2.run_cases(api, [case], settings, connect=in_memory_server)
    return outcome


async def test_passing_case_over_stdio(monkeypatch):
    seen = []

    def recording_stdio_client(params, **kwargs):
        seen.append(params)
        return mcp_stdio.stdio_client(params, **kwargs)

    monkeypatch.setattr(layer2, "stdio_client", recording_stdio_client)
    status_call = {"uuid": "F41FCB28-E1EC-4229-9AA5-148C01A8C3F5"}
    api = FakeAPI(
        response(
            "tool_use",
            SimpleNamespace(type="thinking"),
            tool_use("t1", "ar_aging", AGING),
            tool_use("t2", "check_cfdi_status", status_call),
        ),
        response("end_turn", text(GOOD_ANSWER)),
    )
    with anyio.fail_after(TIME_LIMIT_SECONDS):
        (outcome,) = await layer2.run_cases(api, [CASE], DEFAULTS)

    assert (outcome.status, outcome.failures) == ("pass", [])
    assert outcome.tools_called == ["ar_aging", "check_cfdi_status"]
    assert (outcome.tool_turns, outcome.stop_reasons) == (1, ["tool_use", "end_turn"])
    assert (outcome.input_tokens, outcome.output_tokens) == (2000, 200)
    assert outcome.answer == GOOD_ANSWER

    first, second = api.requests
    assert first["model"] == "claude-opus-5-5"
    assert first["output_config"] == {"effort": "medium"}
    assert first["max_tokens"] == layer2.MAX_TOKENS
    assert first["system"] == INSTRUCTIONS
    assert len(first["tools"]) == 7
    assert {"fallbacks", "thinking", "tool_choice"}.isdisjoint(first)
    assert [message["role"] for message in second["messages"]] == ["user", "assistant", "user"]
    aging_result, status_result = second["messages"][-1]["content"]  # one message, two results
    assert aging_result["tool_use_id"] == "t1" and "is_error" not in aging_result
    assert status_result["tool_use_id"] == "t2" and status_result["is_error"] is True
    assert status_result["content"] == (
        "Error executing tool check_cfdi_status: " + tool_message("status_check_disabled")
    )

    (params,) = seen
    assert set(params.env) == {
        "CFDI_DATA_DIR",
        "CFDI_OWN_RFC",
        "CFDI_CACHE_DIR",
        "CFDI_ENABLE_STATUS_CHECK",
    }
    assert params.env["CFDI_DATA_DIR"] == str(SYNTHETIC_DIR)
    assert params.env["CFDI_ENABLE_STATUS_CHECK"] == "0"
    assert not any("ANTHROPIC" in name for name in mcp_stdio.DEFAULT_INHERITED_ENV_VARS)


async def test_forbidden_word_fails_the_case():
    api = FakeAPI(
        response("tool_use", tool_use("t1", "ar_aging", AGING)),
        response("end_turn", text(GOOD_ANSWER + " En resumen, la factura está Impaga.")),
    )
    outcome = await run(api)
    assert outcome.status == "fail"
    assert outcome.failures == ["must not contain: impag"]


async def test_missing_fact_and_missing_tool_fail_the_case():
    api = FakeAPI(response("end_turn", text("No tengo ese dato.")))
    outcome = await run(api)
    assert outcome.status == "fail"
    assert outcome.failures == [
        "tool not called: ar_aging",
        "missing: sin pago registrado",
        "missing: 23200.00",
    ]


async def test_refusal_is_recorded_and_not_retried():
    details = SimpleNamespace(category="cyber", explanation="declined")
    api = FakeAPI(response("refusal", stop_details=details))
    outcome = await run(api)
    assert outcome.status == "refused"
    assert outcome.refusal == {"category": "cyber", "explanation": "declined"}
    assert len(api.requests) == 1  # no retry and no other model
    assert api.replies == []


async def test_turn_cap_stops_the_case():
    asks_again = response("tool_use", tool_use("t", "ar_aging", AGING))
    api = FakeAPI(asks_again, asks_again, asks_again, asks_again)
    outcome = await run(api, settings=layer2.Settings(max_tool_turns=2))
    assert outcome.status == "max_turns"
    assert outcome.tool_turns == 2
    assert outcome.tools_called == ["ar_aging", "ar_aging"]  # the third request is not run
    assert len(api.requests) == 3


async def test_tool_error_goes_back_as_tool_result_with_is_error():
    api = FakeAPI(
        response("tool_use", tool_use("t1", "list_invoices", {"date_from": "ayer"})),
        response("end_turn", text("No pude leer esa fecha.")),
    )
    outcome = await run(api)
    (result,) = api.requests[1]["messages"][-1]["content"]
    assert result["type"] == "tool_result" and result["tool_use_id"] == "t1"
    assert result["is_error"] is True
    assert result["content"].startswith("Error executing tool list_invoices: ")
    assert outcome.transcript[2]["is_error"] is True
    assert outcome.status == "fail"  # the run goes on; the answer is graded as usual


async def test_api_error_and_unexpected_stop_reason_are_errors():
    outcome = await run(FakeAPI(RuntimeError("connection refused")))
    assert (outcome.status, outcome.failures) == ("error", ["RuntimeError: connection refused"])
    outcome = await run(FakeAPI(response("max_tokens", text("La factura"))))
    assert (outcome.status, outcome.failures) == ("error", ["unexpected stop_reason: max_tokens"])


def test_grading_folds_case_accents_and_thousands_commas():
    case = {"required_tools": [["list_invoices", "summarize_period"]], "must_contain": []}
    case["must_contain"] = ["122620.00", "emisión", ["no existe", "no aparece"]]
    case["must_not_contain"] = ["no pagad"]
    answer = "Te deben $122,620.00 desde la EMISION. Esa factura no Aparece."
    assert layer2.grade_answer(case, answer, ["summarize_period"]) == []
    assert layer2.grade_answer(case, "122620", []) == [
        "tool not called: list_invoices | summarize_period",
        "missing: 122620.00",
        "missing: emisión",
        "missing: no existe | no aparece",
    ]
    assert layer2.grade_answer(case, answer + " No Pagada.", ["list_invoices"]) == [
        "must not contain: no pagad"
    ]


def test_data_dir_must_be_data_synthetic(tmp_path):
    link = tmp_path / "link"
    link.symlink_to(SYNTHETIC_DIR, target_is_directory=True)
    assert layer2.check_data_dir({}) == SYNTHETIC_DIR
    assert layer2.check_data_dir({"CFDI_DATA_DIR": str(link)}) == SYNTHETIC_DIR
    for other in (tmp_path, SYNTHETIC_DIR.parent, SYNTHETIC_DIR / "69b"):
        with pytest.raises(layer2.ConfigError):
            layer2.check_data_dir({"CFDI_DATA_DIR": str(other)})


class Never:
    """A make_client, ask or connect that must not be called."""

    def __init__(self):
        self.calls = 0

    def __call__(self, *args):
        self.calls += 1
        raise AssertionError("must not be called")


def test_runner_refuses_a_data_dir_that_is_not_synthetic(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("CFDI_DATA_DIR", str(tmp_path))
    make_client, ask, connect = Never(), Never(), Never()
    code = layer2.main(["--yes"], make_client=make_client, ask=ask, connect=connect)
    assert code == 2
    assert (make_client.calls, ask.calls, connect.calls) == (0, 0, 0)
    assert "data/synthetic" in capsys.readouterr().err


def test_runner_rejects_an_unknown_effort(monkeypatch):
    monkeypatch.delenv("CFDI_DATA_DIR", raising=False)
    monkeypatch.setenv("CFDI_EVAL_EFFORT", "extreme")
    assert layer2.main(["--yes"], make_client=Never(), connect=Never()) == 2


@pytest.mark.parametrize("answer", ["n", "", "yes", "Y es"])
def test_without_yes_nothing_is_sent_unless_the_answer_is_y(monkeypatch, capsys, answer):
    monkeypatch.delenv("CFDI_DATA_DIR", raising=False)
    prompts = []
    make_client, connect = Never(), Never()

    def ask(prompt):
        prompts.append(prompt)
        return answer

    assert layer2.main(["--limit", "3"], make_client=make_client, ask=ask, connect=connect) == 1
    assert (make_client.calls, connect.calls, len(prompts)) == (0, 0, 1)
    shown = capsys.readouterr().out
    for fact in ("claude-opus-5-5", "effort: medium", "cases: 3", "Claude API", "synthetic"):
        assert fact in shown
    assert "Cancelled: nothing was sent." in shown


def test_without_yes_end_of_input_sends_nothing(monkeypatch):
    monkeypatch.delenv("CFDI_DATA_DIR", raising=False)

    def ask(prompt):
        raise EOFError

    assert layer2.main(["--limit", "1"], make_client=Never(), ask=ask, connect=Never()) == 1


@pytest.mark.parametrize("flags, answer", [([], "y"), (["--yes"], None)])
def test_confirmed_run_writes_the_results_file(monkeypatch, tmp_path, flags, answer):
    monkeypatch.delenv("CFDI_DATA_DIR", raising=False)
    monkeypatch.setenv("CFDI_EVAL_MODEL", "claude-sonnet-5-5")
    api = FakeAPI(
        response("tool_use", tool_use("t1", "ar_aging", AGING)),
        response("end_turn", text(GOOD_ANSWER)),
    )
    out = tmp_path / "results.json"
    argv = ["--case", CASE["id"], "--out", str(out), *flags]
    ask = Never() if answer is None else (lambda prompt: answer)
    assert layer2.main(argv, make_client=lambda: api, ask=ask, connect=in_memory_server) == 0

    report = json.loads(out.read_text(encoding="utf-8"))
    summary = report["summary"]
    assert summary["model"] == "claude-sonnet-5-5"
    assert summary["by_status"] == {"pass": 1, "fail": 0, "refused": 0, "max_turns": 0, "error": 0}
    assert (summary["input_tokens"], summary["output_tokens"]) == (2000, 200)
    assert summary["estimated_cost_usd"] == layer2.estimated_cost("claude-sonnet-5-5", 2000, 200)
    (case,) = report["cases"]
    assert set(case) == {
        "id",
        "status",
        "failures",
        "tools_called",
        "tool_turns",
        "stop_reasons",
        "tokens",
        "refusal",
        "answer",
        "transcript",
    }
    assert (case["id"], case["status"], case["tools_called"]) == (CASE["id"], "pass", ["ar_aging"])
    tool_entry = case["transcript"][2]
    assert tool_entry["role"] == "tool" and "characters omitted" in tool_entry["text"]


def test_cost_table_and_default_results_path():
    assert layer2.estimated_cost("claude-opus-5-5", 1_000_000, 100_000) == 6.0
    assert layer2.estimated_cost("some-other-model", 1, 1) is None
    path = layer2.default_out_path("claude-opus-5-5")
    assert path.parent == layer2.RESULTS_DIR
    assert path.name.startswith("layer2-") and path.name.endswith("-claude-opus-5-5.json")


async def test_fake_shapes_match_the_installed_sdk_types():
    anthropic = pytest.importorskip("anthropic")
    message = anthropic.types.Message

    def sdk_response(stop_reason, content):
        return message.model_validate(
            {
                "id": "msg_test",
                "type": "message",
                "role": "assistant",
                "model": "claude-opus-5-5",
                "content": content,
                "stop_reason": stop_reason,
                "stop_sequence": None,
                "usage": {"input_tokens": 1000, "output_tokens": 100},
            }
        )

    api = FakeAPI(
        sdk_response(
            "tool_use",
            [
                {"type": "thinking", "thinking": "", "signature": "sig"},
                {"type": "tool_use", "id": "t1", "name": "ar_aging", "input": AGING},
            ],
        ),
        sdk_response("end_turn", [{"type": "text", "text": GOOD_ANSWER}]),
    )
    outcome = await run(api)
    assert (outcome.status, outcome.tools_called) == ("pass", ["ar_aging"])
    assert outcome.transcript[1]["content"][0] == {"type": "thinking"}
