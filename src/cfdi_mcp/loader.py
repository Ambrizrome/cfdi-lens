"""Load CFDI 4.0 XML files from a local folder into immutable models.

Defenses (PLAN.md section 8), applied to every file in this order:
1. Only files that resolve inside the data folder are read (no traversal, no escaping
   symlinks). Directory symlinks are not followed.
2. A per-file size cap and a cap on the number of XML files.
3. defusedxml with forbid_dtd=True rejects any DTD or entity declaration, because
   satcfdi's own lxml parser expands internal entities (verified, PLAN.md section 8).
4. Only then is the file handed to satcfdi.

One bad file never stops the load: it is skipped and recorded with a reason.
"""

from __future__ import annotations

import json
import logging
import os
import re
from collections.abc import Callable, Iterator
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from defusedxml import DefusedXmlException
from defusedxml.ElementTree import ParseError
from defusedxml.ElementTree import fromstring as defused_fromstring
from satcfdi.cfdi import CFDI

from cfdi_mcp.config import DEFAULT_MAX_FILE_BYTES, DEFAULT_MAX_FILES
from cfdi_mcp.messages import load_message
from cfdi_mcp.models import Invoice, LoadIssue, LoadResult, Party

logger = logging.getLogger(__name__)

CFDI40_TAG = "{http://www.sat.gob.mx/cfd/4}Comprobante"
# The UUID ends up in user-facing messages, so it must be a plain UUID and nothing else.
UUID_PATTERN = re.compile(r"[0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{12}")
# Fields with a fixed format are validated here, so that only free text (names, serie,
# folio, descriptions) has to be presented as untrusted data by the tools.
RFC_PATTERN = re.compile(r"[A-ZÑ&]{3,4}[0-9]{6}[A-Z0-9]{3}")
CURRENCY_PATTERN = re.compile(r"[A-Z]{3}")
CFDI_TYPES = frozenset({"I", "E", "P", "N", "T"})
PAYMENT_METHODS = frozenset({"PUE", "PPD"})


class SkipFile(Exception):
    """Raised inside the loader to skip one file with a reason code."""

    def __init__(self, code: str, **values: object) -> None:
        super().__init__(code)
        self.code = code
        self.values = values


def load_invoices(
    data_dir: Path | str,
    *,
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
    max_files: int = DEFAULT_MAX_FILES,
) -> LoadResult:
    """Read every *.xml file under data_dir. Raises only if data_dir itself is unusable."""
    root = Path(data_dir).resolve(strict=True)
    if not root.is_dir():
        raise NotADirectoryError(f"CFDI data folder is not a directory: {root}")

    invoices: list[Invoice] = []
    skipped: list[LoadIssue] = []
    warnings: list[LoadIssue] = []
    kept_file_by_uuid: dict[str, str] = {}

    def skip_dir(error: OSError) -> None:
        rel = Path(error.filename).relative_to(root).as_posix()
        skipped.append(
            LoadIssue(rel, "unreadable_dir", load_message("unreadable_dir", path=_quote(rel)))
        )
        logger.warning("Skipped folder %s: unreadable_dir", rel)

    for count, path in enumerate(_xml_candidates(root, skip_dir), start=1):
        if count > max_files:
            warnings.append(
                LoadIssue("", "too_many_files", load_message("too_many_files", max_files=max_files))
            )
            logger.warning("File limit of %d reached; remaining files not read", max_files)
            break

        rel = path.relative_to(root).as_posix()
        try:
            data = _read_inside(root, path, max_file_bytes)
            invoice = _parse(data, rel)
        except SkipFile as skip:
            skipped.append(
                LoadIssue(rel, skip.code, load_message(skip.code, path=_quote(rel), **skip.values))
            )
            logger.warning("Skipped %s: %s", rel, skip.code)
            continue

        kept = kept_file_by_uuid.get(invoice.uuid)
        if kept is not None:
            message = load_message(
                "duplicate_uuid", uuid=invoice.uuid, kept=_quote(kept), path=_quote(rel)
            )
            warnings.append(LoadIssue(rel, "duplicate_uuid", message, uuid=invoice.uuid))
            logger.warning("Duplicate UUID %s in %s (kept %s)", invoice.uuid, rel, kept)
            continue
        kept_file_by_uuid[invoice.uuid] = rel
        invoices.append(invoice)

    return LoadResult(tuple(invoices), tuple(skipped), tuple(warnings))


def _quote(rel: str) -> str:
    """Quote a file name for a user-facing message: it is untrusted text, not prose."""
    return json.dumps(rel, ensure_ascii=False)


def _xml_candidates(root: Path, onerror: Callable[[OSError], None]) -> Iterator[Path]:
    """Yield *.xml paths under root in a stable order, without following directory links.

    Folders that cannot be listed are reported through onerror and skipped.
    """
    for dirpath, dirnames, filenames in os.walk(root, onerror=onerror, followlinks=False):
        dirnames.sort()
        for name in sorted(filenames):
            if name.lower().endswith(".xml"):
                yield Path(dirpath) / name


def _read_inside(root: Path, path: Path, max_file_bytes: int) -> bytes:
    """Read a file only if its real path is a regular file inside root and within the cap."""
    try:
        real = path.resolve(strict=True)
    except (OSError, RuntimeError):  # broken link or link loop
        raise SkipFile("unreadable") from None
    if not real.is_relative_to(root):
        raise SkipFile("outside_data_dir")
    if not real.is_file():  # FIFOs, devices, sockets
        raise SkipFile("unreadable")
    try:
        if real.stat().st_size > max_file_bytes:
            raise SkipFile("too_large", max_bytes=max_file_bytes)
        with real.open("rb") as handle:
            data = handle.read(max_file_bytes + 1)  # the file may grow after stat()
    except OSError:
        raise SkipFile("unreadable") from None
    if len(data) > max_file_bytes:
        raise SkipFile("too_large", max_bytes=max_file_bytes)
    return data


def _parse(data: bytes, rel: str) -> Invoice:
    """Pre-check with defusedxml, then parse with satcfdi and map to the model."""
    try:
        root_element = defused_fromstring(data, forbid_dtd=True)
    except DefusedXmlException:
        raise SkipFile("dtd_forbidden") from None
    except ParseError:
        raise SkipFile("invalid_xml") from None
    if root_element.tag != CFDI40_TAG:
        raise SkipFile("not_cfdi_40")

    try:
        cfdi = CFDI.from_string(data)
        return _to_invoice(cfdi, rel)
    # Untrusted input: whatever satcfdi or the mapping raises, skip this file, keep loading.
    except Exception as exc:  # noqa: BLE001
        logger.debug("satcfdi could not map %s: %s", rel, type(exc).__name__)
        raise SkipFile("invalid_cfdi") from None


def _code(value: object) -> str:
    """satcfdi returns catalog values as Code objects; keep only the code."""
    return str(getattr(value, "code", value))


def _optional_str(value: object) -> str | None:
    return None if value is None else str(value)


def _decimal(value: object) -> Decimal:
    if not isinstance(value, Decimal):
        raise TypeError("expected Decimal")
    return value


def _party(node: dict) -> Party:
    rfc = str(node["Rfc"])
    if not RFC_PATTERN.fullmatch(rfc):
        raise ValueError("malformed RFC")
    return Party(rfc, _optional_str(node.get("Nombre")))


def _to_invoice(cfdi: CFDI, rel: str) -> Invoice:
    if str(cfdi["Version"]) != "4.0":
        raise ValueError("not version 4.0")
    uuid = str(cfdi["Complemento"]["TimbreFiscalDigital"]["UUID"]).upper()
    if not UUID_PATTERN.fullmatch(uuid):
        raise ValueError("malformed UUID")
    date = cfdi["Fecha"]
    if not isinstance(date, datetime):
        raise TypeError("expected datetime")
    cfdi_type = _code(cfdi["TipoDeComprobante"])
    if cfdi_type not in CFDI_TYPES:
        raise ValueError("unknown TipoDeComprobante")
    currency = _code(cfdi["Moneda"])
    if not CURRENCY_PATTERN.fullmatch(currency):
        raise ValueError("malformed Moneda")
    payment_method = cfdi.get("MetodoPago")
    payment_method = None if payment_method is None else _code(payment_method)
    if payment_method is not None and payment_method not in PAYMENT_METHODS:
        raise ValueError("unknown MetodoPago")
    return Invoice(
        uuid=uuid,
        version="4.0",
        cfdi_type=cfdi_type,
        date=date,
        serie=_optional_str(cfdi.get("Serie")),
        folio=_optional_str(cfdi.get("Folio")),
        issuer=_party(cfdi["Emisor"]),
        receiver=_party(cfdi["Receptor"]),
        subtotal=_decimal(cfdi["SubTotal"]),
        total=_decimal(cfdi["Total"]),
        currency=currency,
        payment_method=payment_method,
        concept_descriptions=tuple(str(c["Descripcion"]) for c in cfdi.get("Conceptos") or ()),
        source_file=rel,
    )
