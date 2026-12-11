"""SAT status client: request body, response parsing, classes, cache and throttle. No network.

Fixtures in tests/fixtures/sat_status are synthetic. not_found.xml has the shape recorded in
the live probe of 2026-12-09; files named *_reported.xml have a [reported] shape that the
probe did not show.
"""

import gzip
import threading
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest
from defusedxml.ElementTree import fromstring as defused_fromstring

from cfdi_lens.limits import (
    STATUS_CACHE_TTL_SECONDS,
    STATUS_MIN_INTERVAL_SECONDS,
    STATUS_RESPONSE_MAX_BYTES,
    STATUS_TIMEOUT_SECONDS,
)
from cfdi_lens.trust import status
from cfdi_lens.trust.http_client import WORKER_THREAD_NAME, BadStatus, Timeout, TooLarge
from cfdi_lens.trust.status import (
    SOAP_ACTION,
    STATUS_URL,
    StatusClient,
    StatusResponseInvalid,
    build_expression,
    build_request_body,
    classify_code,
    classify_estado,
    parse_response,
    query_status,
)

FIXTURES = Path(__file__).parent / "fixtures" / "sat_status"
UUID_A = "11111111-2222-4333-8444-555555555555"  # made up
UUID_B = "66666666-7777-4888-9999-AAAAAAAAAAAA"  # made up
GENERIC_RFC = "XAXX010101000"
OWN_RFC = "EKU9003173C9"
NOW = datetime(2026, 12, 9, 21, 0, 0, tzinfo=timezone.utc)
ENVELOPE_NS = "http://schemas.xmlsoap.org/soap/envelope/"
TEMPURI = "http://tempuri.org/"


def fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def result_xml(fields: str) -> bytes:
    """A ConsultaResult envelope with the given child elements (prefix a: is the result ns)."""
    return (
        f'<s:Envelope xmlns:s="{ENVELOPE_NS}"><s:Body><ConsultaResponse xmlns="{TEMPURI}">'
        f'<ConsultaResult xmlns:a="{status.RESULT_NAMESPACE}" '
        'xmlns:i="http://www.w3.org/2001/XMLSchema-instance">'
        f"{fields}</ConsultaResult></ConsultaResponse></s:Body></s:Envelope>"
    ).encode()


class FakeSat:
    """MockTransport handler: answers every request with one body, optionally gzip-encoded."""

    def __init__(self, body: bytes = b"", *, status_code: int = 200, gzip_body: bool = False):
        self.body = body
        self.status_code = status_code
        self.gzip_body = gzip_body
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        content = gzip.compress(self.body) if self.gzip_body else self.body
        headers = {"Content-Type": "text/xml; charset=utf-8"}
        if self.gzip_body:
            headers["Content-Encoding"] = "gzip"
        # An iterator body is streamed like a real response (bytes content is pre-read).
        return httpx.Response(self.status_code, headers=headers, content=iter([content]))

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self)


class FakeClock:
    """Monotonic clock and sleep that only move when the test says so."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.sleeps: list[float] = []

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def client(sat: FakeSat, clock: FakeClock | None = None) -> StatusClient:
    clock = clock or FakeClock()
    return StatusClient(
        transport=sat.transport, monotonic=clock.monotonic, sleep=clock.sleep, now=lambda: NOW
    )


# --- expression and request body ----------------------------------------------------------


def test_expression_has_no_fe_and_keeps_total_and_rfc_as_given():
    assert build_expression(OWN_RFC, GENERIC_RFC, "1160.00", UUID_A) == (
        f"?re={OWN_RFC}&rr={GENERIC_RFC}&tt=1160.00&id={UUID_A}"
    )
    # tt is the XML Total as is: no padding, no reformatting.
    assert "&tt=0.000001&" in build_expression(OWN_RFC, GENERIC_RFC, "0.000001", UUID_A)
    # The RFC is not URL-encoded (same as satcfdi).
    assert build_expression("A&A010101AAA", "ÑAA010101AAA", "1", UUID_A).startswith(
        "?re=A&A010101AAA&rr=ÑAA010101AAA&"
    )


def test_request_body_escapes_the_expression_and_round_trips():
    expression = build_expression("A&A010101AAA", GENERIC_RFC, "1160.00", UUID_A)
    body = build_request_body(expression)
    assert b"?re=A&amp;A010101AAA&amp;rr=XAXX010101000&amp;tt=1160.00&amp;id=" in body
    assert b"<![CDATA[" not in body
    root = defused_fromstring(body, forbid_dtd=True)
    (node,) = root.iter(f"{{{TEMPURI}}}expresionImpresa")
    assert node.text == expression
    assert root.tag == f"{{{ENVELOPE_NS}}}Envelope"


@pytest.mark.parametrize("text", ["<script>", "a>b", 'quote"s', "apos'", "]]>"])
def test_request_body_escapes_markup_characters(text):
    root = defused_fromstring(build_request_body(text), forbid_dtd=True)
    (node,) = root.iter(f"{{{TEMPURI}}}expresionImpresa")
    assert node.text == text


def test_query_sends_soap_action_content_type_and_expression():
    sat = FakeSat(fixture("not_found.xml"))
    expression = build_expression("A&A010101AAA", GENERIC_RFC, "1160.00", UUID_A)
    query_status(expression, transport=sat.transport)
    (request,) = sat.requests
    assert request.method == "POST"
    assert str(request.url) == STATUS_URL
    assert request.headers["SOAPAction"] == SOAP_ACTION
    assert SOAP_ACTION == "http://tempuri.org/IConsultaCFDIService/Consulta"
    assert request.headers["Content-Type"] == "text/xml; charset=utf-8"
    sent = defused_fromstring(request.content, forbid_dtd=True)
    (node,) = sent.iter(f"{{{TEMPURI}}}expresionImpresa")
    assert node.text == expression
    assert "fe=" not in node.text


def test_query_uses_the_limits_and_never_retries(monkeypatch):
    calls = []

    def failing_fetch(method, url, **kwargs):
        calls.append((method, url, kwargs))
        raise BadStatus(503)

    monkeypatch.setattr(status, "fetch", failing_fetch)
    with pytest.raises(BadStatus):
        query_status("?re=x")
    ((method, url, kwargs),) = calls
    assert (method, url) == ("POST", STATUS_URL)
    assert kwargs["max_bytes"] == STATUS_RESPONSE_MAX_BYTES
    assert kwargs["timeout"] == STATUS_TIMEOUT_SECONDS


# --- responses -------------------------------------------------------------------------------


def test_not_found_probe_shape_sent_with_gzip():
    sat = FakeSat(fixture("not_found.xml"), gzip_body=True)
    response = query_status("?re=x", transport=sat.transport)
    assert response.code_class == "not_found"
    assert response.estado_class == "not_found"
    assert response.codigo_estatus == "N - 602: Comprobante no encontrado."
    assert response.estado == "No Encontrado"
    assert response.es_cancelable is None
    assert response.estatus_cancelacion is None
    assert response.validacion_efos is None


@pytest.mark.parametrize(
    ("name", "estado_class", "estado"),
    [
        ("found_vigente_reported.xml", "active", "Vigente"),
        ("found_cancelado_reported.xml", "cancelled", "Cancelado"),
    ],
)
def test_found_reported_shapes(name, estado_class, estado):
    response = parse_response(fixture(name))
    assert response.code_class == "found"
    assert response.estado_class == estado_class
    assert response.estado == estado
    assert response.validacion_efos == "200"  # returned raw, never interpreted


def test_invalid_expression_reported_shape():
    response = parse_response(fixture("invalid_expression_reported.xml"))
    assert response.code_class == "invalid_expression"
    assert response.estado is None
    assert response.estado_class == "unknown"


def test_unknown_code_and_estado_are_returned_raw():
    response = parse_response(fixture("unknown_values.xml"))
    assert response.code_class == "unknown"
    assert response.estado_class == "unknown"
    assert response.codigo_estatus == "X - 999: Valor nuevo del servicio."
    assert response.estado == "En revisión"
    assert response.validacion_efos == "300"


def test_xsi_nil_whitespace_and_missing_fields_are_none():
    response = parse_response(
        result_xml(
            '<a:CodigoEstatus>N - 602: x</a:CodigoEstatus><a:Estado i:nil="true"/>'
            "<a:EsCancelable>   </a:EsCancelable>"
        )
    )
    assert response.codigo_estatus == "N - 602: x"
    assert response.estado is None
    assert response.es_cancelable is None
    assert response.estatus_cancelacion is None  # absent
    assert response.validacion_efos is None  # absent


def test_field_in_another_namespace_is_treated_as_absent():
    response = parse_response(
        result_xml(
            '<a:CodigoEstatus>N - 602: x</a:CodigoEstatus><Estado xmlns="urn:other">Vigente</Estado>'
        )
    )
    assert response.estado is None
    assert response.estado_class == "unknown"


def test_raw_text_is_kept_but_classes_compare_after_strip():
    response = parse_response(
        result_xml("<a:CodigoEstatus>  S - ok </a:CodigoEstatus><a:Estado> Vigente </a:Estado>")
    )
    assert response.codigo_estatus == "  S - ok "
    assert response.estado == " Vigente "
    assert (response.code_class, response.estado_class) == ("found", "active")


@pytest.mark.parametrize(
    "body",
    [
        b"not xml",
        b"",
        result_xml("").replace(b"ConsultaResult", b"OtherResult"),
        b'<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"/>',
        result_xml("<a:Estado>Vigente</a:Estado><a:Estado>Cancelado</a:Estado>"),
        result_xml("<a:Estado>Vi<b>gen</b>te</a:Estado>"),
    ],
)
def test_invalid_responses_raise(body):
    with pytest.raises(StatusResponseInvalid):
        parse_response(body)


def test_empty_consulta_result_is_valid_with_every_field_none():
    response = parse_response(result_xml(""))
    assert response.codigo_estatus is None
    assert response.estado is None
    assert (response.code_class, response.estado_class) == ("unknown", "unknown")


def test_two_consulta_results_are_invalid():
    one = result_xml("<a:Estado>Vigente</a:Estado>")
    doubled = one.replace(b"</ConsultaResponse>", b"<ConsultaResult/></ConsultaResponse>")
    with pytest.raises(StatusResponseInvalid):
        parse_response(doubled)


def test_dtd_or_entity_is_rejected():
    with pytest.raises(StatusResponseInvalid):
        parse_response(fixture("with_entity.xml"))
    sat = FakeSat(fixture("with_entity.xml"))
    with pytest.raises(StatusResponseInvalid):
        query_status("?re=x", transport=sat.transport)


def test_soap_fault_with_http_500_is_bad_status():
    sat = FakeSat(fixture("soap_fault.xml"), status_code=500)
    with pytest.raises(BadStatus):
        query_status("?re=x", transport=sat.transport)


def test_response_over_the_limit_is_refused():
    padding = "x" * (STATUS_RESPONSE_MAX_BYTES + 1)
    sat = FakeSat(result_xml(f"<a:Estado>{padding}</a:Estado>"), gzip_body=True)
    with pytest.raises(TooLarge):
        query_status("?re=x", transport=sat.transport)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("N - 602: Comprobante no encontrado.", "not_found"),
        ("N - 602", "not_found"),
        ("N - 6021: other", "unknown"),
        ("n - 602: lower case", "unknown"),
        ("N - 601: La expresión impresa proporcionada no es válida.", "invalid_expression"),
        ("S - Comprobante obtenido satisfactoriamente.", "found"),
        ("S-no space", "unknown"),
        ("", "unknown"),
        (None, "unknown"),
    ],
)
def test_classify_code(text, expected):
    assert classify_code(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("No Encontrado", "not_found"),
        ("Vigente", "active"),
        ("Cancelado", "cancelled"),
        ("vigente", "unknown"),
        ("CANCELADO", "unknown"),
        ("Cancelado con aceptación", "unknown"),
        (None, "unknown"),
    ],
)
def test_classify_estado(text, expected):
    assert classify_estado(text) == expected


# --- cache and throttle ------------------------------------------------------------------------


def test_second_call_uses_the_cache_until_the_ttl_passes():
    sat = FakeSat(fixture("found_vigente_reported.xml"))
    clock = FakeClock()
    status_client = client(sat, clock)
    first = status_client.check(OWN_RFC, GENERIC_RFC, "1160.00", UUID_A)
    assert first.from_cache is False
    assert first.queried_at == NOW
    second = status_client.check(OWN_RFC, GENERIC_RFC, "1160.00", UUID_A)
    assert second.from_cache is True
    assert second.response == first.response
    assert second.queried_at == NOW
    assert len(sat.requests) == 1
    clock.now += STATUS_CACHE_TTL_SECONDS + 1
    third = status_client.check(OWN_RFC, GENERIC_RFC, "1160.00", UUID_A)
    assert third.from_cache is False
    assert len(sat.requests) == 2


def test_not_found_is_cached():
    sat = FakeSat(fixture("not_found.xml"))
    status_client = client(sat)
    status_client.check(OWN_RFC, GENERIC_RFC, "1.00", UUID_A)
    assert status_client.check(OWN_RFC, GENERIC_RFC, "1.00", UUID_A).from_cache is True
    assert len(sat.requests) == 1


@pytest.mark.parametrize("name", ["unknown_values.xml", "invalid_expression_reported.xml"])
def test_other_answers_are_not_cached(name):
    sat = FakeSat(fixture(name))
    status_client = client(sat)
    status_client.check(OWN_RFC, GENERIC_RFC, "1.00", UUID_A)
    assert status_client.check(OWN_RFC, GENERIC_RFC, "1.00", UUID_A).from_cache is False
    assert len(sat.requests) == 2


def test_errors_are_not_cached():
    sat = FakeSat(fixture("soap_fault.xml"), status_code=500)
    status_client = client(sat)
    with pytest.raises(BadStatus):
        status_client.check(OWN_RFC, GENERIC_RFC, "1.00", UUID_A)
    sat.status_code, sat.body = 200, fixture("not_found.xml")
    assert status_client.check(OWN_RFC, GENERIC_RFC, "1.00", UUID_A).from_cache is False
    assert len(sat.requests) == 2


def test_throttle_waits_for_the_minimum_interval_and_never_fails():
    sat = FakeSat(fixture("not_found.xml"))
    clock = FakeClock()
    status_client = client(sat, clock)
    status_client.check(OWN_RFC, GENERIC_RFC, "1.00", UUID_A)
    clock.now += 0.25
    status_client.check(OWN_RFC, GENERIC_RFC, "1.00", UUID_B)
    assert clock.sleeps == [pytest.approx(STATUS_MIN_INTERVAL_SECONDS - 0.25)]
    clock.now += 5
    status_client.check(OWN_RFC, GENERIC_RFC, "2.00", "77777777-7777-4777-8777-777777777777")
    assert len(clock.sleeps) == 1
    assert len(sat.requests) == 3


def test_timeout_caches_nothing_and_the_interval_counts_from_the_query_start(monkeypatch):
    monkeypatch.setattr(status, "STATUS_TIMEOUT_SECONDS", 0.3)
    released = threading.Event()

    def late_end():
        yield fixture("found_vigente_reported.xml")  # a "found" answer, before the deadline
        released.wait(1.0)  # but the stream only ends after it

    def late_answer(request):
        return httpx.Response(200, content=late_end())

    clock = FakeClock()
    status_client = StatusClient(
        transport=httpx.MockTransport(late_answer),
        monotonic=clock.monotonic,
        sleep=clock.sleep,
        now=lambda: NOW,
    )
    with pytest.raises(Timeout):
        status_client.check(OWN_RFC, GENERIC_RFC, "1160.00", UUID_A)
    released.set()
    for thread in threading.enumerate():
        if thread.name == WORKER_THREAD_NAME:
            thread.join(5)
    assert status_client._cache == {}  # the worker ended; its "found" answer was dropped
    clock.now += 0.25
    status_client._transport = FakeSat(fixture("not_found.xml")).transport
    assert status_client.check(OWN_RFC, GENERIC_RFC, "1160.00", UUID_A).from_cache is False
    # Measured from the start of the query that timed out, as before the worker thread.
    assert clock.sleeps == [pytest.approx(STATUS_MIN_INTERVAL_SECONDS - 0.25)]


def test_cache_hits_do_not_wait():
    sat = FakeSat(fixture("not_found.xml"))
    clock = FakeClock()
    status_client = client(sat, clock)
    status_client.check(OWN_RFC, GENERIC_RFC, "1.00", UUID_A)
    status_client.check(OWN_RFC, GENERIC_RFC, "1.00", UUID_A)
    assert clock.sleeps == []


def test_status_limit_values():
    assert STATUS_RESPONSE_MAX_BYTES == 64 * 1024
    assert STATUS_TIMEOUT_SECONDS == 10
    assert STATUS_MIN_INTERVAL_SECONDS == 1
    assert STATUS_CACHE_TTL_SECONDS == 900
