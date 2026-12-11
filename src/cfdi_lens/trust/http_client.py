"""The single HTTP client of the server (PLAN.md sections 7 and 8).

Every request goes through fetch(), which enforces ALLOWED_HOSTS: HTTPS only, the exact host
(case-insensitive, never by suffix), the default port, no credentials, and a path that stays
under the host's prefix. It never follows redirects (any 3xx is an error), never retries,
needs a timeout, and caps the decoded (decompressed) body while streaming, so a small gzip
body that expands past max_bytes is cut as soon as it passes the cap.

The total deadline is kept by a worker thread: the request runs in a daemon thread and the
caller waits for its result for the time left. At the deadline fetch raises Timeout and the
worker's result, if it comes later, is dropped. The worker is not stopped: it ends when it
reads the next body chunk after the deadline, when an httpx per-operation timeout ends it, or
when the request finishes. It only reads; it never writes files or caches.

Error messages are fixed English text. They never include the response body, the URL or
the text of the underlying exception. The httpx and httpcore loggers are set to WARNING, so
requests are never written to the server's log output.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
import zlib
from collections.abc import Mapping

import httpx

from cfdi_lens.trust.hosts import ALLOWED_HOSTS

# httpx logs every request at INFO ("HTTP Request: POST <url> ..."), httpcore at DEBUG.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

# Name of the worker threads that run the requests (tests use it to wait for them).
WORKER_THREAD_NAME = "cfdi-lens-fetch"

_CONNECTION_FAILED = "the connection failed"
_UNSUPPORTED_ENCODING = "the response uses an unsupported content encoding"
_INVALID_COMPRESSED_BODY = "the compressed response body is invalid or incomplete"


class TrustHTTPError(Exception):
    """A request was refused or failed. The message is always one of the fixed texts."""

    default_message = "the request failed"

    def __init__(self, message: str | None = None) -> None:
        super().__init__(message or self.default_message)


class HostNotAllowed(TrustHTTPError):
    default_message = "the URL is not allowed (scheme, host, port or path)"


class Timeout(TrustHTTPError):
    default_message = "the request timed out"


class TooLarge(TrustHTTPError):
    default_message = "the decoded response body is larger than the allowed size"


class BadStatus(TrustHTTPError):
    default_message = "the server answered with a status other than 2xx"

    def __init__(self, status_code: int) -> None:
        super().__init__()
        self.status_code = status_code


def _path_allowed(path: str, prefix: str) -> bool:
    """The path must stay under the prefix, with no "." or ".." segment."""
    if any(segment in (".", "..") for segment in path.split("/")):
        return False
    if prefix.endswith("/"):
        return path.startswith(prefix)
    return path == prefix or path.startswith(prefix + "/")


def check_url(url: str) -> httpx.URL:
    """Return the parsed URL if ALLOWED_HOSTS permits it; raise HostNotAllowed otherwise."""
    try:
        parsed = httpx.URL(url)
    except httpx.InvalidURL:
        raise HostNotAllowed() from None
    if parsed.scheme != "https" or parsed.userinfo or parsed.port not in (None, 443):
        raise HostNotAllowed()
    prefix = ALLOWED_HOSTS.get(parsed.host.lower())
    if prefix is None or not _path_allowed(parsed.path, prefix):
        raise HostNotAllowed()
    return parsed


def _read_body(response: httpx.Response, max_bytes: int, deadline: float) -> bytes:
    """Read the raw stream, decode gzip ourselves and stop as soon as max_bytes is passed."""
    encoding = response.headers.get("Content-Encoding", "").strip().lower()
    if encoding in ("", "identity"):
        decoder = None
    elif encoding == "gzip":
        decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
    else:
        raise TrustHTTPError(_UNSUPPORTED_ENCODING)

    body = bytearray()
    for raw in response.iter_raw():
        if time.monotonic() > deadline:
            raise Timeout()
        if decoder is None:
            body += raw
            if len(body) > max_bytes:
                raise TooLarge()
            continue
        data = raw
        while data:
            try:
                # max_length is at least 1 here, so zlib never decodes without a bound.
                body += decoder.decompress(data, max_bytes + 1 - len(body))
            except zlib.error:
                raise TrustHTTPError(_INVALID_COMPRESSED_BODY) from None
            if len(body) > max_bytes:
                raise TooLarge()
            data = decoder.unconsumed_tail
    if decoder is not None and (not decoder.eof or decoder.unused_data):
        raise TrustHTTPError(_INVALID_COMPRESSED_BODY)
    return bytes(body)


def _request(
    method: str,
    target: httpx.URL,
    headers: dict[str, str],
    content: bytes | None,
    max_bytes: int,
    timeout: float,
    transport: httpx.BaseTransport | None,
    deadline: float,
) -> bytes:
    """The request itself, run in the worker thread; the client is closed on every path."""
    client = httpx.Client(
        transport=transport or httpx.HTTPTransport(retries=0),
        timeout=timeout,
        follow_redirects=False,
        trust_env=False,  # never route through a proxy from the environment
    )
    try:
        with client, client.stream(method, target, headers=headers, content=content) as r:
            if not 200 <= r.status_code < 300:
                raise BadStatus(r.status_code)
            return _read_body(r, max_bytes, deadline)
    except httpx.TimeoutException:
        raise Timeout() from None
    except httpx.HTTPError:
        raise TrustHTTPError(_CONNECTION_FAILED) from None


def fetch(
    method: str,
    url: str,
    *,
    headers: Mapping[str, str] | None = None,
    content: bytes | None = None,
    max_bytes: int,
    timeout: float,
    transport: httpx.BaseTransport | None = None,
) -> bytes:
    """Send one request to an allowed URL and return the decoded body (at most max_bytes).

    timeout (seconds) applies to each network operation and is the total deadline of the
    request: the request runs in a daemon worker thread, and fetch raises Timeout when the
    deadline passes even if a single read is still blocked; a later result is dropped.
    transport exists so tests can inject httpx.MockTransport; by default a real transport with
    no retries is used. Raises TrustHTTPError (HostNotAllowed, Timeout, TooLarge, BadStatus).
    """
    if not timeout or timeout <= 0:
        raise ValueError("timeout must be a positive number of seconds")
    if max_bytes <= 0:
        raise ValueError("max_bytes must be positive")
    target = check_url(url)
    request_headers = {"Accept-Encoding": "gzip", **(headers or {})}
    deadline = time.monotonic() + timeout
    outcome: queue.SimpleQueue[tuple[bool, object]] = queue.SimpleQueue()

    def work() -> None:
        try:
            body = _request(
                method, target, request_headers, content, max_bytes, timeout, transport, deadline
            )
        except BaseException as error:  # noqa: BLE001 - the caller raises it
            outcome.put((False, error))
        else:
            outcome.put((True, body))

    threading.Thread(target=work, name=WORKER_THREAD_NAME, daemon=True).start()
    try:
        succeeded, value = outcome.get(timeout=max(deadline - time.monotonic(), 0))
    except queue.Empty:
        raise Timeout() from None
    if not succeeded:
        raise value
    return value
