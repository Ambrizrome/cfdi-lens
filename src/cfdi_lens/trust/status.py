"""SAT CFDI status service client: ConsultaCFDIService, SOAP 1.1 (PLAN.md section 7).

Facts [verified 2026-12-09, live probe]: SOAP 1.1 with the SOAPAction below; an
expresionImpresa without fe is accepted; a not-found answer has CodigoEstatus
"N - 602: Comprobante no encontrado.", Estado "No Encontrado", empty EsCancelable,
EstatusCancelacion and ValidacionEFOS elements without xsi:nil, and comes gzip-compressed.

[reported], not seen in the probe: the "N - 601" and "S - " codes, Estado "Vigente" and
"Cancelado", and the meaning of ValidacionEFOS. Any value the classifier does not know is
returned raw with the class "unknown" (PLAN.md section 16, 2026-12-09).

The response is untrusted XML: it is parsed with defusedxml, never with xml.etree directly.
"""

from __future__ import annotations

import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import Literal
from xml.sax.saxutils import escape

import httpx
from defusedxml import DefusedXmlException
from defusedxml.ElementTree import ParseError
from defusedxml.ElementTree import fromstring as defused_fromstring

from cfdi_lens.limits import (
    STATUS_CACHE_TTL_SECONDS,
    STATUS_MIN_INTERVAL_SECONDS,
    STATUS_RESPONSE_MAX_BYTES,
    STATUS_TIMEOUT_SECONDS,
)
from cfdi_lens.trust.http_client import fetch

STATUS_URL = "https://consultaqr.facturaelectronica.sat.gob.mx/ConsultaCFDIService.svc"
SOAP_ACTION = "http://tempuri.org/IConsultaCFDIService/Consulta"
RESULT_NAMESPACE = "http://schemas.datacontract.org/2004/07/Sat.Cfdi.Negocio.ConsultaCfdi.Servicio"
REQUEST_HEADERS = {"Content-Type": "text/xml; charset=utf-8", "SOAPAction": SOAP_ACTION}

_ENVELOPE = (
    '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
    'xmlns:tem="http://tempuri.org/"><s:Body><tem:Consulta>'
    "<tem:expresionImpresa>{expression}</tem:expresionImpresa>"
    "</tem:Consulta></s:Body></s:Envelope>"
)
_XML_QUOTES = {'"': "&quot;", "'": "&apos;"}  # escape() already handles &, < and >

# ConsultaResult child element (local name) -> StatusResponse attribute.
_FIELDS = {
    "CodigoEstatus": "codigo_estatus",
    "Estado": "estado",
    "EsCancelable": "es_cancelable",
    "EstatusCancelacion": "estatus_cancelacion",
    "ValidacionEFOS": "validacion_efos",
}

CodeClass = Literal["found", "not_found", "invalid_expression", "unknown"]
EstadoClass = Literal["active", "cancelled", "not_found", "unknown"]

# A code is the prefix of CodigoEstatus; the text after it is never interpreted.
_NOT_FOUND_CODE = re.compile(r"N - 602(?![0-9])")  # [verified 2026-12-09, live probe]
_INVALID_EXPRESSION_CODE = re.compile(r"N - 601(?![0-9])")  # [reported]
_FOUND_PREFIX = "S - "  # [reported]

_ESTADOS: dict[str, EstadoClass] = {
    "No Encontrado": "not_found",  # [verified 2026-12-09, live probe]
    "Vigente": "active",  # [reported]
    "Cancelado": "cancelled",  # [reported]
}

# Answers worth caching; errors and unrecognized answers are always asked again.
_CACHED_CODE_CLASSES = ("found", "not_found")


class StatusResponseInvalid(Exception):
    """The SAT answer is not usable XML: invalid, with a DTD or entities, or no ConsultaResult."""

    def __init__(self) -> None:
        super().__init__("the SAT status response is invalid")


@dataclass(frozen=True)
class StatusResponse:
    """The five ConsultaResult fields, raw (None when empty or absent), and their classes."""

    codigo_estatus: str | None
    estado: str | None
    es_cancelable: str | None
    estatus_cancelacion: str | None
    validacion_efos: str | None  # never interpreted: its codes are [reported]
    code_class: CodeClass
    estado_class: EstadoClass


@dataclass(frozen=True)
class StatusResult:
    response: StatusResponse
    queried_at: datetime  # UTC time of the SAT answer (of the original answer when cached)
    from_cache: bool


def build_expression(emisor_rfc: str, receptor_rfc: str, total: str, uuid: str) -> str:
    """The expresionImpresa: ?re=...&rr=...&tt=...&id=..., with no fe.

    total is the CFDI Total as a decimal string, sent as is (no padding or reformatting).
    The RFCs are not URL-encoded, as satcfdi sends them.
    """
    return f"?re={emisor_rfc}&rr={receptor_rfc}&tt={total}&id={uuid}"


def build_request_body(expression: str) -> bytes:
    """The SOAP 1.1 envelope, with the expression escaped for XML (& becomes &amp;)."""
    return _ENVELOPE.format(expression=escape(expression, _XML_QUOTES)).encode("utf-8")


def classify_code(codigo_estatus: str | None) -> CodeClass:
    if codigo_estatus is None:
        return "unknown"
    text = codigo_estatus.strip()
    if _NOT_FOUND_CODE.match(text):
        return "not_found"
    if _INVALID_EXPRESSION_CODE.match(text):
        return "invalid_expression"
    if text.startswith(_FOUND_PREFIX):
        return "found"
    return "unknown"


def classify_estado(estado: str | None) -> EstadoClass:
    """Exact, case-sensitive match after strip(); anything else is unknown."""
    if estado is None:
        return "unknown"
    return _ESTADOS.get(estado.strip(), "unknown")


def _local_name(tag: object) -> str | None:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else None


def parse_response(raw: bytes) -> StatusResponse:
    """Read ConsultaResult from a SOAP answer. Raise StatusResponseInvalid if unusable.

    Only children in RESULT_NAMESPACE count; a field in another namespace is treated as
    absent. A field that repeats or contains elements makes the answer invalid.
    """
    try:
        root = defused_fromstring(raw, forbid_dtd=True, forbid_entities=True, forbid_external=True)
    except (DefusedXmlException, ParseError):
        raise StatusResponseInvalid() from None
    results = [el for el in root.iter() if _local_name(el.tag) == "ConsultaResult"]
    if len(results) != 1:
        raise StatusResponseInvalid()

    values: dict[str, str | None] = {}
    for child in results[0]:
        namespace, _, local = child.tag.partition("}")
        attribute = _FIELDS.get(local)
        if namespace != "{" + RESULT_NAMESPACE or attribute is None:
            continue
        if attribute in values or len(child):
            raise StatusResponseInvalid()
        text = child.text
        values[attribute] = text if text and text.strip() else None

    codigo = values.get("codigo_estatus")
    estado = values.get("estado")
    return StatusResponse(
        codigo_estatus=codigo,
        estado=estado,
        es_cancelable=values.get("es_cancelable"),
        estatus_cancelacion=values.get("estatus_cancelacion"),
        validacion_efos=values.get("validacion_efos"),
        code_class=classify_code(codigo),
        estado_class=classify_estado(estado),
    )


def query_status(
    expression: str, *, transport: httpx.BaseTransport | None = None
) -> StatusResponse:
    """One request to the SAT status service, with no retry. Raises TrustHTTPError or
    StatusResponseInvalid."""
    raw = fetch(
        "POST",
        STATUS_URL,
        headers=REQUEST_HEADERS,
        content=build_request_body(expression),
        max_bytes=STATUS_RESPONSE_MAX_BYTES,
        timeout=STATUS_TIMEOUT_SECONDS,
        transport=transport,
    )
    return parse_response(raw)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class StatusClient:
    """Status queries with an in-memory cache per UUID and a minimum interval between queries.

    Nothing is written to disk. Only found and not_found answers are cached, for
    STATUS_CACHE_TTL_SECONDS; errors are never cached. A query that comes too soon waits
    (it never fails) until STATUS_MIN_INTERVAL_SECONDS have passed since the previous one.
    Clocks and sleep are injectable for tests.
    """

    def __init__(
        self,
        *,
        transport: httpx.BaseTransport | None = None,
        monotonic: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        now: Callable[[], datetime] = _utc_now,
    ) -> None:
        self._transport = transport
        self._monotonic = monotonic
        self._sleep = sleep
        self._now = now
        self._lock = threading.Lock()
        self._cache: dict[str, tuple[float, StatusResult]] = {}
        self._last_query: float | None = None

    def check(self, emisor_rfc: str, receptor_rfc: str, total: str, uuid: str) -> StatusResult:
        with self._lock:
            cached = self._cache.get(uuid)
            if cached is not None:
                stored_at, result = cached
                if self._monotonic() - stored_at < STATUS_CACHE_TTL_SECONDS:
                    return replace(result, from_cache=True)
                del self._cache[uuid]

            self._wait_for_interval()
            self._last_query = self._monotonic()
            expression = build_expression(emisor_rfc, receptor_rfc, total, uuid)
            response = query_status(expression, transport=self._transport)
            result = StatusResult(response=response, queried_at=self._now(), from_cache=False)
            if response.code_class in _CACHED_CODE_CLASSES:
                self._cache[uuid] = (self._monotonic(), result)
            return result

    def _wait_for_interval(self) -> None:
        if self._last_query is None:
            return
        remaining = STATUS_MIN_INTERVAL_SECONDS - (self._monotonic() - self._last_query)
        if remaining > 0:
            self._sleep(remaining)


_shared_lock = threading.Lock()
_shared_client: StatusClient | None = None


def get_status_client() -> StatusClient:
    """The process-wide client, so the cache and the interval cover every tool call."""
    global _shared_client
    with _shared_lock:
        if _shared_client is None:
            _shared_client = StatusClient()
        return _shared_client


def set_status_client(status_client: StatusClient | None) -> None:
    """Replace the process-wide client (tests and the eval runner); None restores the default."""
    global _shared_client
    with _shared_lock:
        _shared_client = status_client
