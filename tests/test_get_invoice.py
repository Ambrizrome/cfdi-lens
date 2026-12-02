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


async def test_related_documents_empty_with_note(synthetic_env, expected):
    data = await call(expected["scenarios"]["issued_ppd"])
    assert data["related_documents"] == []
    assert "todavía no se calculan" in data["related_documents_note"]


async def test_duplicate_warning_only_on_the_duplicated_invoice(synthetic_env, expected):
    (dup,) = expected["duplicates"]
    (warning,) = (await call(dup["uuid"]))["warnings"]
    assert warning["code"] == "duplicate_uuid"
    assert (await call(expected["scenarios"]["issued_ppd"]))["warnings"] == []
