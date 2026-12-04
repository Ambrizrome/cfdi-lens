"""Spanish messages take only values the server chose or validated, never XML or file text."""

from string import Formatter

import pytest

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


@pytest.mark.parametrize("code", ["criteria_note", "pue_note"])
def test_notes_never_say_that_pue_invoices_were_paid_or_collected(code):
    lowered = RECEIVABLES_MESSAGES[code].lower()
    for stem in ("pagad", "cobrad"):
        assert stem not in lowered, (code, stem)


def test_criteria_note_does_not_claim_that_pue_invoices_were_collected():
    note = RECEIVABLES_MESSAGES["criteria_note"]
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


def test_aging_basis_note_says_days_since_issue_not_overdue_days():
    note = RECEIVABLES_MESSAGES["aging_basis_note"]
    assert "días desde la fecha de emisión" in note
    assert "no desde un vencimiento: no son días vencidos" in note


def test_pue_note_states_settled_at_issuance_and_the_sat_reissue_rule():
    note = RECEIVABLES_MESSAGES["pue_note"]
    assert "liquidadas al emitirse, bajo la opción PUE" in note
    assert "no puede mostrar si el dinero realmente se cobró" in note
    assert "no tiene datos bancarios" in note
    assert "debe cancelarse y reexpedirse como PPD" in note


def test_skipped_and_capped_notes_say_what_the_totals_cover():
    assert "pueden estar incompletos" in RECEIVABLES_MESSAGES["skipped_files_note"]
    assert "sí incluyen todos los elementos" in RECEIVABLES_MESSAGES["capped_lists_note"]
