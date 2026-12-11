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
from typing import Any, TypeVar

from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel, TypeAdapter, ValidationError, WithJsonSchema

from cfdi_lens.limits import MAX_UNTRUSTED_TEXT_CHARS, MAX_WARNINGS_PER_RESPONSE
from cfdi_lens.loader import RFC_PATTERN
from cfdi_lens.messages import tool_message
from cfdi_lens.models import Invoice, LoadIssue, LoadResult, Party
from cfdi_lens.queries import invoice_role
from cfdi_lens.store import InvoiceStore, StoreUnavailable, get_store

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


# Invalid tool arguments (PLAN.md section 5). The SDK validates arguments against the tool
# signature before the tool runs and answers a mismatch with pydantic's English text, which
# repeats the value received. A parameter typed Any with advertised(<declared type>) keeps the
# input schema the model sees, lets any JSON value through, and the tool checks it with the
# helpers below, which raise a fixed Spanish message and never echo the value.


def advertised(declared: Any) -> WithJsonSchema:
    """The JSON schema of declared, for a parameter typed Any that the tool checks itself."""
    return WithJsonSchema(TypeAdapter(declared).json_schema())


def string_argument(value: object, code: str, **values: object) -> str:
    """value if it is a string; otherwise the fixed error code."""
    if not isinstance(value, str):
        raise tool_error(code, **values)
    return value


def choice_argument(value: object, choices: Sequence[str], code: str) -> str:
    """value if it is exactly one of choices (never corrected); otherwise the fixed error."""
    if not isinstance(value, str) or value not in choices:
        raise tool_error(code)
    return value


_INTEGER = TypeAdapter(int)


def integer_argument(value: object, code: str, **values: object) -> int:
    """value as an integer, accepting what the SDK accepted before ("5", 5.0); else the error.

    A boolean is an error: pydantic would read true as 1, a filter corrected without saying so.
    """
    if isinstance(value, bool):
        raise tool_error(code, **values)
    try:
        return _INTEGER.validate_python(value)
    except ValidationError:
        raise tool_error(code, **values) from None


def rfc_argument(value: object) -> str:
    """An RFC trimmed and upper-cased that matches the loader's RFC pattern; else invalid_rfc."""
    normalized = string_argument(value, "invalid_rfc").strip().upper()
    if not RFC_PATTERN.fullmatch(normalized):
        raise tool_error("invalid_rfc")
    return normalized


def parse_date(name: str, value: object) -> date:
    """A YYYY-MM-DD date; any other text or type is an error that never echoes the value."""
    if not isinstance(value, str) or not DATE_PATTERN.fullmatch(value):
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
