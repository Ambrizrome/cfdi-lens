"""The tool-level eval scaffold runs, passes, and can fail."""

import json
import os
import re
from pathlib import Path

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
    monkeypatch.setenv("CFDI_CACHE_DIR", "/nowhere-cache")
    await tool_evals.run_cases()
    assert os.environ["CFDI_DATA_DIR"] == "/nowhere"
    assert os.environ["CFDI_CACHE_DIR"] == "/nowhere-cache"
    assert "CFDI_OWN_RFC" not in os.environ


def test_mocked_sat_status_files_are_synthetic_fixtures():
    allowed = {
        REPO_ROOT / "tests" / "fixtures" / "sat_status",
        REPO_ROOT / "evals" / "fixtures" / "sat_status",
    }
    status_cases = [
        case
        for case in CASES
        if any(call["tool"] == "check_cfdi_status" for call in case["expected_tool_calls"])
    ]
    assert status_cases
    for case in status_cases:
        path = REPO_ROOT / case["mock_sat_status"]
        assert path.parent in allowed and path.is_file(), case["id"]


async def test_status_check_is_off_without_a_mocked_answer(tool_evals, tmp_path, expected):
    uuid = expected["status_checks"]["active"]["uuid"]
    case = {
        "id": "status_without_mock",
        "category": "lookup",
        "question": "x",
        "expected_tool_calls": [{"tool": "check_cfdi_status", "arguments": {"uuid": uuid}}],
        "must_contain": ["ERROR:", "CFDI_ENABLE_STATUS_CHECK"],
        "must_not_contain": ["code_class"],
    }
    path = tmp_path / "cases.json"
    path.write_text(json.dumps({"cases": [case]}), encoding="utf-8")
    (result,) = await tool_evals.run_cases(path)
    assert result.passed, result.failures


def test_check_efos_cases_use_rfcs_from_expected_json(expected):
    efos = expected["efos"]
    known = set(efos["listado_completo"]["rfcs"]) | {efos["scenarios"]["not_found"]}
    efos_cases = [case for case in CASES if case["expected_tool_calls"][0]["tool"] == "check_efos"]
    assert len(efos_cases) >= 5
    for case in efos_cases:
        for call in case["expected_tool_calls"]:
            assert call["arguments"]["rfc"] in known, case["id"]


def test_runner_removes_its_temporary_69b_copy(tool_evals):
    with tool_evals.synthetic_environment():
        cache = Path(os.environ["CFDI_CACHE_DIR"])
        assert (cache / "69b" / "listado_completo.csv").is_file()
    assert not cache.exists()
