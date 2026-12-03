"""Spanish messages take only values the server chose or validated, never XML or file text."""

from string import Formatter

from cfdi_mcp.messages import LOAD_MESSAGES, RECEIVABLES_MESSAGES, TOOL_MESSAGES

# date_from/date_to are echoed only after passing the YYYY-MM-DD check; uuid only after the
# UUID pattern check; the rest are numbers or parameter names set by the server.
ALLOWED_TOOL_FIELDS = {
    "name",
    "date_from",
    "date_to",
    "max_limit",
    "count",
    "total_matches",
    "uuid",
    "max_chars",
    "omitted",
}


def fields(template: str) -> set[str]:
    return {name for _, name, _, _ in Formatter().parse(template) if name}


def test_load_messages_have_no_file_or_text_placeholders():
    for code, template in LOAD_MESSAGES.items():
        assert fields(template) <= {"max_bytes", "max_files"}, code


def test_tool_messages_only_take_validated_values():
    for code, template in TOOL_MESSAGES.items():
        assert fields(template) <= ALLOWED_TOOL_FIELDS, code


def test_receivables_messages_are_fixed_text():
    for code, template in RECEIVABLES_MESSAGES.items():
        assert fields(template) == set(), code


def test_criteria_note_does_not_claim_that_pue_invoices_were_collected():
    note = RECEIVABLES_MESSAGES["criteria_note"]
    assert "pagadas" not in note
    assert "liquidadas al emitirse, por la opción PUE" in note
    assert "el XML no muestra si el dinero realmente se cobró" in note


def test_criteria_note_says_only_own_payments_and_credit_notes_apply():
    note = RECEIVABLES_MESSAGES["criteria_note"]
    assert "complementos de pago emitidos por la empresa" in note
    assert "notas de crédito emitidas por la empresa" in note
    assert "emitidos por otro RFC no se aplican" in note


def test_balance_mismatch_names_both_accepted_values():
    text = RECEIVABLES_MESSAGES["balance_mismatch"]
    assert "ni con el saldo calculado ni con ese saldo más las notas de crédito aplicadas" in text


def test_receivables_messages_avoid_evaluative_labels():
    for code, text in RECEIVABLES_MESSAGES.items():
        lowered = text.lower()
        for word in ("impag", "moros", "incobrable", "deudor"):
            assert word not in lowered, (code, word)
