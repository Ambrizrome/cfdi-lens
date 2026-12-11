"""Duplicate and possible-duplicate CFDI. Pure functions: no I/O.

Rule 1: the same UUID in more than one file. The loader keeps the first file and records the
others as duplicate_uuid issues, so the groups come from the load result.
Rule 2: different UUIDs with the same issuer, receiver, issue day, TipoDeComprobante, currency
and total. Type P vouchers are left out: their Total is always 0, so it tells nothing. This is
a coincidence of data, not proof of a duplicate (interpretation recorded in PLAN.md section 5).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from cfdi_lens.models import Invoice, LoadResult


@dataclass(frozen=True)
class SameUuidGroup:
    uuid: str
    loaded_file: str  # the file whose content the server uses
    other_files: tuple[str, ...]  # files with the same UUID that were not loaded


@dataclass(frozen=True)
class SameDataGroup:
    issue_date: date
    issuer_rfc: str
    receiver_rfc: str
    cfdi_type: str
    currency: str
    total: Decimal
    uuids: tuple[str, ...]  # sorted, at least two


def same_uuid_groups(result: LoadResult) -> tuple[SameUuidGroup, ...]:
    """Rule 1, sorted by UUID."""
    loaded = {inv.uuid: inv.source_file for inv in result.invoices}
    others: dict[str, list[str]] = {}
    for issue in result.warnings:
        if issue.code == "duplicate_uuid" and issue.uuid in loaded and issue.path is not None:
            others.setdefault(issue.uuid, []).append(issue.path)
    return tuple(
        SameUuidGroup(uuid, loaded[uuid], tuple(paths)) for uuid, paths in sorted(others.items())
    )


def same_data_groups(invoices: Iterable[Invoice]) -> tuple[SameDataGroup, ...]:
    """Rule 2, sorted by issue day, issuer, receiver, type, currency and total."""
    groups: dict[tuple, list[str]] = {}
    for inv in invoices:
        if inv.cfdi_type == "P":
            continue
        key = (
            inv.date.date(),
            inv.issuer.rfc,
            inv.receiver.rfc,
            inv.cfdi_type,
            inv.currency,
            inv.total,
        )
        groups.setdefault(key, []).append(inv.uuid)
    return tuple(
        SameDataGroup(*key, uuids=tuple(sorted(uuids)))
        for key, uuids in sorted(groups.items())
        if len(uuids) > 1
    )
