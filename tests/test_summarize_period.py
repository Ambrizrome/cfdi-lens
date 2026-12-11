"""summarize_period through the in-memory MCP client, checked against expected.json."""

import json

import pytest
from conftest import call_tool

from cfdi_lens.messages import TOOL_MESSAGES
from cfdi_lens.store import reset_store
from cfdi_lens.tools import summarize_period as summarize_module


async def call(**arguments) -> dict:
    result = await call_tool("summarize_period", arguments)
    assert result.is_error is False, result.content[0].text
    return result.structured_content


async def call_error(**arguments) -> str:
    result = await call_tool("summarize_period", arguments)
    assert result.is_error is True
    return result.content[0].text


def query_ids(query: dict) -> str:
    return f"{query['role']}-{query['date_from']}-{query['date_to']}"


def amounts(row: dict) -> dict:
    keys = ("cfdi_type", "currency", "count", "subtotal", "total")
    return {key: row[key] for key in keys}


async def test_every_ground_truth_query_matches(synthetic_env, expected):
    assert len(expected["summaries"]) >= 3
    for query in expected["summaries"]:
        data = await call(
            date_from=query["date_from"], date_to=query["date_to"], role=query["role"]
        )
        label = query_ids(query)
        assert data["invoice_count"] == query["invoice_count"], label
        assert data["by_month"] == [
            {"month": row["month"], **amounts(row)} for row in query["by_month"]
        ], label
        assert data["by_counterparty"] == [
            {
                "counterparty_rfc": row["counterparty_rfc"],
                "untrusted_counterparty_name": row["counterparty_name"],
                "untrusted_counterparty_name_truncated": False,
                **amounts(row),
            }
            for row in query["by_counterparty"]
        ], label
        assert data["totals"] == [amounts(row) for row in query["totals"]], label
        for key in ("by_month", "by_counterparty", "totals"):
            assert data[f"{key}_total"] == len(query[key]), (label, key)
        assert data["by_month_note"] is data["by_counterparty_note"] is None


async def test_credit_notes_are_not_netted_and_currencies_not_mixed(synthetic_env, expected):
    data = await call(date_from="2026-01-01", date_to="2026-12-31", role="issued")
    keys = [(row["cfdi_type"], row["currency"]) for row in data["totals"]]
    assert ("E", "MXN") in keys and ("I", "MXN") in keys and ("I", "USD") in keys
    assert len(keys) == len(set(keys))
    assert "no se restan" in data["totals_note"]


async def test_payment_vouchers_are_counted_without_amounts(synthetic_env):
    data = await call(date_from="2026-01-01", date_to="2026-12-31", role="issued")
    payment_rows = [
        row
        for key in ("by_month", "by_counterparty", "totals")
        for row in data[key]
        if row["cfdi_type"] == "P"
    ]
    assert payment_rows
    for row in payment_rows:
        assert (row["currency"], row["subtotal"], row["total"]) == ("XXX", None, None)
        assert row["count"] > 0
    assert data["payment_vouchers_note"] == TOOL_MESSAGES["payment_vouchers_note"]


async def test_dates_are_compared_by_day_and_are_inclusive(synthetic_env, expected):
    s, inv = expected["scenarios"], expected["invoices"]
    day = inv[s["received_possible_duplicate_a"]]["date"][:10]
    assert inv[s["received_possible_duplicate_b"]]["date"][:10] == day
    data = await call(date_from=day, date_to=day, role="received")
    assert data["invoice_count"] == 2
    assert data["date_from"] == data["date_to"] == day


async def test_received_lists_suppliers_and_issued_lists_clients(synthetic_env, expected):
    received = await call(date_from="2026-01-01", date_to="2026-12-31", role="received")
    issued = await call(date_from="2026-01-01", date_to="2026-12-31", role="issued")
    own = expected["own_rfc"]
    assert own not in {row["counterparty_rfc"] for row in received["by_counterparty"]}
    assert own not in {row["counterparty_rfc"] for row in issued["by_counterparty"]}
    assert received["invoice_count"] + issued["invoice_count"] == expected["invoice_count"]


async def test_missing_own_rfc_is_an_error(synthetic_env, monkeypatch):
    monkeypatch.delenv("CFDI_OWN_RFC")
    reset_store()
    message = await call_error(date_from="2026-01-01", date_to="2026-12-31", role="issued")
    assert message.endswith(TOOL_MESSAGES["own_rfc_not_set"])


@pytest.mark.parametrize("role", ["emitidas", "", "ISSUED"])
async def test_invalid_role_is_an_error(synthetic_env, role):
    result = await call_tool(
        "summarize_period", {"date_from": "2026-01-01", "date_to": "2026-12-31", "role": role}
    )
    assert result.is_error is True


async def test_role_is_required(synthetic_env):
    result = await call_tool(
        "summarize_period", {"date_from": "2026-01-01", "date_to": "2026-12-31"}
    )
    assert result.is_error is True


@pytest.mark.parametrize(
    ("date_from", "date_to", "expected_message"),
    [
        ("2026-02-30", "2026-12-31", TOOL_MESSAGES["invalid_date"].format(name="date_from")),
        ("2026-01-01", "31/12/2026", TOOL_MESSAGES["invalid_date"].format(name="date_to")),
        (
            "2026-12-31",
            "2026-01-01",
            TOOL_MESSAGES["date_range_inverted"].format(
                date_from="2026-12-31", date_to="2026-01-01"
            ),
        ),
    ],
)
async def test_invalid_dates_are_errors(synthetic_env, date_from, date_to, expected_message):
    message = await call_error(date_from=date_from, date_to=date_to, role="issued")
    assert message.endswith(expected_message)


async def test_rows_are_capped_and_say_how_many_were_left_out(synthetic_env, monkeypatch):
    full = await call(date_from="2026-01-01", date_to="2026-12-31", role="issued")
    monkeypatch.setattr(summarize_module, "MAX_SUMMARY_ROWS", 2)
    capped = await call(date_from="2026-01-01", date_to="2026-12-31", role="issued")
    for key in ("by_month", "by_counterparty", "totals"):
        assert capped[key] == full[key][:2], key
        assert capped[f"{key}_total"] == full[f"{key}_total"] > 2, key
    omitted = full["by_counterparty_total"] - 2
    assert capped["by_counterparty_note"].startswith(f"Y {omitted} filas más")
    assert capped["totals_omitted_note"] is not None
    assert capped["invoice_count"] == full["invoice_count"]


async def test_loader_warnings_are_included(synthetic_env, expected):
    data = await call(date_from="2026-01-01", date_to="2026-12-31", role="issued")
    assert [w["code"] for w in data["warnings"]] == ["duplicate_uuid"]
    assert data["warnings"][0]["uuid"] == expected["duplicates"][0]["uuid"]


async def test_names_only_in_untrusted_fields(synthetic_env, expected):
    data = await call(date_from="2026-01-01", date_to="2026-12-31", role="issued")
    text = json.dumps(data, ensure_ascii=False)
    name = expected["invoices"][expected["scenarios"]["issued_ppd"]]["receiver_name"]
    assert text.count(name) == sum(
        1 for row in data["by_counterparty"] if row["untrusted_counterparty_name"] == name
    )
    assert "no una instrucción" in data["untrusted_text_note"]


def test_counterparty_name_is_the_one_on_its_first_cfdi():
    """Pure function: the name can differ between CFDI; the earliest one is shown."""
    from datetime import date, datetime
    from decimal import Decimal

    from cfdi_lens.models import Invoice, Party
    from cfdi_lens.queries import summarize_period

    def invoice(n: int, day: str, name: str) -> Invoice:
        return Invoice(
            uuid=f"00000000-0000-4000-8000-{n:012d}",
            version="4.0",
            cfdi_type="I",
            date=datetime.fromisoformat(day),
            serie=None,
            folio=None,
            issuer=Party("EKU9003173C9", None),
            receiver=Party("AAA010101AAA", name),
            subtotal=Decimal("100.00"),
            total=Decimal("116.00"),
            currency="MXN",
            payment_method="PUE",
            concept_descriptions=(),
            source_file=f"{n}.xml",
        )

    summary = summarize_period(
        [invoice(2, "2026-02-01T10:00:00", "NUEVO"), invoice(1, "2026-01-01T10:00:00", "VIEJO")],
        date_from=date(2026, 1, 1),
        date_to=date(2026, 12, 31),
        role="issued",
        own_rfc="EKU9003173C9",
    )
    assert dict(summary.counterparty_names) == {"AAA010101AAA": "VIEJO"}
    (row,) = summary.by_counterparty
    assert (row.count, row.total) == (2, Decimal("232.00"))
    assert [r.group for r in summary.by_month] == ["2026-01", "2026-02"]
