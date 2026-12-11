"""Invalid tool arguments get a fixed Spanish message, never pydantic text or the value sent.

The SDK prefixes every tool error with "Error executing tool <name>: " (PLAN.md section 5).
"""

import pytest
from conftest import call_tool

from cfdi_lens.limits import MAX_INVOICE_LIMIT
from cfdi_lens.messages import tool_message

SECRET = "ZQX-SECRET-7731"
NUMBER = 987654321
PERIOD = {"date_from": "2026-01-01", "date_to": "2026-12-31"}

CASES = [
    ("list_invoices", {**PERIOD, "date_from": NUMBER}, "invalid_date", {"name": "date_from"}),
    ("list_invoices", {**PERIOD, "date_to": [SECRET]}, "invalid_date", {"name": "date_to"}),
    ("list_invoices", {**PERIOD, "cfdi_type": SECRET}, "invalid_cfdi_type", {}),
    ("list_invoices", {**PERIOD, "cfdi_type": NUMBER}, "invalid_cfdi_type", {}),
    ("list_invoices", {**PERIOD, "role": {"value": SECRET}}, "invalid_role", {}),
    ("list_invoices", {**PERIOD, "counterparty_rfc": NUMBER}, "invalid_rfc", {}),
    ("list_invoices", {**PERIOD, "counterparty_rfc": SECRET}, "invalid_rfc", {}),
    ("list_invoices", {**PERIOD, "counterparty_rfc": ""}, "invalid_rfc", {}),
    ("list_invoices", {**PERIOD, "counterparty_rfc": "   "}, "invalid_rfc", {}),
    ("list_invoices", {**PERIOD, "counterparty_rfc": "EKU9003173C9X"}, "invalid_rfc", {}),
    ("list_invoices", {**PERIOD, "counterparty_rfc": "EKU-900317-3C9"}, "invalid_rfc", {}),
    (
        "list_invoices",
        {**PERIOD, "limit": True},
        "invalid_limit",
        {"max_limit": MAX_INVOICE_LIMIT},
    ),
    (
        "list_invoices",
        {**PERIOD, "limit": False},
        "invalid_limit",
        {"max_limit": MAX_INVOICE_LIMIT},
    ),
    (
        "list_invoices",
        {**PERIOD, "limit": SECRET},
        "invalid_limit",
        {"max_limit": MAX_INVOICE_LIMIT},
    ),
    ("summarize_period", {**PERIOD, "role": SECRET}, "invalid_role", {}),
    (
        "summarize_period",
        {**PERIOD, "date_from": NUMBER, "role": "issued"},
        "invalid_date",
        {"name": "date_from"},
    ),
    ("ar_aging", {"as_of_date": {"date": SECRET}}, "invalid_date", {"name": "as_of_date"}),
    ("get_invoice", {"uuid": [SECRET]}, "invalid_uuid", {}),
    ("check_efos", {"rfc": NUMBER}, "invalid_rfc", {}),
    ("check_cfdi_status", {"uuid": NUMBER}, "invalid_uuid", {}),
]


@pytest.mark.parametrize(("tool", "arguments", "code", "values"), CASES)
async def test_wrong_type_or_value_gets_the_fixed_spanish_message(
    synthetic_env, monkeypatch, tool, arguments, code, values
):
    monkeypatch.setenv("CFDI_ENABLE_STATUS_CHECK", "1")  # check_cfdi_status: reach the UUID check
    result = await call_tool(tool, arguments)
    assert result.is_error is True
    text = result.content[0].text
    assert text == f"Error executing tool {tool}: " + tool_message(code, **values)
    assert SECRET not in text and str(NUMBER) not in text
    assert "validation error" not in text and "pydantic" not in text


@pytest.mark.parametrize("limit", [5, "5", 5.0])
async def test_limit_still_accepts_what_the_sdk_accepted(synthetic_env, limit):
    result = await call_tool(
        "list_invoices", {"date_from": "2000-01-01", "date_to": "2099-12-31", "limit": limit}
    )
    assert result.is_error is False, result.content[0].text
    assert result.structured_content["count"] == 5


async def test_counterparty_rfc_is_trimmed_and_upper_cased_like_check_efos(synthetic_env, expected):
    """The same rule as check_efos (PLAN.md section 5); any other change is an error."""
    own = expected["own_rfc"]
    exact = await call_tool("list_invoices", {**PERIOD, "counterparty_rfc": own})
    padded = await call_tool("list_invoices", {**PERIOD, "counterparty_rfc": f"  {own.lower()} "})
    assert exact.is_error is False and padded.is_error is False
    assert padded.structured_content == exact.structured_content
    assert exact.structured_content["total_matches"] > 0


async def test_cfdi_type_and_role_are_never_corrected(synthetic_env):
    for arguments, code in (
        ({"cfdi_type": "i"}, "invalid_cfdi_type"),
        ({"role": "Issued"}, "invalid_role"),
    ):
        result = await call_tool("list_invoices", {**PERIOD, **arguments})
        assert result.content[0].text.endswith(tool_message(code))


async def test_a_missing_required_argument_still_gets_the_sdk_text(synthetic_env):
    """Documented in PLAN.md section 5: the SDK rejects it before the tool runs."""
    result = await call_tool("summarize_period", PERIOD)
    assert result.is_error is True
    text = result.content[0].text
    assert text.startswith("Error executing tool summarize_period: ")
    assert "Field required" in text


async def test_input_schemas_still_advertise_the_declared_types():
    from mcp import Client

    from cfdi_lens.server import mcp

    async with Client(mcp) as client:
        schemas = {t.name: t.input_schema for t in (await client.list_tools()).tools}
    listed = schemas["list_invoices"]
    props = listed["properties"]
    assert listed["required"] == ["date_from", "date_to"]
    assert props["date_from"]["type"] == props["date_to"]["type"] == "string"
    assert props["cfdi_type"]["anyOf"] == [
        {"enum": ["I", "E", "P"], "type": "string"},
        {"type": "null"},
    ]
    assert props["role"]["anyOf"] == [
        {"enum": ["issued", "received"], "type": "string"},
        {"type": "null"},
    ]
    assert props["counterparty_rfc"]["anyOf"] == [{"type": "string"}, {"type": "null"}]
    assert (props["limit"]["type"], props["limit"]["default"]) == ("integer", 100)
    summary = schemas["summarize_period"]
    assert summary["required"] == ["date_from", "date_to", "role"]
    assert summary["properties"]["role"]["enum"] == ["issued", "received"]
    for tool, name in (
        ("get_invoice", "uuid"),
        ("ar_aging", "as_of_date"),
        ("check_efos", "rfc"),
        ("check_cfdi_status", "uuid"),
    ):
        assert schemas[tool]["required"] == [name]
        assert schemas[tool]["properties"][name]["type"] == "string"
