"""Server instructions: every tool has its line, and forbidden words appear only in their rule."""

import re

import pytest
from mcp import Client

from cfdi_mcp.instructions import INSTRUCTIONS
from cfdi_mcp.messages import RECEIVABLES_MESSAGES, TOOL_MESSAGES
from cfdi_mcp.server import mcp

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
