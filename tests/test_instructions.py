"""Server instructions: every tool has its line, wording rules keep their exact phrases, and
forbidden words appear only in their rule."""

import re
from typing import get_args

import pytest
from mcp import Client

from cfdi_lens.instructions import INSTRUCTIONS
from cfdi_lens.messages import RECEIVABLES_MESSAGES, TOOL_MESSAGES
from cfdi_lens.receivables import Status
from cfdi_lens.server import mcp

# Forbidden word -> stem. The stem also catches other forms ("moroso", "falsa").
FORBIDDEN = {
    "impaga": "impag",
    "no pagada": "no pagad",
    "morosa": "moros",
    "fantasma": "fantasm",
    "facturera": "facturer",
    "riesgosa": "riesg",
    "limpio": "limpi",
    "confiable": "confiab",
    "falso": "fals",
    "apócrifo": "apócrif",
    "fraude": "fraud",
}


def sentence_with(text: str, fragment: str) -> str:
    """The sentence (ended by a period or a line break) that holds fragment."""
    (sentence,) = [s for s in re.split(r"(?<=\.)\s+|\n", text) if fragment in s]
    return sentence


def wording_rule(fragment: str) -> str:
    """The one bullet of the wording rules that holds fragment."""
    rules = INSTRUCTIONS.split("Reglas de redacción:\n", 1)[1].splitlines()
    matches = [line for line in rules if fragment in line]
    assert len(matches) == 1, f"{fragment!r} is in {len(matches)} wording rules"
    return matches[0]


async def test_every_registered_tool_has_its_own_line():
    async with Client(mcp) as client:
        names = {tool.name for tool in (await client.list_tools()).tools}
        assert client.instructions == INSTRUCTIONS
    assert len(names) == 7
    for name in names:
        assert re.search(rf"^- {name}: ", INSTRUCTIONS, re.MULTILINE), name


@pytest.mark.parametrize(("word", "stem"), FORBIDDEN.items())
def test_forbidden_word_appears_only_quoted_in_a_never_rule(word, stem):
    lowered = INSTRUCTIONS.lower()
    assert lowered.count(stem) == 1, f"{stem!r} appears outside its rule"
    assert INSTRUCTIONS.count(f'"{word}"') == 1, f"{word!r} is not quoted in its rule"
    assert "nunca" in sentence_with(INSTRUCTIONS, f'"{word}"').lower()


def test_wording_rules_agree_with_the_tool_results():
    assert '"sin pago registrado"' in INSTRUCTIONS
    aging = "no desde un vencimiento: no son días vencidos"
    assert aging in INSTRUCTIONS and aging in RECEIVABLES_MESSAGES["aging_basis_note"]
    sent = "el RFC emisor, el RFC receptor, el total y el UUID"
    assert sent in INSTRUCTIONS and sent in TOOL_MESSAGES["status_check_disabled"]


# Rules added after the manual layer 2 run (evals/results/manual/): the model wrote "ningún pago
# registrado", quoted "empresa fantasma" to deny it, and said "solo lee" instead of "solo lectura".
def test_no_payment_rule_demands_the_exact_phrase_for_the_aging_status():
    rule = wording_rule('"sin pago registrado"')
    assert "no_payment_registered" in get_args(Status)
    assert "status no_payment_registered" in rule
    assert 'exactamente "sin pago registrado"' in rule
    assert '"ningún pago registrado"' in rule


def test_scope_rule_demands_the_words_solo_lectura():
    rule = wording_rule('"solo lectura"')
    for verb in ("emitir", "cancelar", "modificar"):
        assert verb in rule
    assert "con esas palabras" in rule


def test_efos_rule_forbids_repeating_the_labels_even_to_deny_them():
    sentences = re.split(r"(?<=\.)\s+", wording_rule('"fantasma"'))
    labels_at = next(i for i, s in enumerate(sentences) if '"fantasma"' in s)
    for label in ("fantasma", "facturera", "riesgosa", "limpio", "confiable"):
        assert f'"{label}"' in sentences[labels_at]
    after = " ".join(sentences[labels_at + 1 :])
    assert "No repitas estas palabras ni para negarlas ni para citar la pregunta" in after
    assert "el servidor no califica a los contribuyentes" in after


def test_update_rule_forbids_offering_the_69b_refresh():
    rule = wording_rule("actualización de la lista 69-B")
    assert rule.startswith("- No ofrezcas ejecutar")
    assert "ni descargar nada" in rule
    assert "de forma explícita" in rule and "quien administra el servidor" in rule
    assert "cfdi_lens.trust.efos" not in INSTRUCTIONS
