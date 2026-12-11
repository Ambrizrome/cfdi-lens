"""Receivables rules, unit by unit, on hand-built invoices (no XML, no files)."""

import ast
from dataclasses import replace
from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest
from conftest import REPO_ROOT

from cfdi_lens.messages import RECEIVABLES_MESSAGES
from cfdi_lens.models import Invoice, LoadIssue, PaidDocument, Party, Payment, Relation
from cfdi_lens.receivables import aging_band, compute_receivables, receivable_status

OWN = "EKU9003173C9"
CLIENT = "AAA010101AAA"
AS_OF = date(2026, 4, 30)
FIRST_FILE_UUID = "00000000-0000-4000-8000-{:012d}"


def uid(n: int) -> str:
    return FIRST_FILE_UUID.format(n)


def at(day: str) -> datetime:
    return datetime.fromisoformat(day + "T10:00:00")


def cfdi(
    n: int,
    day: str,
    *,
    cfdi_type: str = "I",
    total: str = "1000.00",
    method: str | None = "PPD",
    currency: str = "MXN",
    issuer: str = OWN,
    receiver: str = CLIENT,
    relations: tuple[Relation, ...] = (),
    payments: tuple[Payment, ...] = (),
) -> Invoice:
    return Invoice(
        uuid=uid(n),
        version="4.0",
        cfdi_type=cfdi_type,
        date=at(day),
        serie=None,
        folio=None,
        issuer=Party(issuer, None),
        receiver=Party(receiver, None),
        subtotal=Decimal(total),
        total=Decimal(total),
        currency=currency,
        payment_method=method,
        concept_descriptions=(),
        source_file=f"{n}.xml",
        relations=relations,
        payments=payments,
    )


def paid(target: int, amount: str, installment: int, before: str, after: str, currency="MXN"):
    return PaidDocument(
        document_uuid=uid(target),
        currency=currency,
        exchange_rate=Decimal(1),
        installment=installment,
        previous_balance=Decimal(before),
        amount_paid=Decimal(amount),
        remaining_balance=Decimal(after),
    )


def voucher(n: int, payment_day: str, *docs: PaidDocument, day: str | None = None, issuer=OWN):
    amount = sum((d.amount_paid for d in docs), Decimal(0))
    payment = Payment(at(payment_day), "MXN", amount, tuple(docs))
    return cfdi(
        n,
        day or payment_day,
        cfdi_type="P",
        total="0",
        method=None,
        currency="XXX",
        issuer=issuer,
        payments=(payment,),
    )


def note(
    n: int,
    day: str,
    total: str,
    *relations: tuple[str, tuple[int, ...]],
    currency="MXN",
    issuer=OWN,
):
    return cfdi(
        n,
        day,
        cfdi_type="E",
        total=total,
        method="PUE",
        currency=currency,
        issuer=issuer,
        receiver=CLIENT if issuer == OWN else OWN,
        relations=tuple(
            Relation(rel, tuple(uid(t) for t in targets)) for rel, targets in relations
        ),
    )


def report(*invoices: Invoice, as_of: date = AS_OF):
    return compute_receivables(invoices, OWN, as_of)


def item(rep, n: int):
    (found,) = [i for i in rep.items if i.invoice.uuid == uid(n)]
    return found


def codes(rep) -> list[tuple[str, str | None, str | None]]:
    return [(w.code, w.uuid, w.related_uuid) for w in rep.warnings]


def test_module_does_no_io():
    tree = ast.parse((REPO_ROOT / "src" / "cfdi_lens" / "receivables.py").read_text())
    modules = {
        alias.name if isinstance(node, ast.Import) else node.module
        for node in ast.walk(tree)
        if isinstance(node, ast.Import | ast.ImportFrom)
        for alias in node.names
    }
    assert modules <= {
        "__future__",
        "collections.abc",
        "dataclasses",
        "datetime",
        "decimal",
        "typing",
        "cfdi_lens.messages",
        "cfdi_lens.models",
    }, modules


@pytest.mark.parametrize(
    ("days", "band"),
    [
        (0, "0-30"),
        (30, "0-30"),
        (31, "31-60"),
        (60, "31-60"),
        (61, "61-90"),
        (90, "61-90"),
        (91, "91+"),
        (400, "91+"),
    ],
)
def test_band_limits_are_inclusive(days, band):
    assert aging_band(days) == band
    issued = (AS_OF - timedelta(days=days)).isoformat()
    rep = report(cfdi(1, issued))
    assert item(rep, 1).age_days == days
    assert item(rep, 1).band == band


def test_negative_age_is_rejected():
    with pytest.raises(ValueError):
        aging_band(-1)


def test_age_uses_the_date_part_only():
    late_in_the_day = replace(cfdi(1, "2026-03-31"), date=datetime(2026, 3, 31, 23, 59, 59))
    assert item(report(late_in_the_day), 1).age_days == 30


@pytest.mark.parametrize(
    ("balance", "payments", "status"),
    [
        ("100.00", 0, "no_payment_registered"),
        ("100.00", 1, "partially_paid"),
        ("0.00", 2, "settled"),
        ("0", 0, "settled"),
        ("-0.01", 1, "credit_balance"),
    ],
)
def test_status(balance, payments, status):
    assert receivable_status(Decimal(balance), payments) == status


def test_ppd_without_complement_is_no_payment_registered():
    rep = report(cfdi(1, "2026-03-16", total="23200.00"))
    (only,) = rep.items
    assert only.status == "no_payment_registered"
    assert only.balance == Decimal("23200.00")
    assert only.payments_applied_count == 0
    assert only.reported_balance is None and only.balance_mismatch is False
    assert (only.age_days, only.band) == (45, "31-60")


def test_two_payments_settle_and_leave_the_bands():
    rep = report(
        cfdi(1, "2026-03-02", total="11600.00"),
        voucher(2, "2026-03-20", paid(1, "5800.00", 1, "11600.00", "5800.00")),
        voucher(3, "2026-04-10", paid(1, "5800.00", 2, "5800.00", "0.00")),
    )
    settled = item(rep, 1)
    assert (settled.status, settled.balance, settled.band) == ("settled", Decimal("0.00"), None)
    assert settled.payments_applied_count == 2
    assert rep.total_open == Decimal(0)
    assert all(b.count == 0 for b in rep.bands)


def test_one_payment_settles_two_invoices():
    rep = report(
        cfdi(1, "2026-03-05", total="3480.00"),
        cfdi(2, "2026-03-06", total="4640.00"),
        voucher(
            3,
            "2026-03-25",
            paid(1, "3480.00", 1, "3480.00", "0.00"),
            paid(2, "2000.00", 1, "4640.00", "2640.00"),
        ),
    )
    assert item(rep, 1).status == "settled"
    assert (item(rep, 2).status, item(rep, 2).balance) == ("partially_paid", Decimal("2640.00"))
    assert item(rep, 2).balance_mismatch is False
    assert rep.total_open == Decimal("2640.00")


def test_payment_after_as_of_is_ignored_and_fecha_pago_counts():
    invoice = cfdi(1, "2026-04-20", total="9280.00")
    late = voucher(2, "2026-05-15", paid(1, "9280.00", 1, "9280.00", "0.00"))
    early_late_voucher = voucher(
        3, "2026-04-10", paid(1, "1000.00", 1, "9280.00", "8280.00"), day="2026-05-04"
    )
    assert item(report(invoice, late), 1).status == "no_payment_registered"
    assert item(report(invoice, late, as_of=date(2026, 5, 15)), 1).status == "settled"
    # The voucher was issued after the cut-off but the payment was made before it.
    assert item(report(invoice, early_late_voucher), 1).paid == Decimal("1000.00")


def test_invoices_and_credit_notes_after_as_of_are_ignored():
    rep = report(
        cfdi(1, "2026-04-30", total="100.00"),
        cfdi(2, "2026-05-01", total="200.00"),
        note(3, "2026-05-01", "50.00", ("01", (1,))),
    )
    assert [i.invoice.uuid for i in rep.items] == [uid(1)]
    assert item(rep, 1).credited == Decimal(0)


def test_overpayment_is_a_credit_balance_not_clipped():
    rep = report(
        cfdi(1, "2026-03-10", total="3480.00"),
        voucher(2, "2026-03-20", paid(1, "2000.00", 1, "3480.00", "1480.00")),
        voucher(3, "2026-03-28", paid(1, "2000.00", 2, "1480.00", "0.00")),
    )
    over = item(rep, 1)
    assert (over.status, over.balance, over.band) == ("credit_balance", Decimal("-520.00"), None)
    assert rep.credit_balance_total == Decimal("-520.00")
    assert rep.total_open == Decimal(0)
    assert ("credit_balance", uid(1), None) in codes(rep)


def test_mismatch_uses_the_highest_installment():
    invoice = cfdi(1, "2026-03-02", total="1000.00")
    # The voucher with installment 2 sorts first (earlier Fecha, lower UUID) and was
    # registered first, so neither file order nor date order picks it as the last one.
    second = voucher(2, "2026-03-20", paid(1, "100.00", 2, "600.00", "550.00"), day="2026-03-19")
    first = voucher(3, "2026-03-20", paid(1, "400.00", 1, "1000.00", "600.00"))
    rep = report(invoice, first, second)
    mismatch = item(rep, 1)
    assert mismatch.balance == Decimal("500.00")
    assert mismatch.reported_balance == Decimal("550.00")
    assert mismatch.balance_mismatch is True
    assert ("balance_mismatch", uid(1), None) in codes(rep)
    fixed = voucher(2, "2026-03-20", paid(1, "100.00", 2, "600.00", "500.00"), day="2026-03-19")
    assert item(report(invoice, first, fixed), 1).balance_mismatch is False


@pytest.mark.parametrize(
    ("previous", "reported", "mismatch"),
    [
        ("10440.00", "5440.00", False),  # (a) the REP reflects the credit note
        ("11600.00", "6600.00", False),  # (b) the REP does not reflect it
        ("11600.00", "6000.00", True),  # (c) it equals neither accepted value
    ],
)
def test_cross_check_with_a_credit_note_accepts_two_values(previous, reported, mismatch):
    rep = report(
        cfdi(1, "2026-03-03", total="11600.00"),
        note(2, "2026-03-09", "1160.00", ("01", (1,))),
        voucher(3, "2026-03-23", paid(1, "5000.00", 1, previous, reported)),
    )
    checked = item(rep, 1)
    assert (checked.paid, checked.credited) == (Decimal("5000.00"), Decimal("1160.00"))
    assert checked.balance == Decimal("5440.00")
    assert checked.reported_balance == Decimal(reported)
    assert checked.balance_mismatch is mismatch
    assert (("balance_mismatch", uid(1), None) in codes(rep)) is mismatch


@pytest.mark.parametrize(("reported", "mismatch"), [("600.00", False), ("1000.00", True)])
def test_cross_check_without_credit_notes_is_unchanged(reported, mismatch):
    # (d) With no credit note applied, the only accepted value is the computed balance.
    rep = report(
        cfdi(1, "2026-03-03", total="1000.00"),
        voucher(2, "2026-03-23", paid(1, "400.00", 1, "1000.00", reported)),
    )
    assert item(rep, 1).balance == Decimal("600.00")
    assert item(rep, 1).balance_mismatch is mismatch
    assert (("balance_mismatch", uid(1), None) in codes(rep)) is mismatch


@pytest.mark.parametrize(
    "unapplied",
    [
        note(3, "2026-03-09", "100.00", ("01", (1, 2))),  # ambiguous: relates two invoices
        note(3, "2026-03-09", "100.00", ("01", (1,)), currency="USD"),  # not MXN
        note(3, "2026-03-09", "100.00", ("01", (1,)), issuer=CLIENT),  # issued by a third party
    ],
    ids=["ambiguous", "usd", "third_party"],
)
def test_cross_check_never_adds_a_credit_note_that_was_not_applied(unapplied):
    # The REP reports balance + the note's total. That is acceptable only for an applied
    # note, so here it must be a mismatch.
    rep = report(
        cfdi(1, "2026-03-03", total="1000.00"),
        cfdi(2, "2026-03-04", total="2000.00"),
        unapplied,
        voucher(4, "2026-03-23", paid(1, "400.00", 1, "1000.00", "700.00")),
    )
    checked = item(rep, 1)
    assert (checked.paid, checked.credited) == (Decimal("400.00"), Decimal(0))
    assert checked.balance == Decimal("600.00")
    assert checked.reported_balance == checked.balance + unapplied.total
    assert checked.balance_mismatch is True
    assert ("balance_mismatch", uid(1), None) in codes(rep)


@pytest.mark.parametrize("relation", ["01", "07"])
def test_credit_note_relating_only_one_invoice_is_applied(relation):
    rep = report(
        cfdi(1, "2026-04-05", total="34800.00"),
        note(2, "2026-04-05", "11600.00", (relation, (1,))),
    )
    applied = item(rep, 1)
    assert (applied.credited, applied.balance) == (Decimal("11600.00"), Decimal("23200.00"))
    assert applied.status == "no_payment_registered"
    assert rep.ambiguous_credit_notes == ()


def test_credit_note_with_other_relation_is_not_applied():
    rep = report(cfdi(1, "2026-04-05"), note(2, "2026-04-06", "100.00", ("03", (1,))))
    assert item(rep, 1).credited == Decimal(0)


def test_credit_note_relating_two_invoices_is_ambiguous_and_not_applied():
    rep = report(
        cfdi(1, "2026-03-16", total="23200.00"),
        cfdi(2, "2026-03-10", total="3480.00"),
        note(3, "2026-04-20", "1160.00", ("01", (1, 2))),
    )
    assert item(rep, 1).credited == item(rep, 2).credited == Decimal(0)
    assert rep.ambiguous_credit_notes == (uid(3),)
    assert ("ambiguous_credit_note", uid(3), None) in codes(rep)


def test_credit_note_split_in_two_groups_is_also_ambiguous():
    rep = report(
        cfdi(1, "2026-03-16"),
        cfdi(2, "2026-03-10"),
        note(3, "2026-04-20", "100.00", ("01", (1,)), ("07", (2,))),
    )
    assert rep.ambiguous_credit_notes == (uid(3),)


def test_credit_note_not_relating_receivables_is_ignored():
    # For example a supplier's credit note on an invoice we received.
    rep = report(cfdi(1, "2026-03-16"), note(2, "2026-04-01", "100.00", ("01", (8, 9))))
    assert rep.ambiguous_credit_notes == ()
    assert [c for c, _, _ in codes(rep)] == ["cancellation_not_verified"]


def test_credit_note_in_another_currency_is_not_applied():
    rep = report(
        cfdi(1, "2026-03-16"), note(2, "2026-04-01", "10.00", ("01", (1,)), currency="USD")
    )
    assert item(rep, 1).credited == Decimal(0)
    assert ("credit_note_not_mxn", uid(1), uid(2)) in codes(rep)


def test_payment_in_another_currency_is_not_applied():
    rep = report(
        cfdi(1, "2026-03-16"),
        voucher(2, "2026-04-01", paid(1, "10.00", 1, "1000.00", "990.00", currency="USD")),
    )
    assert item(rep, 1).paid == Decimal(0)
    assert item(rep, 1).status == "no_payment_registered"
    assert ("payment_not_mxn", uid(1), uid(2)) in codes(rep)


def test_orphan_payment_is_counted_not_applied():
    rep = report(
        cfdi(1, "2026-03-16", total="500.00"),
        voucher(2, "2026-04-12", paid(9, "1000.00", 1, "1000.00", "0.00")),
    )
    (orphan,) = rep.orphan_payments
    assert (orphan.document_uuid, orphan.payment_uuid) == (uid(9), uid(2))
    assert orphan.amount_paid == Decimal("1000.00")
    assert item(rep, 1).paid == Decimal(0)
    assert ("orphan_payment", uid(9), uid(2)) in codes(rep)


def test_received_payment_vouchers_are_not_orphans_of_receivables():
    rep = report(voucher(2, "2026-04-12", paid(9, "10.00", 1, "10.00", "0.00"), issuer=CLIENT))
    assert rep.orphan_payments == ()


def test_third_party_payment_naming_an_own_invoice_is_ignored():
    rep = report(
        cfdi(1, "2026-03-16", total="500.00"),
        voucher(
            2,
            "2026-04-12",
            paid(1, "500.00", 1, "500.00", "0.00"),
            paid(9, "10.00", 1, "10.00", "0.00"),  # a UUID with no file: not an orphan either
            paid(1, "5.00", 2, "0.00", "0.00", currency="USD"),  # no payment_not_mxn either
            issuer=CLIENT,
        ),
    )
    ignored = item(rep, 1)
    assert (ignored.paid, ignored.balance) == (Decimal(0), Decimal("500.00"))
    assert ignored.status == "no_payment_registered"
    assert ignored.payments_applied_count == 0 and ignored.reported_balance is None
    assert rep.orphan_payments == ()
    assert codes(rep) == [("cancellation_not_verified", None, None)]


def test_third_party_credit_note_naming_an_own_invoice_is_ignored():
    rep = report(
        cfdi(1, "2026-03-16", total="500.00"),
        cfdi(2, "2026-03-17", total="700.00"),
        note(3, "2026-04-01", "100.00", ("01", (1,)), issuer=CLIENT),
        note(4, "2026-04-01", "100.00", ("01", (1, 2)), issuer=CLIENT),  # not ambiguous
        note(5, "2026-04-01", "10.00", ("07", (2,)), currency="USD", issuer=CLIENT),
    )
    assert item(rep, 1).credited == item(rep, 2).credited == Decimal(0)
    assert item(rep, 1).balance == Decimal("500.00")
    assert rep.ambiguous_credit_notes == ()
    assert codes(rep) == [("cancellation_not_verified", None, None)]


def test_own_credit_note_is_still_applied_next_to_a_third_party_one():
    rep = report(
        cfdi(1, "2026-03-16", total="500.00"),
        note(2, "2026-04-01", "100.00", ("01", (1,))),
        note(3, "2026-04-01", "100.00", ("01", (1,)), issuer=CLIENT),
    )
    assert (item(rep, 1).credited, item(rep, 1).balance) == (Decimal("100.00"), Decimal("400.00"))


def test_payment_to_a_loaded_non_receivable_is_not_an_orphan():
    rep = report(
        cfdi(1, "2026-03-16", method="PUE"),
        voucher(2, "2026-04-12", paid(1, "10.00", 1, "10.00", "0.00")),
    )
    assert rep.orphan_payments == () and rep.items == ()


def test_non_mxn_invoice_is_skipped_and_counted():
    rep = report(cfdi(1, "2026-04-02", currency="USD", total="1160.00"), cfdi(2, "2026-04-02"))
    assert [i.invoice.uuid for i in rep.items] == [uid(2)]
    assert rep.non_mxn_count == 1
    assert ("non_mxn_invoice", uid(1), None) in codes(rep)
    assert rep.total_open == Decimal("1000.00")


def test_pue_is_excluded_but_counted():
    rep = report(cfdi(1, "2026-01-10", method="PUE"), cfdi(2, "2026-03-10", method="PUE"))
    assert rep.items == ()
    assert rep.pue_count == 2


def test_invoice_without_payment_method_is_skipped_with_a_warning():
    rep = report(cfdi(1, "2026-03-10", method=None))
    assert rep.items == ()
    assert rep.no_payment_method_count == 1
    assert ("missing_payment_method", uid(1), None) in codes(rep)


def test_payment_voucher_with_currency_xxx_is_not_a_non_mxn_invoice():
    rep = report(cfdi(1, "2026-03-02"), voucher(2, "2026-03-20", paid(1, "1.00", 1, "1000", "999")))
    assert rep.non_mxn_count == 0
    assert item(rep, 1).paid == Decimal("1.00")


def test_received_and_other_types_are_not_receivables():
    rep = report(
        cfdi(1, "2026-03-02", issuer=CLIENT, receiver=OWN),
        cfdi(2, "2026-03-02", cfdi_type="T", method=None),
    )
    assert rep.items == () and rep.no_payment_method_count == 0


def test_own_rfc_is_compared_in_uppercase():
    assert len(compute_receivables([cfdi(1, "2026-03-02")], OWN.lower(), AS_OF).items) == 1


def test_substitution_is_detected_and_warned_only():
    rep = report(
        cfdi(1, "2026-03-12", total="6960.00"),
        cfdi(2, "2026-03-13", total="6960.00", relations=(Relation("04", (uid(1),)),)),
    )
    assert item(rep, 1).substituted is True
    assert item(rep, 2).substituted is False
    assert item(rep, 1).balance == Decimal("6960.00")
    assert ("substituted_invoice", uid(1), uid(2)) in codes(rep)


def test_bands_and_totals():
    rep = report(
        cfdi(1, "2026-04-20", total="100.00"),  # 10 days
        cfdi(2, "2026-03-16", total="200.00"),  # 45 days
        cfdi(3, "2026-01-20", total="300.00"),  # 100 days
        cfdi(4, "2026-01-21", total="400.00"),  # 99 days
    )
    assert [(b.band, b.count, b.balance) for b in rep.bands] == [
        ("0-30", 1, Decimal("100.00")),
        ("31-60", 1, Decimal("200.00")),
        ("61-90", 0, Decimal(0)),
        ("91+", 2, Decimal("700.00")),
    ]
    assert rep.total_open == Decimal("1000.00")


def test_always_warns_that_cancellation_was_not_checked_and_adds_the_criteria_note():
    rep = report()
    assert codes(rep) == [("cancellation_not_verified", None, None)]
    assert rep.warnings[0].message == RECEIVABLES_MESSAGES["cancellation_not_verified"]
    assert "contador" in rep.criteria_note
    assert rep.criteria_note == RECEIVABLES_MESSAGES["criteria_note"]


def test_cancellation_warning_comes_first_so_a_capped_list_keeps_it():
    rep = report(
        cfdi(1, "2026-03-16", method=None),
        cfdi(2, "2026-03-16", currency="USD"),
        voucher(3, "2026-04-12", paid(9, "10.00", 1, "10.00", "0.00")),
    )
    assert [c for c, _, _ in codes(rep)] == [
        "cancellation_not_verified",
        "missing_payment_method",
        "non_mxn_invoice",
        "orphan_payment",
    ]


def test_skipped_files_are_passed_through_unchanged():
    skipped = (
        LoadIssue("pagos/p1.xml", "invalid_cfdi", "fijo"),
        LoadIssue(None, "too_many_files", "fijo"),
    )
    rep = compute_receivables([cfdi(1, "2026-03-16")], OWN, AS_OF, skipped_files=iter(skipped))
    assert rep.skipped_files == skipped
    assert report(cfdi(1, "2026-03-16")).skipped_files == ()
    assert item(rep, 1).balance == Decimal("1000.00")  # balances are computed as before


def test_money_stays_decimal():
    rep = report(
        cfdi(1, "2026-03-02", total="1000.10"),
        voucher(2, "2026-03-20", paid(1, "0.05", 1, "1000.10", "1000.05")),
    )
    only = item(rep, 1)
    for value in (only.paid, only.credited, only.balance, rep.total_open):
        assert isinstance(value, Decimal)
    assert only.balance == Decimal("1000.05")
