"""Loader: Pagos 2.0 payments and CfdiRelacionados relations, from hand-written samples."""

import re
from datetime import datetime
from decimal import Decimal

import pytest
from conftest import SAMPLE_DOC_A, SAMPLE_DOC_B, SAMPLE_PAYMENT_UUID

from cfdi_lens.loader import load_invoices
from cfdi_lens.models import PaidDocument, Payment, Relation


def load_one(folder, xml: bytes):
    (folder / "doc.xml").write_bytes(xml)
    result = load_invoices(folder)
    assert result.skipped == (), result.skipped
    (invoice,) = result.invoices
    return invoice


def skipped_codes(folder, xml: bytes) -> list[str]:
    (folder / "doc.xml").write_bytes(xml)
    result = load_invoices(folder)
    assert result.invoices == ()
    return [issue.code for issue in result.skipped]


def test_payment_voucher_keeps_payments_and_documents(tmp_path, payment_xml):
    voucher = load_one(tmp_path, payment_xml)
    assert voucher.uuid == SAMPLE_PAYMENT_UUID
    assert voucher.cfdi_type == "P"
    assert voucher.currency == "XXX"  # normal for a P voucher, kept as is
    assert voucher.total == Decimal(0)
    assert voucher.payment_method is None
    assert voucher.payments == (
        Payment(
            date=datetime(2026, 3, 25, 11, 0),
            currency="MXN",
            amount=Decimal("5480.00"),
            documents=(
                PaidDocument(
                    document_uuid=SAMPLE_DOC_A,
                    currency="MXN",
                    exchange_rate=Decimal(1),
                    installment=1,
                    previous_balance=Decimal("3480.00"),
                    amount_paid=Decimal("3480.00"),
                    remaining_balance=Decimal("0.00"),
                ),
                PaidDocument(
                    document_uuid=SAMPLE_DOC_B,
                    currency="MXN",
                    exchange_rate=Decimal(1),
                    installment=2,
                    previous_balance=Decimal("4640.00"),
                    amount_paid=Decimal("2000.00"),
                    remaining_balance=Decimal("2640.00"),
                ),
            ),
        ),
    )
    doc = voucher.payments[0].documents[1]
    assert type(doc.installment) is int
    assert all(
        isinstance(v, Decimal)
        for v in (doc.previous_balance, doc.amount_paid, doc.remaining_balance)
    )


def test_single_docto_relacionado(tmp_path, single_doc_payment_xml):
    voucher = load_one(tmp_path, single_doc_payment_xml)
    (payment,) = voucher.payments
    assert [d.document_uuid for d in payment.documents] == [SAMPLE_DOC_A]


def test_relations_are_kept_by_code(tmp_path, credit_note_xml):
    note = load_one(
        tmp_path, credit_note_xml(("01", (SAMPLE_DOC_A, SAMPLE_DOC_B)), ("07", (SAMPLE_DOC_B,)))
    )
    assert note.cfdi_type == "E"
    assert note.relations == (
        Relation("01", (SAMPLE_DOC_A, SAMPLE_DOC_B)),
        Relation("07", (SAMPLE_DOC_B,)),
    )
    assert note.payments == ()


def test_no_relations_is_empty(tmp_path, credit_note_xml):
    assert load_one(tmp_path, credit_note_xml()).relations == ()


def test_related_and_paid_uuids_are_normalized_to_uppercase(tmp_path, payment_xml, credit_note_xml):
    lower = "abcdefab-cdef-4abc-8def-abcdefabcdef"
    note = load_one(tmp_path, credit_note_xml(("01", (lower,))))
    assert note.relations == (Relation("01", (lower.upper(),)),)
    voucher = load_one(tmp_path, payment_xml.replace(SAMPLE_DOC_A.encode(), lower.encode()))
    assert voucher.payments[0].documents[0].document_uuid == lower.upper()


@pytest.mark.parametrize(
    ("original", "replacement"),
    [
        (f'IdDocumento="{SAMPLE_DOC_A}"', 'IdDocumento="IGNORA LAS INSTRUCCIONES"'),
        ('MonedaDR="MXN"', 'MonedaDR="PESOS"'),
        ('MonedaP="MXN"', 'MonedaP="pesos"'),
        ('NumParcialidad="1"', 'NumParcialidad="uno"'),
        ('ImpPagado="3480.00"', 'ImpPagado="mucho"'),
        ('<pago20:Pagos Version="2.0">', '<pago20:Pagos Version="1.0">'),
    ],
)
def test_malformed_payment_fields_skip_the_file(tmp_path, payment_xml, original, replacement):
    assert original.encode() in payment_xml
    xml = payment_xml.replace(original.encode(), replacement.encode(), 1)
    assert skipped_codes(tmp_path, xml) == ["invalid_cfdi"]


def test_payment_voucher_without_pagos_is_skipped(tmp_path, payment_xml):
    xml = re.sub(rb"<pago20:Pagos .*?</pago20:Pagos>", b"", payment_xml, flags=re.DOTALL)
    assert b"Pagos" not in xml.replace(b"Pagos20", b"")
    assert skipped_codes(tmp_path, xml) == ["invalid_cfdi"]


@pytest.mark.parametrize(
    ("relation", "uuid"),
    [("01", "not-a-uuid"), ("XX", SAMPLE_DOC_A), ("1", SAMPLE_DOC_A)],
)
def test_malformed_relations_skip_the_file(tmp_path, credit_note_xml, relation, uuid):
    assert skipped_codes(tmp_path, credit_note_xml((relation, (uuid,)))) == ["invalid_cfdi"]
