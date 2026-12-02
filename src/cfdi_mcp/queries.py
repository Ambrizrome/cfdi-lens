"""Pure query functions over loaded invoices. Money stays Decimal."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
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
