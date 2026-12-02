"""Contract with satcfdi for type P (Pagos 2.0) and CfdiRelacionados.

These facts were verified on 2026-12-02 with satcfdi 26.11.1, lxml 6.2.1 and Python 3.14.4
(PLAN.md section 6). The loader relies on them; this test fails if a satcfdi upgrade
changes them.
"""

from datetime import datetime
from decimal import Decimal

from conftest import SAMPLE_DOC_A, SAMPLE_DOC_B
from satcfdi.cfdi import CFDI


def parse(xml: bytes) -> CFDI:
    return CFDI.from_string(xml)


def test_payment_amounts_are_decimal_and_dates_datetime(payment_xml):
    pago = parse(payment_xml)["Complemento"]["Pagos"]["Pago"][0]
    assert isinstance(pago["FechaPago"], datetime)
    assert pago["FechaPago"] == datetime(2026, 3, 25, 11, 0)
    assert pago["Monto"] == Decimal("5480.00") and isinstance(pago["Monto"], Decimal)
    doc = pago["DoctoRelacionado"][1]
    for name, value in (
        ("ImpSaldoAnt", "4640.00"),
        ("ImpPagado", "2000.00"),
        ("ImpSaldoInsoluto", "2640.00"),
        ("EquivalenciaDR", "1"),
    ):
        assert isinstance(doc[name], Decimal), name
        assert doc[name] == Decimal(value), name
    assert isinstance(doc["NumParcialidad"], int)  # satcfdi's Xint subclasses int
    assert doc["NumParcialidad"] == 2
    assert doc["IdDocumento"] == SAMPLE_DOC_B


def test_pago_and_docto_relacionado_are_always_lists(payment_xml, single_doc_payment_xml):
    two = parse(payment_xml)["Complemento"]["Pagos"]
    assert isinstance(two["Pago"], list) and len(two["Pago"]) == 1
    assert isinstance(two["Pago"][0]["DoctoRelacionado"], list)
    assert [d["IdDocumento"] for d in two["Pago"][0]["DoctoRelacionado"]] == [
        SAMPLE_DOC_A,
        SAMPLE_DOC_B,
    ]
    one = parse(single_doc_payment_xml)["Complemento"]["Pagos"]
    assert isinstance(one["Pago"], list) and len(one["Pago"]) == 1
    assert isinstance(one["Pago"][0]["DoctoRelacionado"], list)
    assert len(one["Pago"][0]["DoctoRelacionado"]) == 1


def test_catalog_values_are_code_objects_compare_by_code(payment_xml, credit_note_xml):
    cfdi = parse(payment_xml)
    doc = cfdi["Complemento"]["Pagos"]["Pago"][0]["DoctoRelacionado"][0]
    note = parse(credit_note_xml(("01", (SAMPLE_DOC_A,))))
    values = {
        "TipoDeComprobante": cfdi["TipoDeComprobante"],
        "Moneda": cfdi["Moneda"],
        "MonedaP": cfdi["Complemento"]["Pagos"]["Pago"][0]["MonedaP"],
        "MonedaDR": doc["MonedaDR"],
        "TipoRelacion": note["CfdiRelacionados"][0]["TipoRelacion"],
    }
    codes = {"TipoDeComprobante": "P", "Moneda": "XXX", "MonedaP": "MXN", "MonedaDR": "MXN"}
    codes["TipoRelacion"] = "01"
    for name, value in values.items():
        assert not isinstance(value, str), name
        assert value.code == codes[name], name
        assert str(value) != codes[name], name  # str() gives "code - description"


def test_payment_voucher_has_currency_xxx_and_total_zero(payment_xml):
    cfdi = parse(payment_xml)
    assert cfdi["Moneda"].code == "XXX"
    assert cfdi["Total"] == Decimal(0) and isinstance(cfdi["Total"], Decimal)
    assert cfdi["SubTotal"] == Decimal(0)
    assert cfdi.get("MetodoPago") is None


def test_cfdi_relacionados_is_a_list_of_groups_with_uuid_lists(credit_note_xml):
    one = parse(credit_note_xml(("01", (SAMPLE_DOC_A,))))["CfdiRelacionados"]
    assert isinstance(one, list) and len(one) == 1
    assert one[0]["CfdiRelacionado"] == [SAMPLE_DOC_A]

    two = parse(credit_note_xml(("01", (SAMPLE_DOC_A, SAMPLE_DOC_B))))["CfdiRelacionados"]
    assert two[0]["CfdiRelacionado"] == [SAMPLE_DOC_A, SAMPLE_DOC_B]

    groups = parse(credit_note_xml(("01", (SAMPLE_DOC_A,)), ("07", (SAMPLE_DOC_B,))))
    groups = groups["CfdiRelacionados"]
    assert [g["TipoRelacion"].code for g in groups] == ["01", "07"]
    assert [g["CfdiRelacionado"] for g in groups] == [[SAMPLE_DOC_A], [SAMPLE_DOC_B]]

    assert parse(credit_note_xml()).get("CfdiRelacionados") is None
