"""The single HTTP client of the server (PLAN.md sections 7 and 8).

Every request goes through fetch(), which enforces ALLOWED_HOSTS: HTTPS only, the exact host
(case-insensitive, never by suffix), the default port, no credentials, and a path that stays
under the host's prefix. It never follows redirects (any 3xx is an error), never retries,
needs a timeout, and caps the decoded (decompressed) body while streaming, so a small gzip
body that expands past max_bytes is cut as soon as it passes the cap.

Error messages are fixed English text. They never include the response body, the URL or
the text of the underlying exception. The httpx and httpcore loggers are set to WARNING, so
requests are never written to the server's log output.
"""

from __future__ import annotations

import logging
import time
import zlib
from collections.abc import Mapping

import httpx

from cfdi_mcp.trust.hosts import ALLOWED_HOSTS

# httpx logs every request at INFO ("HTTP Request: POST <url> ..."), httpcore at DEBUG.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

# Clock for the total deadline; a module attribute so tests can replace it.
_monotonic = time.monotonic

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
        if _monotonic() > deadline:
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

    timeout (seconds) applies to each network operation and to the whole request. transport
    exists so tests can inject httpx.MockTransport; by default a real transport with no
    retries is used. Raises TrustHTTPError (HostNotAllowed, Timeout, TooLarge, BadStatus).
    """
    if not timeout or timeout <= 0:
        raise ValueError("timeout must be a positive number of seconds")
    if max_bytes <= 0:
        raise ValueError("max_bytes must be positive")
    target = check_url(url)
    request_headers = {"Accept-Encoding": "gzip", **(headers or {})}
    deadline = _monotonic() + timeout
    client = httpx.Client(
        transport=transport or httpx.HTTPTransport(retries=0),
        timeout=timeout,
        follow_redirects=False,
        trust_env=False,  # never route through a proxy from the environment
    )
    try:
        with client, client.stream(method, target, headers=request_headers, content=content) as r:
            if not 200 <= r.status_code < 300:
                raise BadStatus(r.status_code)
            return _read_body(r, max_bytes, deadline)
    except httpx.TimeoutException:
        raise Timeout() from None
    except httpx.HTTPError:
        raise TrustHTTPError(_CONNECTION_FAILED) from None
