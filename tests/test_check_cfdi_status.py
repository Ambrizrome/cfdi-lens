"""check_cfdi_status through the in-memory MCP client, with a mocked SAT transport. No network.

re, rr, tt and id come from data/synthetic/expected.json ("status_checks"), never from
production code.
"""

import gzip
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest
from conftest import call_tool
from defusedxml.ElementTree import fromstring as defused_fromstring

from cfdi_lens.limits import MAX_UNTRUSTED_TEXT_CHARS
from cfdi_lens.messages import status_message, tool_message
from cfdi_lens.tools.common import untrusted_text_note
from cfdi_lens.trust.status import RESULT_NAMESPACE, StatusClient, set_status_client

FIXTURES = Path(__file__).parent / "fixtures" / "sat_status"
NOW = datetime(2026, 12, 9, 21, 0, 0, tzinfo=timezone.utc)
MISSING_UUID = "00000000-0000-4000-8000-000000000000"


class FakeSat:
    """MockTransport handler with a settable answer; records every request."""

    def __init__(self) -> None:
        self.body = b""
        self.status_code = 200
        self.error: Exception | None = None
        self.requests: list[httpx.Request] = []

    def answer(self, name: str) -> None:
        self.body = (FIXTURES / name).read_bytes()

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.error is not None:
            raise self.error
        headers = {"Content-Type": "text/xml; charset=utf-8", "Content-Encoding": "gzip"}
        content = iter([gzip.compress(self.body)])  # streamed, like a real response
        return httpx.Response(self.status_code, headers=headers, content=content)

    def sent_expression(self, index: int = -1) -> str:
        root = defused_fromstring(self.requests[index].content, forbid_dtd=True)
        (node,) = root.iter("{http://tempuri.org/}expresionImpresa")
        return node.text


@pytest.fixture
def sat(synthetic_env, monkeypatch):
    """Status check enabled, with a process-wide client that talks to a FakeSat."""
    fake = FakeSat()
    monkeypatch.setenv("CFDI_ENABLE_STATUS_CHECK", "1")
    set_status_client(
        StatusClient(
            transport=httpx.MockTransport(fake),
            monotonic=lambda: 0.0,
            sleep=lambda seconds: None,
            now=lambda: NOW,
        )
    )
    yield fake
    set_status_client(None)


async def ok(uuid: str) -> dict:
    result = await call_tool("check_cfdi_status", {"uuid": uuid})
    assert result.is_error is False, result.content[0].text
    return result.structured_content


SDK_ERROR_PREFIX = "Error executing tool check_cfdi_status: "


async def error(uuid: str) -> str:
    """The fixed message of a tool error, without the prefix the MCP SDK adds."""
    result = await call_tool("check_cfdi_status", {"uuid": uuid})
    assert result.is_error is True
    text = result.content[0].text
    assert text.startswith(SDK_ERROR_PREFIX), text
    return text.removeprefix(SDK_ERROR_PREFIX)


@pytest.mark.parametrize("value", [None, "", "0", "false", "yes", "on"])
async def test_disabled_by_default_and_never_calls_sat(sat, monkeypatch, expected, value):
    if value is None:
        monkeypatch.delenv("CFDI_ENABLE_STATUS_CHECK")
    else:
        monkeypatch.setenv("CFDI_ENABLE_STATUS_CHECK", value)
    message = await error(expected["status_checks"]["active"]["uuid"])
    assert message == tool_message("status_check_disabled")
    assert "CFDI_ENABLE_STATUS_CHECK" in message
    assert sat.requests == []


@pytest.mark.parametrize("value", ["1", "true", " true ", "TRUE"])
async def test_enabled_values(sat, monkeypatch, expected, value):
    monkeypatch.setenv("CFDI_ENABLE_STATUS_CHECK", value)
    sat.answer("not_found.xml")
    await ok(expected["status_checks"]["not_found"]["uuid"])
    assert len(sat.requests) == 1


@pytest.mark.parametrize("uuid", ["not-a-uuid", "F5057FEE4C3E445982DD21250B729601", ""])
async def test_invalid_uuid_is_an_error_and_never_calls_sat(sat, uuid):
    assert await error(uuid) == tool_message("invalid_uuid")
    assert sat.requests == []


async def test_uuid_not_in_the_store_is_an_error_and_never_calls_sat(sat):
    assert await error(MISSING_UUID) == tool_message("invoice_not_found", uuid=MISSING_UUID)
    assert sat.requests == []


@pytest.mark.parametrize("scenario", ["cancelled", "active", "not_found", "unknown"])
async def test_scenarios_from_expected_json(sat, expected, scenario):
    check = expected["status_checks"][scenario]
    sat.answer(check["mocked_response"])
    data = await ok(check["uuid"])
    assert sat.sent_expression() == check["expression"]
    assert sat.sent_expression() == (
        f"?re={check['re']}&rr={check['rr']}&tt={check['tt']}&id={check['id']}"
    )
    assert data["uuid"] == check["uuid"]
    assert data["code_class"] == check["code_class"]
    assert data["estado_class"] == check["estado_class"]
    assert data["queried_at"] == "2026-12-09T21:00:00+00:00"
    assert data["from_cache"] is False
    assert data["notes"][:2] == [untrusted_text_note(), status_message("status_result_note")]


async def test_cancelled_returns_the_raw_fields(sat, expected):
    check = expected["status_checks"]["cancelled"]
    sat.answer(check["mocked_response"])
    data = await ok(check["uuid"])
    assert data["untrusted_codigo_estatus"] == "S - Comprobante obtenido satisfactoriamente."
    assert data["untrusted_estado"] == "Cancelado"
    assert data["untrusted_es_cancelable"] == "Cancelable sin aceptación"
    assert data["untrusted_estatus_cancelacion"] == "Cancelado sin aceptación"
    assert data["untrusted_validacion_efos"] == "200"
    assert data["untrusted_estado_truncated"] is False
    assert status_message("status_validacion_efos_note") in data["notes"]
    assert status_message("status_not_found_note") not in data["notes"]
    assert status_message("status_unknown_note") not in data["notes"]


async def test_not_found_is_a_result_with_its_note(sat, expected):
    check = expected["status_checks"]["not_found"]
    sat.answer(check["mocked_response"])
    data = await ok(check["uuid"])
    assert data["untrusted_estado"] == "No Encontrado"
    assert data["untrusted_es_cancelable"] is None
    assert data["untrusted_validacion_efos"] is None
    assert status_message("status_not_found_note") in data["notes"]
    assert status_message("status_validacion_efos_note") not in data["notes"]


async def test_unknown_values_are_shown_raw_with_their_note(sat, expected):
    check = expected["status_checks"]["unknown"]
    sat.answer(check["mocked_response"])
    data = await ok(check["uuid"])
    assert data["untrusted_codigo_estatus"] == "X - 999: Valor nuevo del servicio."
    assert data["untrusted_estado"] == "En revisión"
    assert status_message("status_unknown_note") in data["notes"]


async def test_second_call_comes_from_the_cache(sat, expected):
    check = expected["status_checks"]["active"]
    sat.answer(check["mocked_response"])
    await ok(check["uuid"])
    data = await ok(check["uuid"])
    assert data["from_cache"] is True
    assert data["queried_at"] == "2026-12-09T21:00:00+00:00"
    assert len(sat.requests) == 1


async def test_long_raw_field_is_truncated(sat, expected):
    long_estado = "E" * (MAX_UNTRUSTED_TEXT_CHARS + 100)
    sat.body = (
        '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body>'
        '<ConsultaResponse xmlns="http://tempuri.org/">'
        f'<ConsultaResult xmlns:a="{RESULT_NAMESPACE}">'
        f"<a:CodigoEstatus>S - ok</a:CodigoEstatus><a:Estado>{long_estado}</a:Estado>"
        "</ConsultaResult></ConsultaResponse></s:Body></s:Envelope>"
    ).encode()
    data = await ok(expected["status_checks"]["active"]["uuid"])
    assert data["untrusted_estado"] == "E" * MAX_UNTRUSTED_TEXT_CHARS
    assert data["untrusted_estado_truncated"] is True
    assert data["estado_class"] == "unknown"


@pytest.mark.parametrize(
    ("setup", "code"),
    [
        (
            lambda sat: setattr(sat, "error", httpx.ConnectError("boom https://x")),
            "status_request_failed",
        ),
        (lambda sat: setattr(sat, "error", httpx.ReadTimeout("slow")), "status_timeout"),
        (lambda sat: setattr(sat, "status_code", 500), "status_request_failed"),
        (lambda sat: setattr(sat, "body", b"<not xml"), "status_response_invalid"),
        (lambda sat: setattr(sat, "body", b"x" * (64 * 1024 + 1)), "status_response_too_large"),
    ],
)
async def test_network_and_response_errors_have_fixed_messages(sat, expected, setup, code):
    sat.answer("soap_fault.xml")
    setup(sat)
    message = await error(expected["status_checks"]["active"]["uuid"])
    assert message == tool_message(code)
    for leaked in ("boom", "https://", "slow", "consultaqr", "Synthetic fault"):
        assert leaked not in message
    assert len(sat.requests) == 1  # never retried
