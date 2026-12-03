"""Pure query functions over loaded invoices. Money stays Decimal."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from types import MappingProxyType
from typing import Literal

from cfdi_mcp.models import Invoice

Role = Literal["issued", "received"]
CfdiType = Literal["I", "E", "P"]


def invoice_role(invoice: Invoice, own_rfc: str | None) -> Role | None:
    """issued if the own company is the issuer, received if it is the receiver, else None."""
    if own_rfc is None:
        return None
    if invoice.issuer.rfc == own_rfc:
        return "issued"
    if invoice.receiver.rfc == own_rfc:
        return "received"
    return None


def _counterparty_matches(invoice: Invoice, rfc: str, role: Role | None) -> bool:
    if role == "issued":
        return invoice.receiver.rfc == rfc
    if role == "received":
        return invoice.issuer.rfc == rfc
    return rfc in (invoice.issuer.rfc, invoice.receiver.rfc)


def filter_invoices(
    invoices: Iterable[Invoice],
    *,
    date_from: date,
    date_to: date,
    cfdi_type: CfdiType | None = None,
    counterparty_rfc: str | None = None,
    role: Role | None = None,
    own_rfc: str | None = None,
) -> list[Invoice]:
    """Invoices whose Fecha (date part) is in [date_from, date_to], sorted by date then UUID."""
    if role is not None and own_rfc is None:
        raise ValueError("role filter needs own_rfc")
    matches = [
        inv
        for inv in invoices
        if date_from <= inv.date.date() <= date_to
        and (cfdi_type is None or inv.cfdi_type == cfdi_type)
        and (role is None or invoice_role(inv, own_rfc) == role)
        and (counterparty_rfc is None or _counterparty_matches(inv, counterparty_rfc, role))
    ]
    return sorted(matches, key=lambda inv: (inv.date, inv.uuid))


@dataclass(frozen=True)
class TotalsRow:
    cfdi_type: str
    currency: str
    count: int
    subtotal: Decimal
    total: Decimal


def totals_by_type_and_currency(invoices: Iterable[Invoice]) -> list[TotalsRow]:
    """Sum subtotal and total per (cfdi_type, currency). Never nets types or mixes currencies."""
    groups: dict[tuple[str, str], list[Invoice]] = {}
    for inv in invoices:
        groups.setdefault((inv.cfdi_type, inv.currency), []).append(inv)
    return [
        TotalsRow(
            cfdi_type=cfdi_type,
            currency=currency,
            count=len(group),
            subtotal=sum((inv.subtotal for inv in group), Decimal(0)),
            total=sum((inv.total for inv in group), Decimal(0)),
        )
        for (cfdi_type, currency), group in sorted(groups.items())
    ]


@dataclass(frozen=True)
class PeriodRow:
    """Count and sums of one (group, cfdi_type, currency) cell of a period summary."""

    group: str  # "YYYY-MM" (by month), counterparty RFC (by counterparty) or "" (totals)
    cfdi_type: str
    currency: str
    count: int
    subtotal: Decimal | None  # None for type P: Moneda XXX and Total 0 are not money
    total: Decimal | None


@dataclass(frozen=True)
class PeriodSummary:
    invoice_count: int
    by_month: tuple[PeriodRow, ...]  # sorted by month, cfdi_type, currency
    by_counterparty: tuple[PeriodRow, ...]  # sorted by RFC, cfdi_type, currency
    totals: tuple[PeriodRow, ...]  # sorted by cfdi_type, currency
    counterparty_names: Mapping[str, str | None]  # RFC -> name on its first CFDI in the period


def _period_rows(invoices: list[Invoice], group_of: Callable[[Invoice], str]):
    groups: dict[tuple[str, str, str], list[Invoice]] = {}
    for inv in invoices:
        groups.setdefault((group_of(inv), inv.cfdi_type, inv.currency), []).append(inv)
    return tuple(
        PeriodRow(
            group=group,
            cfdi_type=cfdi_type,
            currency=currency,
            count=len(members),
            subtotal=None if cfdi_type == "P" else sum((i.subtotal for i in members), Decimal(0)),
            total=None if cfdi_type == "P" else sum((i.total for i in members), Decimal(0)),
        )
        for (group, cfdi_type, currency), members in sorted(groups.items())
    )


def summarize_period(
    invoices: Iterable[Invoice], *, date_from: date, date_to: date, role: Role, own_rfc: str
) -> PeriodSummary:
    """Counts and sums by month and by counterparty, per cfdi_type and currency.

    Never nets credit notes against income and never mixes currencies. Type P vouchers are
    counted with no amounts. The counterparty is the receptor for issued CFDI and the emisor
    for received ones.
    """
    matches = filter_invoices(
        invoices, date_from=date_from, date_to=date_to, role=role, own_rfc=own_rfc
    )

    def counterparty(inv: Invoice):
        return inv.receiver if role == "issued" else inv.issuer

    names: dict[str, str | None] = {}
    for inv in matches:  # by date, then UUID: the first name seen wins
        names.setdefault(counterparty(inv).rfc, counterparty(inv).name)
    return PeriodSummary(
        invoice_count=len(matches),
        by_month=_period_rows(matches, lambda inv: inv.date.strftime("%Y-%m")),
        by_counterparty=_period_rows(matches, lambda inv: counterparty(inv).rfc),
        totals=_period_rows(matches, lambda inv: ""),
        counterparty_names=MappingProxyType(names),
    )
