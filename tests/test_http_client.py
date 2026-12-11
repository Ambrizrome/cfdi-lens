"""The single HTTP client: allowed hosts, HTTPS only, no redirects, size cap, total deadline.

No network.
"""

import gzip
import logging
import socket
import threading
import time

import httpx
import pytest
from conftest import NetworkDisabledError

from cfdi_lens.trust.hosts import ALLOWED_HOSTS
from cfdi_lens.trust.http_client import (
    WORKER_THREAD_NAME,
    BadStatus,
    HostNotAllowed,
    Timeout,
    TooLarge,
    TrustHTTPError,
    check_url,
    fetch,
)

SAT = "consultaqr.facturaelectronica.sat.gob.mx"
BLOB = "wu1agsprosta001.blob.core.windows.net"
EFOS_PATH = "/agsc-publicaciones/Datos_abiertos/Documents_AGAFF/"
STATUS_URL = f"https://{SAT}/ConsultaCFDIService.svc"
CSV_URL = f"https://{BLOB}{EFOS_PATH}Listado_completo_69-B.csv"
DEADLINE = 0.3  # a short total deadline for the timing tests (seconds)
SLACK = 1.0  # fetch must give up within DEADLINE + SLACK


def streamed(status: int, content=b"", headers: dict | None = None):
    """A response factory whose body is a stream, as from a real server.

    httpx pre-reads a Response built from bytes, so iter_raw() would fail on it.
    """
    chunks = [content] if isinstance(content, bytes) else list(content)
    return lambda: httpx.Response(status, headers=headers, content=iter(chunks))


class Recorder:
    """A MockTransport handler that records each request and answers with a new response."""

    def __init__(self, response):
        self.response = response  # a factory from streamed(), or an exception to raise
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if isinstance(self.response, Exception):
            raise self.response
        return self.response()

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self)


def get(url: str, recorder: Recorder, max_bytes: int = 1000, timeout: float = 5) -> bytes:
    return fetch("GET", url, max_bytes=max_bytes, timeout=timeout, transport=recorder.transport)


def join_fetch_workers() -> None:
    """Wait for the worker threads that fetch left running after a Timeout."""
    for thread in threading.enumerate():
        if thread.name == WORKER_THREAD_NAME:
            thread.join(5)


def timed_fetch(handler) -> float:
    """Run fetch with the DEADLINE, expect Timeout and return the seconds it took."""
    start = time.monotonic()
    with pytest.raises(Timeout):
        fetch(
            "GET", CSV_URL, max_bytes=1000, timeout=DEADLINE, transport=httpx.MockTransport(handler)
        )
    return time.monotonic() - start


def test_allowed_hosts_are_exact_lowercase_names_with_a_path_prefix():
    assert ALLOWED_HOSTS == {
        "consultaqr.facturaelectronica.sat.gob.mx": "/ConsultaCFDIService.svc",
        "wu1agsprosta001.blob.core.windows.net": (
            "/agsc-publicaciones/Datos_abiertos/Documents_AGAFF/"
        ),
    }


@pytest.mark.parametrize("url", [STATUS_URL, STATUS_URL + "?wsdl", CSV_URL])
def test_allowed_url_returns_the_body(url):
    recorder = Recorder(streamed(200, content=b"body"))
    assert get(url, recorder) == b"body"
    assert len(recorder.requests) == 1


def test_host_match_ignores_case():
    recorder = Recorder(streamed(200, content=b"ok"))
    assert get(STATUS_URL.replace("consultaqr", "ConsultaQR"), recorder) == b"ok"


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/ConsultaCFDIService.svc",
        # Look-alike hosts: a suffix or prefix match would accept these.
        f"https://evil-{BLOB}{EFOS_PATH}x.csv",
        f"https://{SAT}.evil.com/ConsultaCFDIService.svc",
        f"https://{BLOB}.evil.example{EFOS_PATH}x.csv",
        f"https://other.blob.core.windows.net{EFOS_PATH}x.csv",
        "https://facturaelectronica.sat.gob.mx/ConsultaCFDIService.svc",
        f"https://{SAT}./ConsultaCFDIService.svc",
        # Plain http.
        f"http://{SAT}/ConsultaCFDIService.svc",
        f"http://{BLOB}{EFOS_PATH}x.csv",
        # Wrong path prefix.
        f"https://{BLOB}/agsc-publicaciones/other/x.csv",
        f"https://{BLOB}/x.csv",
        f"https://{SAT}/ConsultaCFDIService.svcX",
        f"https://{SAT}/",
        # Dot segments that leave the prefix (encoded, so the URL parser keeps them).
        f"https://{BLOB}{EFOS_PATH}%2e%2e/x.csv",
        # Credentials or a non-default port.
        f"https://user:pw@{SAT}/ConsultaCFDIService.svc",
        f"https://{SAT}:8443/ConsultaCFDIService.svc",
        "not a url",
    ],
)
def test_url_not_allowed_is_refused_before_any_request(url):
    recorder = Recorder(streamed(200, content=b"body"))
    with pytest.raises(HostNotAllowed):
        get(url, recorder)
    assert recorder.requests == []


def test_check_url_accepts_the_two_endpoints():
    assert check_url(STATUS_URL).host == "consultaqr.facturaelectronica.sat.gob.mx"
    assert check_url(CSV_URL).host == "wu1agsprosta001.blob.core.windows.net"


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_redirects_are_errors_and_never_followed(status):
    recorder = Recorder(streamed(status, headers={"Location": STATUS_URL + "?wsdl"}))
    with pytest.raises(BadStatus) as caught:
        get(STATUS_URL, recorder)
    assert caught.value.status_code == status
    assert len(recorder.requests) == 1


def test_error_status_message_never_includes_the_body():
    recorder = Recorder(streamed(500, content=b"<Fault>SECRET-BODY-TEXT</Fault>"))
    with pytest.raises(BadStatus) as caught:
        get(STATUS_URL, recorder)
    assert caught.value.status_code == 500
    assert "SECRET" not in str(caught.value)
    assert "consultaqr" not in str(caught.value)


def test_gzip_body_is_decoded():
    recorder = Recorder(
        streamed(200, content=gzip.compress(b"hello"), headers={"Content-Encoding": "gzip"})
    )
    assert get(STATUS_URL, recorder) == b"hello"


def test_gzip_body_over_the_decoded_limit_is_refused_although_compressed_is_small():
    compressed = gzip.compress(b"0" * 100_000)
    assert len(compressed) < 1000  # small on the wire
    recorder = Recorder(streamed(200, content=compressed, headers={"Content-Encoding": "gzip"}))
    with pytest.raises(TooLarge):
        get(STATUS_URL, recorder, max_bytes=1000)


def test_decoded_body_exactly_at_the_limit_is_accepted():
    recorder = Recorder(
        streamed(200, content=gzip.compress(b"x" * 1000), headers={"Content-Encoding": "gzip"})
    )
    assert get(STATUS_URL, recorder, max_bytes=1000) == b"x" * 1000


def test_plain_body_over_the_limit_is_refused_while_streaming():
    chunks = [b"x" * 600, b"x" * 600, b"never read"]
    recorder = Recorder(streamed(200, content=chunks))
    with pytest.raises(TooLarge):
        get(CSV_URL, recorder, max_bytes=1000)


@pytest.mark.parametrize("encoding", ["br", "deflate", "zstd", "gzip, gzip"])
def test_unsupported_content_encoding_is_refused(encoding):
    recorder = Recorder(streamed(200, content=b"x", headers={"Content-Encoding": encoding}))
    with pytest.raises(TrustHTTPError):
        get(STATUS_URL, recorder)


def test_truncated_gzip_body_is_refused():
    recorder = Recorder(
        streamed(
            200, content=gzip.compress(b"hello" * 100)[:-10], headers={"Content-Encoding": "gzip"}
        )
    )
    with pytest.raises(TrustHTTPError):
        get(STATUS_URL, recorder)


def test_timeout_from_the_transport():
    recorder = Recorder(httpx.ReadTimeout("slow"))
    with pytest.raises(Timeout):
        get(STATUS_URL, recorder)
    assert len(recorder.requests) == 1  # no retry


@pytest.mark.parametrize("where", ["before the headers", "in the body"])
def test_total_deadline_while_a_single_read_blocks(where):
    release = threading.Event()

    def blocked_body():
        release.wait(30)  # one read that blocks far longer than the deadline
        yield b"late"

    def handler(request):
        if where == "before the headers":
            release.wait(30)
            return httpx.Response(200, content=iter([b"late"]))
        return httpx.Response(200, content=blocked_body())

    try:
        elapsed = timed_fetch(handler)
    finally:
        release.set()  # let the worker finish; its late result is dropped
        join_fetch_workers()
    assert elapsed < DEADLINE + SLACK


def test_total_deadline_with_spaced_chunks_and_the_worker_stops_reading():
    produced: list[bytes] = []

    def spaced_body():
        for _ in range(100):  # 5 s in all, far longer than the deadline
            time.sleep(0.05)
            produced.append(b"x")
            yield b"x"

    elapsed = timed_fetch(lambda request: httpx.Response(200, content=spaced_body()))
    join_fetch_workers()
    assert elapsed < DEADLINE + SLACK
    # The worker checks the deadline after each chunk, so it stops soon after it too.
    assert len(produced) < 100


def test_connection_error_is_a_trust_error_and_is_not_retried():
    recorder = Recorder(httpx.ConnectError("refused"))
    with pytest.raises(TrustHTTPError) as caught:
        get(STATUS_URL, recorder)
    assert not isinstance(caught.value, Timeout)
    assert "refused" not in str(caught.value)
    assert len(recorder.requests) == 1


@pytest.mark.parametrize("timeout", [0, -1, None])
def test_timeout_is_mandatory(timeout):
    recorder = Recorder(streamed(200, content=b"x"))
    with pytest.raises(ValueError):
        fetch("GET", STATUS_URL, max_bytes=10, timeout=timeout, transport=recorder.transport)
    assert recorder.requests == []


def test_post_sends_method_headers_and_content():
    recorder = Recorder(streamed(200, content=b"ok"))
    fetch(
        "POST",
        STATUS_URL,
        headers={"SOAPAction": "action"},
        content=b"<x/>",
        max_bytes=10,
        timeout=5,
        transport=recorder.transport,
    )
    (request,) = recorder.requests
    assert request.method == "POST"
    assert request.headers["SOAPAction"] == "action"
    assert request.headers["Accept-Encoding"] == "gzip"
    assert request.content == b"<x/>"


def test_without_a_mock_transport_the_suite_cannot_reach_the_network():
    with pytest.raises(NetworkDisabledError):
        fetch("GET", STATUS_URL + "?wsdl", max_bytes=10, timeout=1)


def test_socket_guard_blocks_connections_and_dns():
    with pytest.raises(NetworkDisabledError):
        socket.create_connection(("127.0.0.1", 9))
    with pytest.raises(NetworkDisabledError):
        socket.getaddrinfo("example.com", 443)
    with socket.socket() as sock, pytest.raises(NetworkDisabledError):
        sock.connect(("127.0.0.1", 9))


def test_httpx_and_httpcore_never_log_requests(caplog):
    assert logging.getLogger("httpx").level == logging.WARNING
    assert logging.getLogger("httpcore").level == logging.WARNING
    caplog.set_level(logging.DEBUG)  # the root logger would let INFO and DEBUG through
    sat = Recorder(streamed(200, b"ok"))
    fetch(
        "POST",
        STATUS_URL,
        content=b"x",
        max_bytes=100,
        timeout=5,
        transport=httpx.MockTransport(sat),
    )
    assert len(sat.requests) == 1
    library_records = [r for r in caplog.records if r.name.split(".")[0] in ("httpx", "httpcore")]
    assert library_records == []
