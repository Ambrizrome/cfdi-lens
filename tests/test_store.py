"""Lazy, shared invoice store."""

import pytest

from cfdi_mcp import store
from cfdi_mcp.store import StoreUnavailable, get_store, reset_store


@pytest.fixture(autouse=True)
def fresh_store():
    reset_store()
    yield
    reset_store()


def test_loads_once_and_reuses(monkeypatch, synthetic_dir, expected):
    calls = []
    real_load = store.load_invoices

    def counting_load(*args, **kwargs):
        calls.append(args)
        return real_load(*args, **kwargs)

    monkeypatch.setattr(store, "load_invoices", counting_load)
    monkeypatch.setenv("CFDI_DATA_DIR", str(synthetic_dir))
    first = get_store()
    second = get_store()
    assert first is second
    assert len(calls) == 1
    assert set(first.by_uuid) == set(expected["invoices"])


def test_files_added_after_load_are_not_seen(monkeypatch, tmp_path, synthetic_dir):
    monkeypatch.setenv("CFDI_DATA_DIR", str(tmp_path))
    assert len(get_store().by_uuid) == 0
    (tmp_path / "a.xml").write_bytes((synthetic_dir / "01_issued_pue.xml").read_bytes())
    assert len(get_store().by_uuid) == 0  # documented limitation: restart to reload
    reset_store()
    assert len(get_store().by_uuid) == 1


def test_missing_data_dir_setting(monkeypatch):
    monkeypatch.delenv("CFDI_DATA_DIR", raising=False)
    with pytest.raises(StoreUnavailable) as error:
        get_store()
    assert error.value.code == "invalid_settings"


def test_missing_folder_is_not_cached(monkeypatch, tmp_path, synthetic_dir):
    monkeypatch.setenv("CFDI_DATA_DIR", str(tmp_path / "missing"))
    with pytest.raises(StoreUnavailable) as error:
        get_store()
    assert error.value.code == "data_dir_not_found"
    monkeypatch.setenv("CFDI_DATA_DIR", str(synthetic_dir))
    assert len(get_store().by_uuid) > 0
