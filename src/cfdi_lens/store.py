"""In-memory index of the loaded invoices.

The folder is read once, on first use, and reused for every later call. Changes to the
files are not picked up until the server restarts (known limitation, see PLAN.md).
"""

from __future__ import annotations

import threading
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from cfdi_lens.config import Settings, settings_from_env
from cfdi_lens.loader import load_invoices
from cfdi_lens.models import Invoice, LoadResult
from cfdi_lens.queries import Link, related_by_index


class StoreUnavailable(Exception):
    """The invoice folder cannot be loaded. code maps to a Spanish message."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class InvoiceStore:
    settings: Settings
    result: LoadResult
    by_uuid: Mapping[str, Invoice]
    related_by: Mapping[str, tuple[Link, ...]]  # related UUID -> relations that name it

    @classmethod
    def from_settings(cls, settings: Settings) -> InvoiceStore:
        try:
            result = load_invoices(
                settings.data_dir,
                max_file_bytes=settings.max_file_bytes,
                max_files=settings.max_files,
            )
        except OSError:  # missing folder, not a directory, no permission
            raise StoreUnavailable("data_dir_not_found") from None
        by_uuid = MappingProxyType({inv.uuid: inv for inv in result.invoices})
        return cls(
            settings=settings,
            result=result,
            by_uuid=by_uuid,
            related_by=related_by_index(result.invoices),
        )


_lock = threading.Lock()
_store: InvoiceStore | None = None


def get_store() -> InvoiceStore:
    """Return the shared store, loading it from the environment on first use.

    A failed load is not cached, so fixing the configuration does not need a restart.
    """
    global _store
    with _lock:
        if _store is None:
            try:
                settings = settings_from_env()
            except ValueError:
                raise StoreUnavailable("invalid_settings") from None
            _store = InvoiceStore.from_settings(settings)
        return _store


def reset_store() -> None:
    """Forget the loaded store (used by tests and the eval runner)."""
    global _store
    with _lock:
        _store = None
