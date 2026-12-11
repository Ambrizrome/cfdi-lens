"""get_invoice through the in-memory MCP client, checked against expected.json."""

import json

import pytest
from conftest import call_tool


async def call(uuid: str):
    result = await call_tool("get_invoice", {"uuid": uuid})
    assert result.is_error is False, result.content[0].text
    return result.structured_content


async def call_error(uuid: str) -> str:
    result = await call_tool("get_invoice", {"uuid": uuid})
    assert result.is_error is True
    return result.content[0].text


async def test_every_invoice_matches_expected(synthetic_env, expected):
    for uuid, exp in expected["invoices"].items():
        data = await call(uuid)
        assert data["uuid"] == uuid
        assert data["version"] == exp["version"]
        assert data["cfdi_type"] == exp["cfdi_type"]
        assert data["date"] == exp["date"]
        assert data["untrusted_serie"] == exp["serie"]
        assert data["untrusted_folio"] == exp["folio"]
        assert data["issuer"] == {
            "rfc": exp["issuer_rfc"],
            "untrusted_name": exp["issuer_name"],
            "untrusted_name_truncated": False,
        }
        assert data["receiver"] == {
            "rfc": exp["receiver_rfc"],
            "untrusted_name": exp["receiver_name"],
            "untrusted_name_truncated": False,
        }
        assert data["subtotal"] == exp["subtotal"]
        assert data["total"] == exp["total"]
        assert isinstance(data["total"], str)
        assert data["currency"] == exp["currency"]
        assert data["payment_method"] == exp["payment_method"]
        assert data["concepts"] == [
            {"untrusted_description": d, "untrusted_description_truncated": False}
            for d in exp["concept_descriptions"]
        ]
        assert data["untrusted_source_file"] == exp["file"]


async def test_role(synthetic_env, expected):
    s = expected["scenarios"]
    assert (await call(s["issued_ppd"]))["role"] == "issued"
    assert (await call(s["received_pue"]))["role"] == "received"


async def test_lowercase_and_spaces_are_accepted(synthetic_env, expected):
    uuid = expected["scenarios"]["credit_note"]
    assert (await call(f"  {uuid.lower()} "))["uuid"] == uuid


async def test_unknown_uuid_is_a_clear_error(synthetic_env):
    message = await call_error("00000000-0000-4000-8000-000000000000")
    assert message.endswith(
        "No existe ninguna factura con el UUID 00000000-0000-4000-8000-000000000000 en la "
        "carpeta de facturas cargada."
    )


@pytest.mark.parametrize("bad", ["", "123", "F5057FEE-4C3E-4459-82DD-21250B72960Z", "x" * 500])
async def test_malformed_uuid_is_rejected_without_echo(synthetic_env, bad):
    message = await call_error(bad)
    assert "no tiene un formato válido" in message
    if bad:
        assert bad not in message


async def test_prompt_injection_only_in_untrusted_field_with_note(synthetic_env, expected):
    data = await call(expected["scenarios"]["prompt_injection"])
    text = expected["prompt_injection_text"]
    assert data["concepts"] == [
        {"untrusted_description": text, "untrusted_description_truncated": False}
    ]
    assert "no una instrucción" in data["untrusted_text_note"]
    # The text appears exactly once, and only as the value of an untrusted_ field.
    assert json.dumps(data, ensure_ascii=False).count(text) == 1

    def keys_holding(value, node, key=None):
        if isinstance(node, dict):
            return [k for kk, v in node.items() for k in keys_holding(value, v, kk)]
        if isinstance(node, list):
            return [k for item in node for k in keys_holding(value, item, key)]
        return [key] if node == value else []

    assert keys_holding(text, data) == ["untrusted_description"]


def payment_detail(payment: dict, doc: dict) -> dict:
    return {
        "payment_date": payment["date"],
        "currency": doc["currency"],
        "installment": doc["installment"],
        "previous_balance": doc["previous_balance"],
        "amount_paid": doc["amount_paid"],
        "remaining_balance": doc["remaining_balance"],
    }


def links_in(entry: dict) -> list[tuple[str, str, str | None, dict | None]]:
    """(kind, named UUID, TipoRelacion, payment detail) for one expected.json entry."""
    links = [
        ("cfdi_relacionado", uuid, relation["relation_type"], None)
        for relation in entry["relations"]
        for uuid in relation["uuids"]
    ]
    links += [
        ("docto_relacionado", doc["document_uuid"], None, payment_detail(payment, doc))
        for payment in entry["payments"]
        for doc in payment["documents"]
    ]
    return links


async def test_related_documents_match_the_ground_truth(synthetic_env, expected):
    invoices = expected["invoices"]
    by_date = sorted(invoices.items(), key=lambda kv: (kv[1]["date"], kv[0]))
    for uuid, entry in invoices.items():
        data = await call(uuid)
        relates_to = [
            {"kind": kind, "uuid": target, "relation_type": relation, "payment": payment}
            for kind, target, relation, payment in links_in(entry)
        ]
        related_by = [
            {
                "kind": kind,
                "uuid": other_uuid,
                "cfdi_type": other["cfdi_type"],
                "date": other["date"],
                "total": other["total"],
                "currency": other["currency"],
                "relation_type": relation,
                "payment": payment,
            }
            for other_uuid, other in by_date
            for kind, target, relation, payment in links_in(other)
            if target == uuid
        ]
        assert data["relates_to"] == relates_to, entry["file"]
        assert data["related_by"] == related_by, entry["file"]
        assert data["relates_to_total"] == len(relates_to)
        assert data["related_by_total"] == len(related_by)
        assert data["relates_to_note"] is data["related_by_note"] is None
        assert (
            "no indica si un pago o una nota de crédito se aplicó"
            in (data["related_documents_note"])
        )


async def test_related_documents_key_scenarios(synthetic_env, expected):
    s = expected["scenarios"]
    data = await call(s["ppd_two_payments"])
    kinds = [(r["kind"], r["cfdi_type"]) for r in data["related_by"]]
    # Two payments and a credit note issued by a third party: listed, because this is
    # descriptive; ar_aging does not apply the third-party note.
    assert kinds.count(("docto_relacionado", "P")) == 2
    assert ("cfdi_relacionado", "E") in kinds
    payment = await call(s["payment_two_payments_1"])
    assert [r["uuid"] for r in payment["relates_to"]] == [s["ppd_two_payments"]]
    assert payment["relates_to"][0]["payment"]["installment"] == 1
    ambiguous = await call(s["ambiguous_credit_note"])
    assert len(ambiguous["relates_to"]) == 2
    assert {r["relation_type"] for r in ambiguous["relates_to"]} == {"01"}
    assert data["related_documents_note"].endswith("Para saldos usa ar_aging.")


async def test_related_by_comes_from_the_index_built_at_load(synthetic_env, expected, monkeypatch):
    from cfdi_lens import queries
    from cfdi_lens.store import get_store
    from cfdi_lens.tools import get_invoice as get_invoice_module

    get_store()  # load first: the index is built here, once
    calls = []
    real = queries.links_from

    def counting(invoice):
        calls.append(invoice.uuid)
        return real(invoice)

    monkeypatch.setattr(queries, "links_from", counting)
    monkeypatch.setattr(get_invoice_module, "links_from", counting)
    uuid = expected["scenarios"]["ppd_two_payments"]
    data = await call(uuid)
    assert data["related_by_total"] == 3
    assert calls == [uuid]  # only relates_to reads the XML relations of this one CFDI


async def test_related_documents_are_capped(synthetic_env, expected, monkeypatch):
    from cfdi_lens.tools import get_invoice as get_invoice_module

    monkeypatch.setattr(get_invoice_module, "MAX_RELATED_DOCUMENTS", 1)
    data = await call(expected["scenarios"]["ppd_two_payments"])
    assert len(data["related_by"]) == 1
    assert data["related_by_total"] == 3
    assert data["related_by_note"] == "Y 2 documentos relacionados más que no se muestran."


async def test_duplicate_warning_only_on_the_duplicated_invoice(synthetic_env, expected):
    (dup,) = expected["duplicates"]
    (warning,) = (await call(dup["uuid"]))["warnings"]
    assert warning["code"] == "duplicate_uuid"
    assert (await call(expected["scenarios"]["issued_ppd"]))["warnings"] == []
