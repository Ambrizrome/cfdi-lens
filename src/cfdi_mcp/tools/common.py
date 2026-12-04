"""Output models and helpers shared by the tool wrappers.

Free text copied from the XML (names, serie, folio, descriptions) and file names go only in
fields prefixed untrusted_, cut to MAX_UNTRUSTED_TEXT_CHARS with an <field>_truncated flag.
Warnings are capped per response. Amounts are exact decimal strings, never floats.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import TypeVar

from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel

from cfdi_mcp.limits import MAX_UNTRUSTED_TEXT_CHARS, MAX_WARNINGS_PER_RESPONSE
from cfdi_mcp.messages import tool_message
from cfdi_mcp.models import Invoice, LoadIssue, LoadResult, Party
from cfdi_mcp.queries import invoice_role
from cfdi_mcp.store import InvoiceStore, StoreUnavailable, get_store

T = TypeVar("T")

DATE_PATTERN = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


class PartyOut(BaseModel):
    rfc: str
    untrusted_name: str | None
    untrusted_name_truncated: bool


class WarningOut(BaseModel):
    """A warning: fixed code, fixed Spanish message, and the file (untrusted) it concerns."""

    code: str
    message: str
    untrusted_path: str | None = None
    untrusted_path_truncated: bool = False
    uuid: str | None = None


class InvoiceSummaryOut(BaseModel):
    uuid: str
    date: str
    cfdi_type: str
    untrusted_serie: str | None
    untrusted_serie_truncated: bool
    untrusted_folio: str | None
    untrusted_folio_truncated: bool
    issuer: PartyOut
    receiver: PartyOut
    subtotal: str
    total: str
    currency: str
    payment_method: str | None
    role: str | None


def tool_error(code: str, **values: object) -> ToolError:
    return ToolError(tool_message(code, **values))


def parse_date(name: str, value: str) -> date:
    """A YYYY-MM-DD date; any other text is an error that never echoes the value."""
    if not DATE_PATTERN.fullmatch(value):
        raise tool_error("invalid_date", name=name)
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise tool_error("invalid_date", name=name) from None


def open_store() -> InvoiceStore:
    try:
        return get_store()
    except StoreUnavailable as error:
        raise tool_error(error.code) from None


def money(value: Decimal) -> str:
    return str(value)


def clip(text: str | None) -> tuple[str | None, bool]:
    """Cut untrusted text to MAX_UNTRUSTED_TEXT_CHARS; return (text, was_cut)."""
    if text is None or len(text) <= MAX_UNTRUSTED_TEXT_CHARS:
        return text, False
    return text[:MAX_UNTRUSTED_TEXT_CHARS], True


def untrusted_text_note() -> str:
    return tool_message("untrusted_text_note", max_chars=MAX_UNTRUSTED_TEXT_CHARS)


def party_out(party: Party) -> PartyOut:
    name, cut = clip(party.name)
    return PartyOut(rfc=party.rfc, untrusted_name=name, untrusted_name_truncated=cut)


def summary_out(invoice: Invoice, own_rfc: str | None) -> InvoiceSummaryOut:
    serie, serie_cut = clip(invoice.serie)
    folio, folio_cut = clip(invoice.folio)
    return InvoiceSummaryOut(
        uuid=invoice.uuid,
        date=invoice.date.isoformat(),
        cfdi_type=invoice.cfdi_type,
        untrusted_serie=serie,
        untrusted_serie_truncated=serie_cut,
        untrusted_folio=folio,
        untrusted_folio_truncated=folio_cut,
        issuer=party_out(invoice.issuer),
        receiver=party_out(invoice.receiver),
        subtotal=money(invoice.subtotal),
        total=money(invoice.total),
        currency=invoice.currency,
        payment_method=invoice.payment_method,
        role=invoice_role(invoice, own_rfc),
    )


def warning_out(issue: LoadIssue) -> WarningOut:
    path, cut = clip(issue.path)
    return WarningOut(
        code=issue.code,
        message=issue.message,
        untrusted_path=path,
        untrusted_path_truncated=cut,
        uuid=issue.uuid,
    )


def load_warnings(result: LoadResult) -> list[WarningOut]:
    """Every file the loader skipped or flagged, for the tool result (cap with cap_warnings)."""
    return [warning_out(issue) for issue in (*result.skipped, *result.warnings)]


def files_not_loaded(result: LoadResult) -> list[LoadIssue]:
    """Loader issues for files whose content is missing from the loaded invoices.

    A duplicate UUID is left out: the first copy was loaded, so its content is counted.
    """
    return [i for i in (*result.skipped, *result.warnings) if i.code != "duplicate_uuid"]


def cap_list(items: Sequence[T], cap: int, note_code: str) -> tuple[list[T], int, str | None]:
    """Keep the first cap items; return (shown, total, Spanish "Y N ... más" note or None)."""
    total = len(items)
    omitted = total - cap
    if omitted <= 0:
        return list(items), total, None
    return list(items[:cap]), total, tool_message(note_code, omitted=omitted)


def cap_warnings(warnings: list[WarningOut]) -> tuple[list[WarningOut], int, str | None]:
    """Keep the first MAX_WARNINGS_PER_RESPONSE; return (shown, total, Spanish note or None)."""
    return cap_list(warnings, MAX_WARNINGS_PER_RESPONSE, "warnings_omitted")
