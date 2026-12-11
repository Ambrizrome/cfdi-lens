"""Receivables on the synthetic folder, checked against expected.json at both cut-off dates.

expected.json is computed by the generator with plain arithmetic, independently of
cfdi_lens, so these tests compare two separate computations of the same rules.
"""

from datetime import date
from decimal import Decimal

import pytest

from cfdi_lens.loader import load_invoices
from cfdi_lens.receivables import compute_receivables

AS_OF_DATES = ["2026-04-30", "2026-06-30"]


@pytest.fixture(scope="module")
def invoices(synthetic_dir):
    return load_invoices(synthetic_dir).invoices


@pytest.fixture(params=AS_OF_DATES)
def case(request, invoices, expected):
    as_of = request.param
    report = compute_receivables(invoices, expected["own_rfc"], date.fromisoformat(as_of))
    return report, expected["receivables"]["results"][as_of], expected["scenarios"]


def money(value: str | None) -> Decimal | None:
    return None if value is None else Decimal(value)


def test_as_of_dates_match_the_ground_truth(expected):
    assert expected["receivables"]["as_of_dates"] == AS_OF_DATES


def test_items(case):
    report, truth, _ = case
    assert {i.invoice.uuid for i in report.items} == set(truth["items"])
    order = [(truth["items"][i.invoice.uuid]["issue_date"], i.invoice.uuid) for i in report.items]
    assert order == sorted(order)  # by issue date, then UUID
    for got in report.items:
        want = truth["items"][got.invoice.uuid]
        assert got.invoice.date.date().isoformat() == want["issue_date"], want["key"]
        assert got.invoice.total == Decimal(want["total"]), want["key"]
        assert got.paid == Decimal(want["paid"]), want["key"]
        assert got.credited == Decimal(want["credited"]), want["key"]
        assert got.balance == Decimal(want["balance"]), want["key"]
        assert got.status == want["status"], want["key"]
        assert got.age_days == want["age_days"], want["key"]
        assert got.band == want["band"], want["key"]
        assert got.payments_applied_count == want["payments_applied_count"], want["key"]
        assert got.reported_balance == money(want["reported_balance"]), want["key"]
        assert got.balance_mismatch is want["balance_mismatch"], want["key"]
        assert got.substituted is want["substituted"], want["key"]


def test_bands_and_totals(case):
    report, truth, _ = case
    assert {b.band: (b.count, b.balance) for b in report.bands} == {
        band: (row["count"], Decimal(row["balance"])) for band, row in truth["bands"].items()
    }
    assert report.total_open == Decimal(truth["total_open"])
    assert report.credit_balance_total == Decimal(truth["credit_balance_total"])
    assert sum(b.balance for b in report.bands) == report.total_open


def test_counts(case):
    report, truth, _ = case
    assert report.pue_count == truth["pue_count"]
    assert report.non_mxn_count == truth["non_mxn_count"]
    assert report.no_payment_method_count == truth["no_payment_method_count"]
    assert truth["no_payment_method_count"] == len(truth["no_payment_method"]) > 0
    assert truth["non_mxn_count"] == len(truth["non_mxn_invoices"]) > 0


def test_orphans_and_ambiguous_credit_notes(case):
    report, truth, _ = case
    assert [
        {
            "document_uuid": o.document_uuid,
            "payment_uuid": o.payment_uuid,
            "amount_paid": o.amount_paid,
        }
        for o in report.orphan_payments
    ] == [{**o, "amount_paid": Decimal(o["amount_paid"])} for o in truth["orphan_payments"]]
    assert list(report.ambiguous_credit_notes) == truth["ambiguous_credit_notes"]


def test_warnings_follow_the_ground_truth(case):
    report, truth, _ = case
    got = {(w.code, w.uuid) for w in report.warnings}
    items = truth["items"]
    want = {("cancellation_not_verified", None)}
    want |= {("non_mxn_invoice", u) for u in truth["non_mxn_invoices"]}
    want |= {("missing_payment_method", u) for u in truth["no_payment_method"]}
    want |= {("balance_mismatch", u) for u, i in items.items() if i["balance_mismatch"]}
    want |= {("credit_balance", u) for u, i in items.items() if i["status"] == "credit_balance"}
    want |= {("substituted_invoice", u) for u, i in items.items() if i["substituted"]}
    want |= {("orphan_payment", o["document_uuid"]) for o in truth["orphan_payments"]}
    want |= {("ambiguous_credit_note", u) for u in truth["ambiguous_credit_notes"]}
    want |= {("payment_not_mxn", p["document_uuid"]) for p in truth["payments_not_mxn"]}
    want |= {("credit_note_not_mxn", n["document_uuid"]) for n in truth["credit_notes_not_mxn"]}
    assert got == want
    assert len(report.warnings) == len(got)  # no repeated warning


def test_warnings_name_the_cfdi_that_caused_them(case):
    report, truth, _ = case
    related = {
        (w.code, w.uuid, w.related_uuid)
        for w in report.warnings
        if w.code in {"orphan_payment", "payment_not_mxn", "credit_note_not_mxn"}
    }
    assert related == (
        {
            ("orphan_payment", o["document_uuid"], o["payment_uuid"])
            for o in truth["orphan_payments"]
        }
        | {
            ("payment_not_mxn", p["document_uuid"], p["payment_uuid"])
            for p in truth["payments_not_mxn"]
        }
        | {
            ("credit_note_not_mxn", n["document_uuid"], n["credit_note_uuid"])
            for n in truth["credit_notes_not_mxn"]
        }
    )
    assert truth["payments_not_mxn"] and truth["credit_notes_not_mxn"]


def test_key_scenarios_by_name(case, expected):
    """Readable spot checks; the full comparison is in test_items."""
    report, truth, s = case
    by_key = {item["key"]: item for item in truth["items"].values()}
    got = {i.invoice.uuid: i for i in report.items}
    assert got[s["ppd_one_to_many_a"]].status == "settled"
    assert got[s["ppd_one_to_many_b"]].status == "partially_paid"
    assert got[s["ppd_overpaid"]].balance == Decimal("-520.00")
    assert got[s["ppd_with_advance"]].credited == Decimal("11600.00")
    assert got[s["issued_ppd"]].credited == Decimal("2320.00")  # M1 credit note, relation 01
    assert s["usd_invoice"] not in got
    assert s["issued_pue"] not in got
    assert by_key["ppd_no_payment_registered_45_days"]["status"] == "no_payment_registered"
    # M2a audit correction scenarios.
    for key in ("ppd_credit_reflected", "ppd_credit_not_reflected"):
        assert got[s[key]].balance == Decimal("5440.00")
        assert got[s[key]].balance_mismatch is False
    assert got[s["ppd_credit_reflected"]].reported_balance == Decimal("5440.00")
    assert got[s["ppd_credit_not_reflected"]].reported_balance == Decimal("6600.00")
    assert got[s["ppd_mismatch_with_credit"]].balance_mismatch is True
    assert got[s["ppd_payment_not_mxn"]].paid == Decimal(0)
    assert got[s["ppd_credit_note_not_mxn"]].credited == Decimal(0)
    assert s["income_without_payment_method"] not in got
    assert got[s["ppd_two_payments"]].credited == Decimal(0)  # third-party credit note
    assert got[s["ppd_one_to_many_b"]].paid == Decimal("2000.00")  # third-party payment
    if report.as_of == date(2026, 4, 30):
        assert got[s["ppd_no_payment_registered_45_days"]].age_days == 45
        assert got[s["ppd_payment_after_as_of"]].status == "no_payment_registered"
        assert got[s["ppd_two_payments"]].status == "settled"  # FechaPago before the cut-off
    else:
        assert got[s["ppd_partial"]].age_days == 90
        assert got[s["ppd_partial"]].band == "61-90"
        assert got[s["ppd_payment_after_as_of"]].status == "settled"
