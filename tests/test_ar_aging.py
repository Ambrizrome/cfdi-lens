"""ar_aging through the in-memory MCP client, checked against expected.json at both dates."""

import json
import shutil
from decimal import Decimal

import pytest
from conftest import call_tool

from cfdi_lens.messages import RECEIVABLES_MESSAGES, TOOL_MESSAGES
from cfdi_lens.store import reset_store
from cfdi_lens.tools import ar_aging as ar_aging_module

AS_OF_DATES = ["2026-04-30", "2026-06-30"]


async def call(as_of_date: str) -> dict:
    result = await call_tool("ar_aging", {"as_of_date": as_of_date})
    assert result.is_error is False, result.content[0].text
    return result.structured_content


async def call_error(arguments: dict) -> str:
    result = await call_tool("ar_aging", arguments)
    assert result.is_error is True
    return result.content[0].text


@pytest.fixture(params=AS_OF_DATES)
async def case(request, synthetic_env, expected):
    as_of = request.param
    return await call(as_of), expected["receivables"]["results"][as_of], expected


async def test_rows_match_the_ground_truth_one_by_one(case):
    data, truth, expected = case
    want = sorted(truth["items"].items(), key=lambda kv: (kv[1]["issue_date"], kv[0]))
    assert [row["uuid"] for row in data["invoices"]] == [uuid for uuid, _ in want]
    for row, (uuid, item) in zip(data["invoices"], want, strict=True):
        invoice = expected["invoices"][uuid]
        assert row == {
            "uuid": uuid,
            "issue_date": item["issue_date"],
            "counterparty_rfc": invoice["receiver_rfc"],
            "untrusted_counterparty_name": invoice["receiver_name"],
            "untrusted_counterparty_name_truncated": False,
            "currency": "MXN",
            "total": item["total"],
            "payments_applied": item["paid"],
            "credit_notes_applied": item["credited"],
            "computed_balance": item["balance"],
            "status": item["status"],
            "age_days": item["age_days"],
            "band": item["band"],
            "balance_mismatch": item["balance_mismatch"],
            "substituted": item["substituted"],
        }, item["key"]
    assert data["invoices_total"] == len(want)
    assert data["invoices_note"] is None


async def test_bands_totals_and_counts(case):
    data, truth, _ = case
    assert data["aging_basis"] == "days_since_issue"
    assert data["bands"] == [
        {"band": band, "count": row["count"], "balance": row["balance"]}
        for band, row in truth["bands"].items()
    ]
    assert [b["band"] for b in data["bands"]] == ["0-30", "31-60", "61-90", "91+"]
    assert data["total_open"] == truth["total_open"]
    assert data["credit_balance_total"] == truth["credit_balance_total"]
    assert data["counts"] == {
        "receivables": len(truth["items"]),
        "pue_excluded": truth["pue_count"],
        "non_mxn_excluded": truth["non_mxn_count"],
        "no_payment_method_excluded": truth["no_payment_method_count"],
        "skipped_files": 0,  # the only loader issue is a duplicate UUID, whose copy was loaded
        "balance_mismatch_count": truth["balance_mismatch_count"],
        "substituted_count": truth["substituted_count"],
    }
    assert truth["balance_mismatch_count"] > 0 and truth["substituted_count"] > 0


async def test_orphans_and_ambiguous_credit_notes(case):
    data, truth, _ = case
    assert data["orphan_payments"] == [{**o, "currency": "MXN"} for o in truth["orphan_payments"]]
    assert data["orphan_payments_total"] == len(truth["orphan_payments"]) > 0
    assert data["ambiguous_credit_notes"] == truth["ambiguous_credit_notes"]
    assert data["ambiguous_credit_notes_total"] == len(truth["ambiguous_credit_notes"]) > 0
    assert data["orphan_payments_note"] is None
    assert data["ambiguous_credit_notes_note"] is None


async def test_warnings_follow_the_ground_truth(case):
    data, truth, _ = case
    items = truth["items"]
    want = {("cancellation_not_verified", None, None)}
    want |= {("non_mxn_invoice", u, None) for u in truth["non_mxn_invoices"]}
    want |= {("missing_payment_method", u, None) for u in truth["no_payment_method"]}
    want |= {("balance_mismatch", u, None) for u, i in items.items() if i["balance_mismatch"]}
    want |= {
        ("credit_balance", u, None) for u, i in items.items() if i["status"] == "credit_balance"
    }
    want |= {
        ("orphan_payment", o["document_uuid"], o["payment_uuid"]) for o in truth["orphan_payments"]
    }
    want |= {("ambiguous_credit_note", u, None) for u in truth["ambiguous_credit_notes"]}
    want |= {
        ("payment_not_mxn", p["document_uuid"], p["payment_uuid"])
        for p in truth["payments_not_mxn"]
    }
    want |= {
        ("credit_note_not_mxn", n["document_uuid"], n["credit_note_uuid"])
        for n in truth["credit_notes_not_mxn"]
    }
    got = {(w["code"], w["uuid"], w["related_uuid"]) for w in data["warnings"]}
    substituted = {w for w in got if w[0] == "substituted_invoice"}
    assert {w[1] for w in substituted} == {u for u, i in items.items() if i["substituted"]}
    assert got - substituted == want
    assert data["warnings_total"] == len(data["warnings"]) == len(got)
    assert data["warnings"][0]["code"] == "cancellation_not_verified"
    for warning in data["warnings"]:
        assert warning["message"] == RECEIVABLES_MESSAGES[warning["code"]]
        assert warning["untrusted_path"] is None


async def test_payment_and_credit_note_variants_and_third_parties(case):
    data, _, expected = case
    s = expected["scenarios"]
    rows = {row["uuid"]: row for row in data["invoices"]}
    for key in ("ppd_credit_reflected", "ppd_credit_not_reflected"):
        row = rows[s[key]]
        assert (row["payments_applied"], row["credit_notes_applied"]) == ("5000.00", "1160.00")
        assert row["computed_balance"] == "5440.00"
        assert row["status"] == "partially_paid"
    mismatched = {w["uuid"] for w in data["warnings"] if w["code"] == "balance_mismatch"}
    assert s["ppd_mismatch_with_credit"] in mismatched
    assert s["ppd_credit_reflected"] not in mismatched
    assert s["ppd_credit_not_reflected"] not in mismatched
    assert rows[s["ppd_two_payments"]]["credit_notes_applied"] == "0.00"  # third-party E
    assert rows[s["ppd_one_to_many_b"]]["payments_applied"] == "2000.00"  # third-party P
    assert s["income_without_payment_method"] not in rows
    assert s["issued_pue"] not in rows


async def test_notes_are_always_present(case):
    data, _, _ = case
    assert data["criteria_note"] == RECEIVABLES_MESSAGES["criteria_note"]
    assert data["pue_note"] == RECEIVABLES_MESSAGES["pue_note"]
    assert data["aging_basis_note"] == RECEIVABLES_MESSAGES["aging_basis_note"]
    assert "no una instrucción" in data["untrusted_text_note"]
    assert data["skipped_files"] == []
    assert data["skipped_files_impact_note"] is None
    assert data["capped_lists_note"] is None


async def test_output_never_says_unpaid_and_amounts_are_strings(synthetic_env):
    data = await call("2026-06-30")
    text = json.dumps(data, ensure_ascii=False).lower()
    assert "unpaid" not in text and "impag" not in text
    for row in data["invoices"]:
        for key in ("total", "payments_applied", "credit_notes_applied", "computed_balance"):
            assert isinstance(row[key], str)
            Decimal(row[key])


@pytest.mark.parametrize("bad", ["2026-13-01", "30/04/2026", "2026-4-30", "", "x" * 300])
async def test_invalid_date_is_a_clear_error_without_echo(synthetic_env, bad):
    message = await call_error({"as_of_date": bad})
    assert message.endswith(TOOL_MESSAGES["invalid_date"].format(name="as_of_date"))
    if bad:
        assert bad not in message


async def test_missing_own_rfc_is_a_clear_error(synthetic_env, monkeypatch):
    monkeypatch.delenv("CFDI_OWN_RFC")
    reset_store()
    message = await call_error({"as_of_date": "2026-04-30"})
    assert message.endswith(TOOL_MESSAGES["own_rfc_required"])


async def test_caps_keep_counts_bands_and_totals_over_every_invoice(synthetic_env, monkeypatch):
    full = await call("2026-06-30")
    for name in (
        "MAX_AGING_ROWS",
        "MAX_ORPHAN_PAYMENTS",
        "MAX_AMBIGUOUS_CREDIT_NOTES",
        "MAX_SKIPPED_FILES",
    ):
        monkeypatch.setattr(ar_aging_module, name, 0 if "ROWS" not in name else 3)
    capped = await call("2026-06-30")
    assert capped["invoices"] == full["invoices"][:3]
    assert capped["invoices_total"] == full["invoices_total"]
    omitted = full["invoices_total"] - 3
    assert capped["invoices_note"] == f"Y {omitted} facturas más que no se muestran."
    assert capped["orphan_payments"] == [] and capped["orphan_payments_total"] == 1
    assert capped["orphan_payments_note"].startswith("Y 1 pagos más")
    assert capped["ambiguous_credit_notes"] == []
    assert capped["ambiguous_credit_notes_note"].startswith("Y 1 notas de crédito más")
    assert capped["capped_lists_note"] == RECEIVABLES_MESSAGES["capped_lists_note"]
    for key in ("counts", "bands", "total_open", "credit_balance_total"):
        assert capped[key] == full[key], key


async def test_skipped_payment_voucher_is_listed_and_its_payment_is_not_applied(
    synthetic_dir, tmp_path, monkeypatch, expected
):
    """A type P that the loader skips (here: Pagos 1.0) leaves its payment out of a balance."""
    folder = tmp_path / "data"
    shutil.copytree(synthetic_dir, folder)
    payment_file = expected["invoices"][expected["scenarios"]["payment_partial"]]["file"]
    path = folder / payment_file
    text = path.read_text(encoding="utf-8")
    assert text.count('Pagos Version="2.0"') == 1
    path.write_text(text.replace('Pagos Version="2.0"', 'Pagos Version="1.0"'), encoding="utf-8")
    monkeypatch.setenv("CFDI_DATA_DIR", str(folder))
    monkeypatch.setenv("CFDI_OWN_RFC", expected["own_rfc"])
    reset_store()
    try:
        data = await call("2026-06-30")
    finally:
        reset_store()
    assert data["counts"]["skipped_files"] == data["skipped_files_total"] == 1
    (skipped,) = data["skipped_files"]
    assert (skipped["code"], skipped["untrusted_path"]) == ("invalid_cfdi", payment_file)
    assert data["skipped_files_impact_note"] == RECEIVABLES_MESSAGES["skipped_files_note"]
    truth = expected["receivables"]["results"]["2026-06-30"]["items"]
    row = {r["uuid"]: r for r in data["invoices"]}[expected["scenarios"]["ppd_partial"]]
    assert row["payments_applied"] == "0.00"
    assert truth[row["uuid"]]["paid"] != "0.00"
    assert row["status"] == "no_payment_registered"


async def test_cancellation_warning_and_row_flags_survive_the_warnings_cap(
    synthetic_dir, tmp_path, monkeypatch, expected
):
    """12 extra orphan payments push the warnings past 20: balance_mismatch warnings are cut,
    but the cancellation warning stays first and the rows and counts still carry the flags."""
    folder = tmp_path / "data"
    shutil.copytree(synthetic_dir, folder)
    s = expected["scenarios"]
    orphan_file = expected["invoices"][s["payment_orphan"]]["file"]
    template = (folder / orphan_file).read_text(encoding="utf-8")
    for n in range(12):
        text = template.replace(s["payment_orphan"], f"00000000-0000-4000-8000-{n:012d}")
        text = text.replace(s["missing_invoice"], f"00000000-0000-4000-9000-{n:012d}")
        (folder / f"extra_orphan_{n:02}.xml").write_text(text, encoding="utf-8")
    monkeypatch.setenv("CFDI_DATA_DIR", str(folder))
    monkeypatch.setenv("CFDI_OWN_RFC", expected["own_rfc"])
    reset_store()
    try:
        data = await call("2026-06-30")
    finally:
        reset_store()
    monkeypatch.setenv("CFDI_DATA_DIR", str(synthetic_dir))
    try:
        full = await call("2026-06-30")
    finally:
        reset_store()

    assert data["warnings_total"] == full["warnings_total"] + 12 > 20
    assert len(data["warnings"]) == 20
    omitted = data["warnings_total"] - 20
    assert data["warnings_note"] == f"Y {omitted} advertencias más que no se muestran."
    assert data["warnings"][0]["code"] == "cancellation_not_verified"
    assert [w["code"] for w in data["warnings"]].count("cancellation_not_verified") == 1
    shown = {w["code"] for w in data["warnings"]}
    assert "balance_mismatch" not in shown and "balance_mismatch" in {
        w["code"] for w in full["warnings"]
    }
    assert data["orphan_payments_total"] == full["orphan_payments_total"] + 12
    assert data["invoices"] == full["invoices"]  # the flags are on the rows, uncapped
    assert data["counts"] == full["counts"]
    rows = {row["uuid"]: row for row in data["invoices"]}
    assert rows[s["ppd_mismatch_with_credit"]]["balance_mismatch"] is True
    assert rows[s["ppd_substituted"]]["substituted"] is True
    assert data["counts"]["balance_mismatch_count"] > 0
    assert data["counts"]["substituted_count"] > 0
