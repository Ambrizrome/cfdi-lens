"""Lazy, shared invoice store."""

import pytest

from cfdi_mcp import store
from cfdi_mcp.queries import links_from
from cfdi_mcp.store import StoreUnavailable, get_store, reset_store


@pytest.fixture(autouse=True)
def fresh_store():
    reset_store()
    yield
    reset_store()


def test_cfdi_data_dir_with_tilde_is_expanded(monkeypatch, synthetic_dir, expected):
    monkeypatch.setenv("HOME", str(synthetic_dir.parent))
    monkeypatch.setenv("USERPROFILE", str(synthetic_dir.parent))
    monkeypatch.setenv("CFDI_DATA_DIR", "~/" + synthetic_dir.name)
    loaded = get_store()
    assert loaded.settings.data_dir == synthetic_dir
    assert len(loaded.result.invoices) == expected["invoice_count"]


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


def full_scan(invoices, uuid):
    """The related_by of uuid computed the slow way, scanning every loaded CFDI."""
    ordered = sorted(invoices, key=lambda inv: (inv.date, inv.uuid))
    return [link for inv in ordered for link in links_from(inv) if link.target_uuid == uuid]


def test_related_by_index_matches_a_full_scan(monkeypatch, synthetic_dir):
    monkeypatch.setenv("CFDI_DATA_DIR", str(synthetic_dir))
    loaded = get_store()
    invoices = loaded.result.invoices
    named = {link.target_uuid for inv in invoices for link in links_from(inv)}
    assert set(loaded.related_by) == named
    for uuid in named | set(loaded.by_uuid):
        assert list(loaded.related_by.get(uuid, ())) == full_scan(invoices, uuid), uuid
    assert sum(len(links) for links in loaded.related_by.values()) == sum(
        len(links_from(inv)) for inv in invoices
    )


@pytest.mark.parametrize("scenario", ["third_party_credit_note", "third_party_payment"])
def test_related_by_index_keeps_a_third_party_cfdi_that_relates_an_own_uuid(
    monkeypatch, synthetic_dir, expected, scenario
):
    monkeypatch.setenv("CFDI_DATA_DIR", str(synthetic_dir))
    loaded = get_store()
    source = loaded.by_uuid[expected["scenarios"][scenario]]
    assert source.issuer.rfc != expected["own_rfc"]
    (target,) = {link.target_uuid for link in links_from(source)}
    assert loaded.by_uuid[target].issuer.rfc == expected["own_rfc"]
    assert source.uuid in [link.source.uuid for link in loaded.related_by[target]]
