"""Immutable internal models. All money is Decimal."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal


@dataclass(frozen=True)
class Party:
    rfc: str
    name: str | None


@dataclass(frozen=True)
class Invoice:
    """Minimal view of one CFDI. Text fields are untrusted data from the XML."""

    uuid: str  # uppercase, from TimbreFiscalDigital
    version: str
    cfdi_type: str  # TipoDeComprobante code: I, E, P, ...
    date: datetime  # Fecha, local time as written in the CFDI (no timezone)
    serie: str | None
    folio: str | None
    issuer: Party
    receiver: Party
    subtotal: Decimal
    total: Decimal
    currency: str
    payment_method: str | None  # PUE, PPD, or None (for example in type P)
    concept_descriptions: tuple[str, ...]
    source_file: str  # path relative to the data folder


@dataclass(frozen=True)
class LoadIssue:
    """A file that was skipped or needs attention.

    message is fixed Spanish text for the code; it never contains the path or XML text.
    """

    path: str | None  # relative to the data folder; untrusted text; None if not about a file
    code: str  # stable English identifier, for code and tests
    message: str
    uuid: str | None = None  # set when the issue concerns one invoice (duplicate_uuid)


@dataclass(frozen=True)
class LoadResult:
    invoices: tuple[Invoice, ...]
    skipped: tuple[LoadIssue, ...]  # files not loaded (unsafe, too large, invalid, ...)
    warnings: tuple[LoadIssue, ...]  # loaded with a caveat, or limits reached
