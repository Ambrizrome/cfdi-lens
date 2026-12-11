"""Spanish messages take only values the server chose or validated, never XML or file text."""

import json
from string import Formatter

import pytest
from mcp import Client

from cfdi_lens import messages as messages_module
from cfdi_lens.messages import (
    EFOS_MESSAGES,
    EFOS_REFRESH_MESSAGES,
    LOAD_MESSAGES,
    RECEIVABLES_MESSAGES,
    STATUS_MESSAGES,
    TOOL_MESSAGES,
)
from cfdi_lens.server import mcp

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


def test_status_notes_are_fixed_text_without_evaluative_labels():
    status_texts = {**STATUS_MESSAGES}
    status_texts.update({k: v for k, v in TOOL_MESSAGES.items() if k.startswith("status_")})
    assert set(STATUS_MESSAGES) == {
        "status_result_note",
        "status_not_found_note",
        "status_unknown_note",
        "status_validacion_efos_note",
    }
    for code, text in status_texts.items():
        assert fields(text) == set(), code
        lowered = text.lower()
        for word in ("apócrif", "apocrif", "fals", "fraud", "fantasma", "facturera", "ilegal"):
            assert word not in lowered, (code, word)


def test_status_check_disabled_says_what_is_sent_and_how_to_enable_it():
    text = TOOL_MESSAGES["status_check_disabled"]
    for item in ("RFC emisor", "RFC receptor", "el total", "UUID", "CFDI_ENABLE_STATUS_CHECK"):
        assert item in text, item


def test_status_result_note_is_informative_and_asks_for_review():
    text = STATUS_MESSAGES["status_result_note"]
    assert "queried_at" in text
    assert "Es informativo y requiere revisión de tu contador" in text


def test_status_not_found_note_says_it_is_a_result_not_an_error():
    text = STATUS_MESSAGES["status_not_found_note"]
    assert "Es un resultado de la consulta, no un error" in text
    assert "no es una conclusión sobre el comprobante" in text
    assert "emisión reciente" in text


def test_cancellation_notice_points_to_the_opt_in_status_check():
    text = RECEIVABLES_MESSAGES["cancellation_not_verified"]
    assert text.startswith("No se verificó ante el SAT si alguna de estas facturas")
    assert "una factura a la vez con check_cfdi_status" in text
    assert "CFDI_ENABLE_STATUS_CHECK" in text


EVALUATIVE_LABELS = ("fantasma", "facturera", "fraude", "riesgo", "limpio", "confiable")


def check_efos_texts() -> dict[str, str]:
    texts = dict(EFOS_MESSAGES)
    texts.update({k: v for k, v in TOOL_MESSAGES.items() if k.startswith("efos_")})
    texts["invalid_rfc"] = TOOL_MESSAGES["invalid_rfc"]
    return texts


def test_check_efos_messages_have_no_evaluative_labels():
    for code, text in check_efos_texts().items():
        lowered = text.lower()
        for label in EVALUATIVE_LABELS:
            assert label not in lowered, (code, label)


def test_check_efos_status_notes_describe_the_stage_without_qualifying_it():
    for code, text in check_efos_texts().items():
        assert "advers" not in text.lower(), code
    for key in ("desvirtuado", "sentencia_favorable"):
        assert "No es una situación adversa" not in EFOS_MESSAGES[f"efos_status_{key}"]


def test_check_efos_messages_only_take_numbers_set_by_the_server():
    for code, text in EFOS_MESSAGES.items():
        assert fields(text) <= {"max_chars", "max_age_days", "count"}, code


def test_check_efos_has_one_note_per_status_and_one_for_unknown():
    for key in ("presunto", "desvirtuado", "definitivo", "sentencia_favorable", "unknown"):
        assert f"efos_status_{key}" in EFOS_MESSAGES


def test_check_efos_notice_is_informative_and_asks_for_review():
    text = EFOS_MESSAGES["efos_notice"]
    assert "artículo 69-B del CFF" in text
    assert "No es una opinión sobre el contribuyente" in text
    assert "Revísalo con tu contador" in text


async def test_refresh_is_named_only_in_messages_that_say_the_administrator_runs_it():
    # The model reads the tool descriptions, relays these messages and may have a shell
    # (Claude Code): none of them may tell it or the reader to run the command. Descriptions
    # never name it; messages name it only with the administrator. EFOS_REFRESH_MESSAGES is
    # the refresh command's own output, read in a terminal by whoever runs it, never returned
    # by a tool.
    async with Client(mcp) as client:
        tools = (await client.list_tools()).tools
    assert len(tools) == 7
    descriptions = {
        tool.name: " ".join(f"{tool.description} {json.dumps(tool.input_schema)}".split())
        for tool in tools
    }
    for name, text in descriptions.items():
        for fragment in ("refresh", "cfdi_lens.trust.efos", "python -m"):
            assert fragment not in text, (name, fragment)
    assert (
        "The copy is updated only by whoever administers the server" in descriptions["check_efos"]
    )

    tool_facing = [
        messages
        for name, messages in vars(messages_module).items()
        if name.endswith("_MESSAGES") and name != "EFOS_REFRESH_MESSAGES"
    ]
    naming = {
        code: text
        for messages in tool_facing
        for code, text in messages.items()
        if "refresh" in text
    }
    assert set(naming) == {
        "efos_unavailable",
        "efos_copy_old",
        "efos_copy_date_unknown",
        "efos_copy_invalid",
    }
    command = "quien administra el servidor debe ejecutar el comando python -m cfdi_lens.trust.efos"
    for code, text in naming.items():
        assert f"{command} refresh" in text, code


def test_copy_invalid_names_every_cause():
    text = TOOL_MESSAGES["efos_copy_invalid"]
    for cause in ("pesa más de lo permitido", "no tiene el formato esperado"):
        assert cause in text
    assert "o no es un archivo regular" in text  # symlink, folder or named pipe


def test_refresh_command_messages_are_fixed_and_factual():
    allowed = {"path", "loaded_rows", "discarded_rows", "cutoff", "max_bytes", "detail"}
    for code, text in EFOS_REFRESH_MESSAGES.items():
        assert fields(text) <= allowed, code
        for label in EVALUATIVE_LABELS:
            assert label not in text.lower(), (code, label)
    for code in ("efos_refresh_failed", "efos_refresh_timeout", "efos_refresh_invalid"):
        assert "anterior, si existe, quedó intacta" in EFOS_REFRESH_MESSAGES[code], code
