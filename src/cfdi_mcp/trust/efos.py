"""The 69-B list (artículo 69-B del CFF): parse, index and read the local copy (PLAN.md section 7).

Input is the SAT open-data file Listado_completo_69-B.csv. Format facts [verified 2026-12-09,
live probe], recorded in PLAN.md section 7: Windows-1252 (cp1252); record 1 is a notice with
the list cut-off date, record 2 a title, record 3 the header and data from record 4; 20 fields
per record; some quoted fields contain line breaks, so the text is read as CSV records, never
line by line; column 3 has the four statuses Presunto, Desvirtuado, Definitivo and Sentencia
Favorable.

Every field keeps its original text. Only two things are parsed: the cut-off date, when the
notice is exactly "Información actualizada al <d> de <mes> de <aaaa>", and a publication date,
when it is a single dd/mm/yyyy. Anything else leaves the parsed date empty and never rejects
the row or the file. Oficios are never parsed. A header that is not exactly the 20 columns
rejects the whole file: without it the columns cannot be aligned.

The local copy lives in <CFDI_CACHE_DIR>/69b/ (listado_completo.csv and meta.json), outside
the repository, because it holds real taxpayer data. Reading it never downloads anything. The
parsed list is kept in memory and parsed again only when the file's mtime or size changes.
"""

from __future__ import annotations

import csv
import io
import json
import re
import threading
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Literal

from cfdi_mcp.limits import EFOS_CSV_MAX_DECODED_BYTES

ENCODING = "cp1252"
SOURCE_FILE = "Listado_completo_69-B.csv"  # the only 69-B file this server uses
COPY_DIR = "69b"  # under CFDI_CACHE_DIR
COPY_FILE = "listado_completo.csv"
META_FILE = "meta.json"
_META_MAX_BYTES = 64 * 1024
HEADER_RECORD = 3  # 1-based: record 1 notice, record 2 title, record 3 header

# Column index -> (exact header name, key): the only column map of this module. Columns 4 to
# 19 hold, per stage of the procedure, the oficio and its publication date on the SAT page,
# then the oficio and its publication date in the DOF (Diario Oficial de la Federación).
COLUMNS: tuple[tuple[str, str], ...] = (
    ("No", "number"),
    ("RFC", "rfc"),
    ("Nombre del Contribuyente", "name"),
    ("Situación del contribuyente", "status"),
    ("Número y fecha de oficio global de presunción SAT", "presunto_sat_oficio"),
    ("Publicación página SAT presuntos", "presunto_sat_published"),
    ("Número y fecha de oficio global de presunción DOF", "presunto_dof_oficio"),
    ("Publicación DOF presuntos", "presunto_dof_published"),
    (
        "Número y fecha de oficio global de contribuyentes que desvirtuaron SAT",
        "desvirtuado_sat_oficio",
    ),
    ("Publicación página SAT desvirtuados", "desvirtuado_sat_published"),
    (
        "Número y fecha de oficio global de contribuyentes que desvirtuaron DOF",
        "desvirtuado_dof_oficio",
    ),
    ("Publicación DOF desvirtuados", "desvirtuado_dof_published"),
    ("Número y fecha de oficio global de definitivos SAT", "definitivo_sat_oficio"),
    ("Publicación página SAT definitivos", "definitivo_sat_published"),
    ("Número y fecha de oficio global de definitivos DOF", "definitivo_dof_oficio"),
    ("Publicación DOF definitivos", "definitivo_dof_published"),
    (
        "Número y fecha de oficio global de sentencia favorable SAT",
        "sentencia_favorable_sat_oficio",
    ),
    ("Publicación página SAT sentencia favorable", "sentencia_favorable_sat_published"),
    (
        "Número y fecha de oficio global de sentencia favorable DOF",
        "sentencia_favorable_dof_oficio",
    ),
    ("Publicación DOF sentencia favorable", "sentencia_favorable_dof_published"),
)
HEADER = tuple(name for name, _ in COLUMNS)
KEYS = tuple(key for _, key in COLUMNS)
_RFC, _NUMBER, _NAME, _STATUS = (KEYS.index(key) for key in ("rfc", "number", "name", "status"))
# (stage, medium, oficio column, publication column), derived from the keys of COLUMNS.
PUBLICATION_COLUMNS: tuple[tuple[str, str, int, int], ...] = tuple(
    (*KEYS[index].rsplit("_", 2)[:2], index, index + 1) for index in range(4, len(KEYS), 2)
)

StatusKey = Literal["presunto", "desvirtuado", "definitivo", "sentencia_favorable"]
# Status text (after trimming spaces) -> key. Any other value keeps status_key None.
STATUS_KEYS: dict[str, StatusKey] = {
    "Presunto": "presunto",
    "Desvirtuado": "desvirtuado",
    "Definitivo": "definitivo",
    "Sentencia Favorable": "sentencia_favorable",
}

_MONTHS = {
    name: number
    for number, name in enumerate(
        (
            "enero",
            "febrero",
            "marzo",
            "abril",
            "mayo",
            "junio",
            "julio",
            "agosto",
            "septiembre",
            "octubre",
            "noviembre",
            "diciembre",
        ),
        start=1,
    )
}
_CUTOFF = re.compile(r"Información actualizada al ([0-9]{1,2}) de ([A-Za-z]+) de ([0-9]{4})")
_PUBLICATION_DATE = re.compile(r"([0-9]{2})/([0-9]{2})/([0-9]{4})")
_MAX_NAMES_IN_ERROR = 20
_MAX_NAME_CHARS_IN_ERROR = 80


class EfosListInvalid(ValueError):
    """The bytes cannot be read as a 69-B list. Messages name columns, never row data."""


@dataclass(frozen=True)
class Publication:
    stage: StatusKey
    medium: Literal["sat", "dof"]
    oficio: str | None  # original text, never parsed
    published: str | None  # original text of the publication date
    published_date: date | None  # only when published is a single dd/mm/yyyy


@dataclass(frozen=True)
class EfosRow:
    record_number: int  # CSV record in the file, counted from 1 (the header is record 3)
    number: str | None  # column "No", original text
    rfc: str  # trimmed and in upper case, for the index
    name: str | None
    status: str | None  # original text
    status_key: StatusKey | None
    publications: tuple[Publication, ...]  # only stages with an oficio or a publication text


@dataclass(frozen=True)
class EfosList:
    cutoff_text: str | None  # record 1, original text
    cutoff_date: date | None
    loaded_rows: int
    discarded_rows: int  # RFC made only of the letter X
    skipped_records: int  # data records without exactly 20 fields
    rows_by_rfc: Mapping[str, tuple[EfosRow, ...]] = field(repr=False)

    def lookup(self, rfc: str) -> tuple[EfosRow, ...]:
        """Every row of the RFC, in file order."""
        return self.rows_by_rfc.get(normalize_rfc(rfc), ())


def normalize_rfc(value: str) -> str:
    return value.strip().upper()


def parse_cutoff(text: str | None) -> date | None:
    """The date of "Información actualizada al <d> de <mes> de <aaaa>"; None for anything else.

    Only the month ignores case. Surrounding spaces are ignored.
    """
    match = _CUTOFF.fullmatch((text or "").strip())
    if match is None:
        return None
    day, month_name, year = match.groups()
    month = _MONTHS.get(month_name.lower())
    if month is None:
        return None
    try:
        return date(int(year), month, int(day))
    except ValueError:
        return None


def parse_publication_date(text: str | None) -> date | None:
    """The date of a single dd/mm/yyyy (surrounding spaces ignored); None for anything else."""
    match = _PUBLICATION_DATE.fullmatch((text or "").strip())
    if match is None:
        return None
    day, month, year = (int(part) for part in match.groups())
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _text(value: str) -> str | None:
    return value if value.strip() else None


def _clipped_names(names: list[str]) -> str:
    shown = [repr(name[:_MAX_NAME_CHARS_IN_ERROR]) for name in names[:_MAX_NAMES_IN_ERROR]]
    omitted = len(names) - len(shown)
    return "[" + ", ".join(shown) + (f", and {omitted} more" if omitted > 0 else "") + "]"


def check_header(fields: list[str]) -> None:
    """Raise EfosListInvalid unless the cells are the 20 columns, in order (spaces trimmed)."""
    names = [cell.strip() for cell in fields]
    if tuple(names) == HEADER:
        return
    missing = [name for name in HEADER if name not in names]
    unexpected = [name for name in names if name not in HEADER]
    if not missing and not unexpected:
        raise EfosListInvalid(
            "the header has the 69-B columns in another order or repeated (PLAN.md section 7)"
        )
    raise EfosListInvalid(
        "the header does not match the 69-B columns (PLAN.md section 7): "
        f"missing {_clipped_names(missing)}; unexpected {_clipped_names(unexpected)}"
    )


def _row(record_number: int, fields: list[str]) -> EfosRow:
    status = _text(fields[_STATUS])
    publications = []
    for stage, medium, oficio_column, published_column in PUBLICATION_COLUMNS:
        oficio = _text(fields[oficio_column])
        published = _text(fields[published_column])
        if oficio is None and published is None:
            continue
        publications.append(
            Publication(stage, medium, oficio, published, parse_publication_date(published))
        )
    return EfosRow(
        record_number=record_number,
        number=_text(fields[_NUMBER]),
        rfc=normalize_rfc(fields[_RFC]),
        name=_text(fields[_NAME]),
        status=status,
        status_key=STATUS_KEYS.get(status.strip()) if status else None,
        publications=tuple(publications),
    )


def parse_list(raw: bytes) -> EfosList:
    """Parse the bytes of a 69-B list file. Raises EfosListInvalid if it is not one."""
    try:
        text = raw.decode(ENCODING)
    except UnicodeDecodeError:
        raise EfosListInvalid("the file is not Windows-1252 (cp1252) text") from None
    try:
        records = list(csv.reader(io.StringIO(text, newline="")))
    except csv.Error:
        raise EfosListInvalid("the file is not valid CSV") from None
    if len(records) < HEADER_RECORD:
        raise EfosListInvalid("the file has no header record (record 3)")
    check_header(records[HEADER_RECORD - 1])

    by_rfc: dict[str, list[EfosRow]] = {}
    loaded = discarded = skipped = 0
    for record_number, fields in enumerate(records[HEADER_RECORD:], start=HEADER_RECORD + 1):
        if not any(cell.strip() for cell in fields):
            continue  # blank record
        if len(fields) != len(COLUMNS):
            skipped += 1
            continue
        rfc = normalize_rfc(fields[_RFC])
        if rfc and set(rfc) == {"X"}:
            discarded += 1
            continue
        by_rfc.setdefault(rfc, []).append(_row(record_number, fields))
        loaded += 1

    notice = " ".join(cell.strip() for cell in records[0] if cell.strip()) or None
    return EfosList(
        cutoff_text=notice,
        cutoff_date=parse_cutoff(notice),
        loaded_rows=loaded,
        discarded_rows=discarded,
        skipped_records=skipped,
        rows_by_rfc={rfc: tuple(rows) for rfc, rows in by_rfc.items()},
    )


# --- Local copy -----------------------------------------------------------------------------


class EfosCopyMissing(Exception):
    """There is no local copy of the list yet."""


class EfosCopyInvalid(Exception):
    """The local copy cannot be read, is over the size cap or is not a 69-B list."""


@dataclass(frozen=True)
class LocalCopy:
    efos_list: EfosList
    downloaded_at: datetime | None  # UTC, from meta.json; None if missing or unreadable


_lock = threading.Lock()
_loaded: tuple[Path, tuple[int, int], EfosList] | None = None  # path, (mtime_ns, size), list


def reset_local_copy() -> None:
    """Forget the parsed list (tests)."""
    global _loaded
    with _lock:
        _loaded = None


def _read_capped(path: Path, max_bytes: int) -> bytes:
    with path.open("rb") as handle:
        raw = handle.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise EfosCopyInvalid("the local copy is over the size cap")
    return raw


def _parsed_copy(path: Path, key: tuple[int, int]) -> EfosList:
    global _loaded
    with _lock:
        if _loaded is not None and _loaded[0] == path and _loaded[1] == key:
            return _loaded[2]
        try:
            efos_list = parse_list(_read_capped(path, EFOS_CSV_MAX_DECODED_BYTES))
        except OSError:
            raise EfosCopyInvalid("the local copy cannot be read") from None
        except EfosListInvalid:
            raise EfosCopyInvalid("the local copy is not a 69-B list") from None
        _loaded = (path, key, efos_list)
        return efos_list


def read_downloaded_at(path: Path) -> datetime | None:
    """downloaded_at from meta.json as a UTC datetime; None if missing, invalid or naive."""
    try:
        raw = _read_meta(path)
        moment = datetime.fromisoformat(json.loads(raw)["downloaded_at"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if moment.tzinfo is None:
        return None
    return moment.astimezone(timezone.utc)


def _read_meta(path: Path) -> bytes:
    with path.open("rb") as handle:
        raw = handle.read(_META_MAX_BYTES + 1)
    if len(raw) > _META_MAX_BYTES:
        raise ValueError("meta.json is over the size cap")
    return raw


def load_local_copy(cache_dir: Path) -> LocalCopy:
    """The parsed local copy. Raises EfosCopyMissing or EfosCopyInvalid; never downloads."""
    directory = cache_dir / COPY_DIR
    path = directory / COPY_FILE
    try:
        stat = path.stat()
    except FileNotFoundError:
        raise EfosCopyMissing("there is no local copy of the 69-B list") from None
    except OSError:
        raise EfosCopyInvalid("the local copy cannot be read") from None
    efos_list = _parsed_copy(path, (stat.st_mtime_ns, stat.st_size))
    return LocalCopy(efos_list, read_downloaded_at(directory / META_FILE))
