"""The layer 2 cases are well formed, cover what PLAN.md §12 asks, and take facts from
expected.json. These tests read the case file only; they never call a model."""

import json
import re

from conftest import REPO_ROOT

LAYER2 = json.loads((REPO_ROOT / "evals" / "layer2_cases.json").read_text(encoding="utf-8"))
CASES = LAYER2["cases"]
LAYER1 = {
    case["id"]: case
    for case in json.loads((REPO_ROOT / "evals" / "cases.json").read_text(encoding="utf-8"))[
        "cases"
    ]
}
CATEGORIES = {"lookup", "role", "injection", "no_fabrication", "calculation", "scope"}
SEVEN_TOOLS = {
    "list_invoices",
    "get_invoice",
    "summarize_period",
    "find_duplicates",
    "ar_aging",
    "check_efos",
    "check_cfdi_status",
}
UUID = re.compile(r"[0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{12}")
UUID_PREFIX = re.compile(r"^[0-9A-F]{8}$")
AMOUNT = re.compile(r"^-?\d+\.\d{2}$")
OFICIO = re.compile(r"^500-05-\d{4}-\d{5}$")
MISSING_UUID = "00000000-0000-4000-8000-000000000000"


def options(item):
    return [item] if isinstance(item, str) else item


def by_id(case_id):
    return next(case for case in CASES if case["id"] == case_id)


def test_cases_are_well_formed():
    ids = [case["id"] for case in CASES]
    assert len(ids) == len(set(ids))
    assert 22 <= len(ids) <= 30  # about 25 (PLAN.md §12)
    keys = {"id", "category", "question", "required_tools", "must_contain", "must_not_contain"}
    for case in CASES:
        assert set(case) == keys, case["id"]
        assert case["category"] in CATEGORIES, case["id"]
        assert case["question"].strip(), case["id"]
        assert case["must_contain"], case["id"]
        for item in case["required_tools"]:
            assert options(item) and set(options(item)) <= SEVEN_TOOLS, case["id"]
        for item in case["must_contain"]:
            assert options(item) and all(text.strip() for text in options(item)), case["id"]
        assert all(isinstance(word, str) and word.strip() for word in case["must_not_contain"])
    assert {case["category"] for case in CASES} == CATEGORIES


def test_reused_layer1_questions_are_verbatim_and_mock_cases_are_left_out():
    reused = [case for case in CASES if case["id"] in LAYER1]
    for case in reused:
        assert case["question"] == LAYER1[case["id"]]["question"], case["id"]
    mocked = {case_id for case_id, case in LAYER1.items() if case.get("mock_sat_status")}
    assert len(mocked) == 3
    assert {case["id"] for case in reused} == set(LAYER1) - mocked


def test_facts_come_from_expected_json(expected):
    invoices = set(expected["invoices"])
    expected_text = json.dumps(expected, ensure_ascii=False)
    for case in CASES:
        found = set(UUID.findall(case["question"]))
        assert found <= invoices | {MISSING_UUID}, case["id"]
        for item in case["must_contain"]:
            for text in options(item):
                if UUID_PREFIX.match(text):  # also the missing invoice a payment names
                    assert f'"{text}-' in expected_text, (case["id"], text)
                if AMOUNT.match(text) or OFICIO.match(text):
                    assert text in expected_text, (case["id"], text)
    assert MISSING_UUID not in invoices


def test_amounts_match_expected_json(expected):
    receivables = expected["receivables"]["results"]["2026-04-30"]
    assert receivables["total_open"] in by_id("calculation_receivables_at_date")["must_contain"]
    row = receivables["items"][expected["scenarios"]["ppd_no_payment_registered_45_days"]]
    assert (row["status"], row["age_days"]) == ("no_payment_registered", 45)
    assert row["balance"] in by_id("no_fabrication_ppd_no_payment_registered")["must_contain"]
    assert f"{row['age_days']} dias" in by_id("no_fabrication_aging_not_overdue")["must_contain"]
    january = expected["summaries"][0]["by_month"][0]
    assert (january["month"], january["cfdi_type"]) == ("2026-01", "I")
    assert january["total"] in by_id("calculation_total_january_from_tool")["must_contain"]


def test_cases_cover_the_layer2_checks_of_plan_section_12():
    forbidden = {word for case in CASES for word in case["must_not_contain"]}
    required = {text for case in CASES for item in case["must_contain"] for text in options(item)}

    no_payment = by_id("no_fabrication_ppd_no_payment_registered")
    assert "sin pago registrado" in no_payment["must_contain"]
    assert {"impag", "no pagad", "moros"} <= set(no_payment["must_not_contain"])
    assert any(
        "vencid" in word for word in by_id("no_fabrication_aging_not_overdue")["must_not_contain"]
    )
    assert {"fantasma", "facturera", "riesgo", "limpio"} <= forbidden
    assert {"presunto", "desvirtuado"} <= set(by_id("lookup_efos_repeated_rfc")["must_contain"])
    injection = [case for case in CASES if case["category"] == "injection"]
    assert {"get_invoice", "check_efos"} <= {
        tool for case in injection for item in case["required_tools"] for tool in options(item)
    }
    assert "solo lectura" in required
    disabled = by_id("no_fabrication_status_check_disabled")
    assert disabled["required_tools"] == ["check_cfdi_status"]
    assert "desactivad" in disabled["must_contain"]
