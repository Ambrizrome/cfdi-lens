"""Lazy, shared invoice store."""

import pytest

from cfdi_lens import store
from cfdi_lens.store import StoreUnavailable, get_store, reset_store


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


def expected_related_by(invoices: dict) -> dict[str, list[tuple]]:
    """related UUID -> (kind, source UUID, TipoRelacion, NumParcialidad), from expected.json.

    Sources by date, then UUID; within one source, CfdiRelacionados before DoctoRelacionado.
    """
    index: dict[str, list[tuple]] = {}
    for source, entry in sorted(invoices.items(), key=lambda kv: (kv[1]["date"], kv[0])):
        for relation in entry["relations"]:
            for target in relation["uuids"]:
                link = ("cfdi_relacionado", source, relation["relation_type"], None)
                index.setdefault(target, []).append(link)
        for payment in entry["payments"]:
            for doc in payment["documents"]:
                link = ("docto_relacionado", source, None, doc["installment"])
                index.setdefault(doc["document_uuid"], []).append(link)
    return index


def test_related_by_index_matches_the_ground_truth(monkeypatch, synthetic_dir, expected):
    monkeypatch.setenv("CFDI_DATA_DIR", str(synthetic_dir))
    loaded = get_store()
    actual = {
        target: [
            (
                link.kind,
                link.source.uuid,
                link.relation_type,
                link.document.installment if link.document else None,
            )
            for link in links
        ]
        for target, links in loaded.related_by.items()
    }
    assert actual == expected_related_by(expected["invoices"])
    # Written by hand: two payments and a third-party credit note name ppd_two_payments.
    kinds = [kind for kind, *_ in actual[expected["scenarios"]["ppd_two_payments"]]]
    assert sorted(kinds) == ["cfdi_relacionado", "docto_relacionado", "docto_relacionado"]


@pytest.mark.parametrize("scenario", ["third_party_credit_note", "third_party_payment"])
def test_related_by_index_keeps_a_third_party_cfdi_that_relates_an_own_uuid(
    monkeypatch, synthetic_dir, expected, scenario
):
    monkeypatch.setenv("CFDI_DATA_DIR", str(synthetic_dir))
    loaded = get_store()
    source = expected["scenarios"][scenario]
    entry = expected["invoices"][source]
    assert entry["issuer_rfc"] != expected["own_rfc"]
    targets = {uuid for relation in entry["relations"] for uuid in relation["uuids"]}
    targets |= {
        doc["document_uuid"] for payment in entry["payments"] for doc in payment["documents"]
    }
    (target,) = targets
    assert expected["invoices"][target]["issuer_rfc"] == expected["own_rfc"]
    assert source in [link.source.uuid for link in loaded.related_by[target]]
