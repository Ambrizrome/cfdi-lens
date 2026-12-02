"""Output models and helpers shared by the tool wrappers.

Free text copied from the XML (names, serie, folio, descriptions) and file names go in
fields prefixed untrusted_. Amounts are exact decimal strings, never floats.
"""

from __future__ import annotations

from decimal import Decimal

from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel

from cfdi_mcp.messages import tool_message
from cfdi_mcp.models import Invoice, LoadIssue, LoadResult, Party
from cfdi_mcp.queries import invoice_role
from cfdi_mcp.store import InvoiceStore, StoreUnavailable, get_store


class PartyOut(BaseModel):
    rfc: str
    untrusted_name: str | None


class IssueOut(BaseModel):
    code: str
    message: str


class InvoiceSummaryOut(BaseModel):
    uuid: str
    date: str
    cfdi_type: str
    untrusted_serie: str | None
    untrusted_folio: str | None
    issuer: PartyOut
    receiver: PartyOut
    subtotal: str
    total: str
    currency: str
    payment_method: str | None
    role: str | None


def tool_error(code: str, **values: object) -> ToolError:
    return ToolError(tool_message(code, **values))


def open_store() -> InvoiceStore:
    try:
        return get_store()
    except StoreUnavailable as error:
        raise tool_error(error.code) from None


def money(value: Decimal) -> str:
    return str(value)


def party_out(party: Party) -> PartyOut:
    return PartyOut(rfc=party.rfc, untrusted_name=party.name)


def summary_out(invoice: Invoice, own_rfc: str | None) -> InvoiceSummaryOut:
    return InvoiceSummaryOut(
        uuid=invoice.uuid,
        date=invoice.date.isoformat(),
        cfdi_type=invoice.cfdi_type,
        untrusted_serie=invoice.serie,
        untrusted_folio=invoice.folio,
        issuer=party_out(invoice.issuer),
        receiver=party_out(invoice.receiver),
        subtotal=money(invoice.subtotal),
        total=money(invoice.total),
        currency=invoice.currency,
        payment_method=invoice.payment_method,
        role=invoice_role(invoice, own_rfc),
    )


def issue_out(issue: LoadIssue) -> IssueOut:
    return IssueOut(code=issue.code, message=issue.message)


def load_warnings(result: LoadResult) -> list[IssueOut]:
    """Every file the loader skipped or flagged, in Spanish, for the tool result."""
    return [issue_out(issue) for issue in (*result.skipped, *result.warnings)]
