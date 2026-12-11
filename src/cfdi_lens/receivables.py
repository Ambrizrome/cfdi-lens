"""Receivables (cuentas por cobrar) as of a cut-off date. Pure functions: no I/O.

The rules are written out in docs/PLAN.md section 6. They are NOT validated by an accountant
yet (PLAN.md section 13, item 5), and every report carries a note that says so.

All money is Decimal and is never rounded or clipped here. Codes (TipoDeComprobante, Moneda,
MonedaDR, TipoRelacion) are compared as the plain codes the loader stores.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from cfdi_lens.messages import receivables_message
from cfdi_lens.models import Invoice, LoadIssue, PaidDocument

Band = Literal["0-30", "31-60", "61-90", "91+"]
Status = Literal["no_payment_registered", "partially_paid", "settled", "credit_balance"]

BANDS: tuple[Band, ...] = ("0-30", "31-60", "61-90", "91+")
MXN = "MXN"
CREDIT_RELATIONS = frozenset({"01", "07"})  # credit note (01) and advance applied (07)
SUBSTITUTION = "04"
ZERO = Decimal("0.00")


@dataclass(frozen=True)
class ReceivablesWarning:
    """code and message are fixed; uuid and related_uuid are UUIDs validated by the loader."""

    code: str
    message: str
    uuid: str | None = None  # the invoice (or credit note) the warning is about
    related_uuid: str | None = None  # the CFDI that caused it (payment voucher, note, ...)


@dataclass(frozen=True)
class Receivable:
    invoice: Invoice
    paid: Decimal  # sum of ImpPagado applied
    credited: Decimal  # sum of Total of credit notes applied
    balance: Decimal  # total - paid - credited; may be negative
    status: Status
    age_days: int  # as_of minus issue date, in days
    band: Band | None  # None when the balance is not positive
    payments_applied_count: int  # number of DoctoRelacionado applied (not an amount)
    reported_balance: Decimal | None  # ImpSaldoInsoluto of the highest NumParcialidad
    balance_mismatch: bool  # reported_balance is neither balance nor balance + credited
    substituted: bool  # referenced with TipoRelacion 04 by another CFDI


@dataclass(frozen=True)
class BandTotal:
    band: Band
    count: int
    balance: Decimal


@dataclass(frozen=True)
class OrphanPayment:
    """A payment to a UUID that is not in the loaded folder."""

    document_uuid: str  # IdDocumento
    payment_uuid: str  # the type P voucher
    currency: str  # MonedaDR
    amount_paid: Decimal  # ImpPagado


@dataclass(frozen=True)
class ReceivablesReport:
    as_of: date
    items: tuple[Receivable, ...]  # by issue date, then UUID; settled ones included
    bands: tuple[BandTotal, ...]  # always the four bands, in order
    total_open: Decimal  # sum of positive balances
    credit_balance_total: Decimal  # sum of negative balances (zero or negative)
    pue_count: int  # issued PUE income invoices, excluded from the balances
    non_mxn_count: int  # issued PPD income invoices in another currency, skipped
    no_payment_method_count: int  # issued income invoices without MetodoPago, skipped
    orphan_payments: tuple[OrphanPayment, ...]
    ambiguous_credit_notes: tuple[str, ...]  # UUIDs of credit notes not applied
    # Files the loader did not load (skipped, duplicate, over the file limit). A skipped type P
    # voucher leaves its payments out of every balance, so callers show these next to it.
    skipped_files: tuple[LoadIssue, ...]
    warnings: tuple[ReceivablesWarning, ...]  # cancellation_not_verified always first
    criteria_note: str


def aging_band(age_days: int) -> Band:
    """Band for an age in days; the limits are inclusive: 30 is 0-30, 31 is 31-60."""
    if age_days < 0:
        raise ValueError("age_days must not be negative")
    if age_days <= 30:
        return "0-30"
    if age_days <= 60:
        return "31-60"
    if age_days <= 90:
        return "61-90"
    return "91+"


def receivable_status(balance: Decimal, payments_applied_count: int) -> Status:
    if balance < 0:
        return "credit_balance"
    if balance == 0:
        return "settled"
    if payments_applied_count == 0:
        return "no_payment_registered"
    return "partially_paid"


def _on_or_before(moment: datetime, as_of: date) -> bool:
    return moment.date() <= as_of


def _warning(code: str, uuid: str | None = None, related_uuid: str | None = None):
    return ReceivablesWarning(code, receivables_message(code), uuid, related_uuid)


def compute_receivables(
    invoices: Iterable[Invoice],
    own_rfc: str,
    as_of: date,
    *,
    skipped_files: Iterable[LoadIssue] = (),
) -> ReceivablesReport:
    """Receivables of own_rfc at the end of as_of (dates compared by their date part).

    skipped_files are the loader's issues for files it did not load; they are passed through
    unchanged so the result can show that some balances may be incomplete.
    """
    own_rfc = own_rfc.upper()
    ordered = sorted(invoices, key=lambda inv: (inv.date, inv.uuid))
    loaded = {inv.uuid for inv in ordered}
    current = [inv for inv in ordered if _on_or_before(inv.date, as_of)]
    # Always present and always first, so that capping a long warning list never hides it.
    warnings: list[ReceivablesWarning] = [_warning("cancellation_not_verified")]

    # 1. Which issued income invoices are receivables.
    receivables: list[Invoice] = []
    pue_count = non_mxn_count = no_payment_method_count = 0
    for inv in current:
        if inv.cfdi_type != "I" or inv.issuer.rfc != own_rfc:
            continue
        if inv.payment_method is None:
            no_payment_method_count += 1
            warnings.append(_warning("missing_payment_method", inv.uuid))
        elif inv.payment_method == "PUE":
            pue_count += 1
        elif inv.currency != MXN:
            non_mxn_count += 1
            warnings.append(_warning("non_mxn_invoice", inv.uuid))
        else:
            receivables.append(inv)
    receivable_uuids = {inv.uuid for inv in receivables}

    # 2. Payments, indexed by DoctoRelacionado.IdDocumento (never by the P header). Only
    # FechaPago counts, not the voucher's own Fecha. Only P vouchers issued by own_rfc count:
    # one issued by anyone else is ignored, with no warning.
    applied: dict[str, list[PaidDocument]] = {}
    orphans: list[OrphanPayment] = []
    for voucher in ordered:
        if voucher.cfdi_type != "P" or voucher.issuer.rfc != own_rfc:
            continue
        for payment in voucher.payments:
            if not _on_or_before(payment.date, as_of):
                continue
            for doc in payment.documents:
                target = doc.document_uuid
                if target in receivable_uuids:
                    if doc.currency == MXN:
                        applied.setdefault(target, []).append(doc)
                    else:
                        warnings.append(_warning("payment_not_mxn", target, voucher.uuid))
                elif target not in loaded:
                    orphans.append(
                        OrphanPayment(target, voucher.uuid, doc.currency, doc.amount_paid)
                    )
                    warnings.append(_warning("orphan_payment", target, voucher.uuid))

    # 3. Credit notes (type E, relation 01 or 07) issued by own_rfc that relate ONLY one
    # receivable. A credit note issued by anyone else is ignored, with no warning.
    credited: dict[str, Decimal] = {}
    ambiguous: list[str] = []
    for note in current:
        if note.cfdi_type != "E" or note.issuer.rfc != own_rfc:
            continue
        targets = {
            uuid
            for relation in note.relations
            if relation.relation_type in CREDIT_RELATIONS
            for uuid in relation.uuids
        }
        if not targets & receivable_uuids:
            continue
        if len(targets) > 1:
            ambiguous.append(note.uuid)
            warnings.append(_warning("ambiguous_credit_note", note.uuid))
            continue
        (target,) = targets
        if note.currency != MXN:
            warnings.append(_warning("credit_note_not_mxn", target, note.uuid))
            continue
        credited[target] = credited.get(target, ZERO) + note.total

    # 4. Substitution (relation 04): detect and warn only.
    substituted: set[str] = set()
    for other in current:
        for relation in other.relations:
            if relation.relation_type != SUBSTITUTION:
                continue
            for uuid in relation.uuids:
                if uuid in receivable_uuids:
                    substituted.add(uuid)
                    warnings.append(_warning("substituted_invoice", uuid, other.uuid))

    # 5. Balance, status, age and cross-check per receivable.
    items: list[Receivable] = []
    for inv in receivables:
        docs = applied.get(inv.uuid, [])
        paid = sum((doc.amount_paid for doc in docs), ZERO)
        credit = credited.get(inv.uuid, ZERO)
        balance = inv.total - paid - credit
        age_days = (as_of - inv.date.date()).days
        reported = max(docs, key=lambda doc: doc.installment).remaining_balance if docs else None
        # A REP may or may not reflect an applied credit note, so both values are accepted.
        mismatch = reported is not None and reported not in (balance, balance + credit)
        if mismatch:
            warnings.append(_warning("balance_mismatch", inv.uuid))
        if balance < 0:
            warnings.append(_warning("credit_balance", inv.uuid))
        items.append(
            Receivable(
                invoice=inv,
                paid=paid,
                credited=credit,
                balance=balance,
                status=receivable_status(balance, len(docs)),
                age_days=age_days,
                band=aging_band(age_days) if balance > 0 else None,
                payments_applied_count=len(docs),
                reported_balance=reported,
                balance_mismatch=mismatch,
                substituted=inv.uuid in substituted,
            )
        )

    open_items = [item for item in items if item.band is not None]
    return ReceivablesReport(
        as_of=as_of,
        items=tuple(items),
        bands=tuple(
            BandTotal(
                band,
                sum(1 for item in open_items if item.band == band),
                sum((item.balance for item in open_items if item.band == band), ZERO),
            )
            for band in BANDS
        ),
        total_open=sum((item.balance for item in open_items), ZERO),
        credit_balance_total=sum((item.balance for item in items if item.balance < 0), ZERO),
        pue_count=pue_count,
        non_mxn_count=non_mxn_count,
        no_payment_method_count=no_payment_method_count,
        orphan_payments=tuple(orphans),
        ambiguous_credit_notes=tuple(ambiguous),
        skipped_files=tuple(skipped_files),
        warnings=tuple(warnings),
        criteria_note=receivables_message("criteria_note"),
    )
