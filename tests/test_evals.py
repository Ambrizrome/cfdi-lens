"""The tool-level eval scaffold runs, passes, and can fail."""

import json
import os
import re

from conftest import REPO_ROOT

CASES = json.loads((REPO_ROOT / "evals" / "cases.json").read_text(encoding="utf-8"))["cases"]
CATEGORIES = {"lookup", "role", "injection", "no_fabrication", "calculation"}
UUID = re.compile(r"[0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{12}")
MISSING_UUID = "00000000-0000-4000-8000-000000000000"


def test_cases_are_well_formed():
    ids = [case["id"] for case in CASES]
    assert len(ids) == len(set(ids)) >= 8
    required = {"id", "category", "question", "expected_tool_calls", "must_contain"}
    for case in CASES:
        assert required <= set(case), case["id"]
        assert case["category"] in CATEGORIES, case["id"]
        assert case["expected_tool_calls"], case["id"]
        assert case["must_contain"], case["id"]
    assert {case["category"] for case in CASES} == CATEGORIES


def test_case_uuids_come_from_expected_json(expected):
    known = set(expected["invoices"]) | {MISSING_UUID}
    for case in CASES:
        found = set(UUID.findall(json.dumps(case)))
        assert found <= known, case["id"]
    assert MISSING_UUID not in expected["invoices"]


async def test_all_cases_pass(tool_evals):
    results = await tool_evals.run_cases()
    assert len(results) == len(CASES)
    assert [(r.case_id, r.failures) for r in results if not r.passed] == []


async def test_runner_reports_failures(tool_evals, tmp_path):
    case = {
        "id": "must_fail",
        "category": "lookup",
        "question": "x",
        "expected_tool_calls": [
            {
                "tool": "list_invoices",
                "arguments": {"date_from": "2026-01-01", "date_to": "2026-12-31"},
            }
        ],
        "must_contain": ["THIS TEXT IS NOT IN THE OUTPUT"],
        "must_not_contain": ["F5057FEE-4C3E-4459-82DD-21250B729601"],
    }
    path = tmp_path / "cases.json"
    path.write_text(json.dumps({"cases": [case]}), encoding="utf-8")
    (result,) = await tool_evals.run_cases(path)
    assert result.passed is False
    assert len(result.failures) == 2


def test_facts_do_not_depend_on_json_spacing(tool_evals):
    fact = '"count": 2, "total": "40600.00"'
    for output in ('{"count":2,"total":"40600.00"}', '{\n  "count": 2,\n  "total": "40600.00"\n}'):
        assert tool_evals.normalized(fact) in tool_evals.normalized(output)
    assert tool_evals.normalized(fact) not in tool_evals.normalized('{"count": 2, "total": 40600}')


async def test_runner_restores_environment(tool_evals, monkeypatch):
    monkeypatch.delenv("CFDI_OWN_RFC", raising=False)
    monkeypatch.setenv("CFDI_DATA_DIR", "/nowhere")
    await tool_evals.run_cases()
    assert os.environ["CFDI_DATA_DIR"] == "/nowhere"
    assert "CFDI_OWN_RFC" not in os.environ
