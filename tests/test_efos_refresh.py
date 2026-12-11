"""The explicit refresh command of the 69-B list: MockTransport and tmp_path only, no network."""

import gzip
import hashlib
import json
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from cfdi_lens.limits import EFOS_DOWNLOAD_TIMEOUT_SECONDS
from cfdi_lens.messages import efos_refresh_message
from cfdi_lens.trust import efos, http_client
from cfdi_lens.trust.http_client import BadStatus, Timeout, TooLarge, TrustHTTPError

NOW = datetime(2026, 12, 9, 22, 0, 0, tzinfo=timezone.utc)
EXPECTED_URL = (
    "https://wu1agsprosta001.blob.core.windows.net/agsc-publicaciones/Datos_abiertos/"
    "Documents_AGAFF/Listado_completo_69-B.csv"
)


class FakeBlob:
    """MockTransport handler: records requests and answers with a streamed body."""

    def __init__(self, body: bytes = b"", status: int = 200, gzipped: bool = False):
        self.body, self.status, self.gzipped = body, status, gzipped
        self.error: Exception | None = None
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.error is not None:
            raise self.error
        body, headers = self.body, {"Content-Type": "text/csv"}
        if self.gzipped:
            body, headers["Content-Encoding"] = gzip.compress(body), "gzip"
        return httpx.Response(self.status, headers=headers, content=iter([body]))


@pytest.fixture
def lists(synthetic_dir, expected):
    def read(key: str) -> bytes:
        return (synthetic_dir / expected["efos"][key]["file"]).read_bytes()

    return read


def run_refresh(cache, blob: FakeBlob):
    return efos.refresh(cache, transport=httpx.MockTransport(blob), now=lambda: NOW)


def copy_files(cache) -> dict[str, bytes]:
    directory = cache / "69b"
    return (
        {p.name: p.read_bytes() for p in sorted(directory.iterdir())} if directory.exists() else {}
    )


def test_source_url_is_the_listado_completo_under_the_allowed_prefix():
    assert efos.SOURCE_URL == EXPECTED_URL


def test_refresh_downloads_once_and_writes_the_copy_and_meta(tmp_path, lists, expected):
    raw = lists("listado_completo")
    blob = FakeBlob(raw)
    result = run_refresh(tmp_path, blob)
    assert [(r.method, str(r.url)) for r in blob.requests] == [("GET", EXPECTED_URL)]
    files = copy_files(tmp_path)
    assert set(files) == {"listado_completo.csv", "meta.json"}  # no temporary files left
    assert files["listado_completo.csv"] == raw
    meta = json.loads(files["meta.json"])
    assert meta == {
        "downloaded_at": "2026-12-09T22:00:00+00:00",
        "source_url": EXPECTED_URL,
        "sha256": hashlib.sha256(raw).hexdigest(),
        "decoded_bytes": len(raw),
    }
    assert result.efos_list.loaded_rows == expected["efos"]["listado_completo"]["loaded_rows"]


def test_refresh_uses_the_download_limits(tmp_path, lists, monkeypatch):
    seen = {}

    def fake_fetch(method, url, **kwargs):
        seen.update(kwargs, method=method, url=url)
        return lists("listado_completo")

    monkeypatch.setattr(efos.http_client, "fetch", fake_fetch)
    efos.refresh(tmp_path, now=lambda: NOW)
    assert seen["max_bytes"] == efos.EFOS_CSV_MAX_DECODED_BYTES == 25_000_000
    assert seen["timeout"] == EFOS_DOWNLOAD_TIMEOUT_SECONDS
    assert (seen["method"], seen["url"]) == ("GET", EXPECTED_URL)


def test_gzip_download_is_stored_decoded(tmp_path, lists):
    raw = lists("listado_completo")
    run_refresh(tmp_path, FakeBlob(raw, gzipped=True))
    files = copy_files(tmp_path)
    assert files["listado_completo.csv"] == raw
    assert json.loads(files["meta.json"])["decoded_bytes"] == len(raw)


def test_refreshed_copy_is_what_the_tool_reads(tmp_path, lists, expected):
    run_refresh(tmp_path, FakeBlob(lists("listado_completo")))
    efos.reset_local_copy()
    copy = efos.load_local_copy(tmp_path)
    assert copy.downloaded_at == NOW
    rfc = expected["efos"]["scenarios"]["repeated"]
    assert len(copy.efos_list.lookup(rfc)) == 2
    efos.reset_local_copy()


@pytest.mark.parametrize(
    ("blob", "error"),
    [
        (FakeBlob(status=500), BadStatus),
        (FakeBlob(status=302), BadStatus),
        (FakeBlob(b"not a 69-B list"), efos.EfosListInvalid),
    ],
)
def test_failed_refresh_keeps_the_previous_copy(tmp_path, lists, blob, error):
    run_refresh(tmp_path, FakeBlob(lists("listado_completo")))
    before = copy_files(tmp_path)
    with pytest.raises(error):
        run_refresh(tmp_path, blob)
    assert copy_files(tmp_path) == before


def test_timeout_keeps_the_previous_copy_although_the_worker_finishes_later(
    tmp_path, lists, monkeypatch
):
    run_refresh(tmp_path, FakeBlob(lists("listado_completo")))
    directory = tmp_path / "69b"
    before = copy_files(tmp_path)
    mtimes = {path.name: path.stat().st_mtime_ns for path in directory.iterdir()}
    bodies: list[bytes] = []  # what the worker read, after fetch had given up

    def spy(*args):
        body = original(*args)
        bodies.append(body)
        return body

    original = http_client._request
    monkeypatch.setattr(http_client, "_request", spy)
    monkeypatch.setattr(efos, "EFOS_DOWNLOAD_TIMEOUT_SECONDS", 0.3)

    def late_end():
        yield lists("listado_completo")  # a valid list, read before the deadline
        time.sleep(1.0)  # but the stream only ends after it

    def handler(request):
        return httpx.Response(200, content=late_end())

    later = NOW + timedelta(hours=1)  # meta.json would change if this download were written
    with pytest.raises(Timeout):
        efos.refresh(tmp_path, transport=httpx.MockTransport(handler), now=lambda: later)
    for thread in threading.enumerate():
        if thread.name == http_client.WORKER_THREAD_NAME:
            thread.join(5)
    assert bodies == [lists("listado_completo")]  # the worker did finish reading
    assert copy_files(tmp_path) == before
    assert {path.name: path.stat().st_mtime_ns for path in directory.iterdir()} == mtimes


def test_altered_header_is_rejected_before_replacing_the_copy(tmp_path, lists):
    run_refresh(tmp_path, FakeBlob(lists("listado_completo")))
    before = copy_files(tmp_path)
    with pytest.raises(
        efos.EfosListInvalid, match="missing columns: .Situación del contribuyente."
    ):
        run_refresh(tmp_path, FakeBlob(lists("bad_header")))
    assert copy_files(tmp_path) == before


def test_download_over_the_decoded_cap_is_refused(tmp_path, lists, monkeypatch):
    monkeypatch.setattr(efos, "EFOS_CSV_MAX_DECODED_BYTES", 1000)
    with pytest.raises(TooLarge):
        run_refresh(tmp_path, FakeBlob(lists("listado_completo"), gzipped=True))
    assert not (tmp_path / "69b").exists()


@pytest.mark.parametrize(
    ("exception", "error"),
    [(httpx.ConnectError("boom"), TrustHTTPError), (httpx.ReadTimeout("slow"), Timeout)],
)
def test_network_errors_write_nothing_and_are_not_retried(tmp_path, exception, error):
    blob = FakeBlob()
    blob.error = exception
    with pytest.raises(error):
        run_refresh(tmp_path, blob)
    assert len(blob.requests) == 1
    assert not (tmp_path / "69b").exists()


def test_write_failure_removes_temporary_files_and_keeps_the_copy(tmp_path, lists, monkeypatch):
    run_refresh(tmp_path, FakeBlob(lists("listado_completo")))
    before = copy_files(tmp_path)

    def broken_replace(source, target):
        raise OSError("disk full")

    monkeypatch.setattr(efos.os, "replace", broken_replace)
    with pytest.raises(OSError):
        run_refresh(tmp_path, FakeBlob(lists("cutoff_unrecognized")))
    assert copy_files(tmp_path) == before


def test_main_refresh_prints_the_counts(tmp_path, lists, expected, monkeypatch, capsys):
    monkeypatch.setenv("CFDI_CACHE_DIR", str(tmp_path))
    blob = FakeBlob(lists("listado_completo"))
    assert efos.main(["refresh"], transport=httpx.MockTransport(blob)) == 0
    main = expected["efos"]["listado_completo"]
    out = capsys.readouterr().out
    assert out.strip() == efos_refresh_message(
        "efos_refresh_done",
        path=tmp_path / "69b",
        loaded_rows=main["loaded_rows"],
        discarded_rows=main["discarded_rows"],
        cutoff=main["cutoff_date"],
    )


def test_main_refresh_without_a_cutoff_date(tmp_path, lists, expected, monkeypatch, capsys):
    monkeypatch.setenv("CFDI_CACHE_DIR", str(tmp_path))
    blob = FakeBlob(lists("cutoff_unrecognized"))
    assert efos.main(["refresh"], transport=httpx.MockTransport(blob)) == 0
    assert capsys.readouterr().out.strip() == efos_refresh_message(
        "efos_refresh_done_no_cutoff",
        path=tmp_path / "69b",
        loaded_rows=expected["efos"]["cutoff_unrecognized"]["loaded_rows"],
        discarded_rows=0,
    )


@pytest.mark.parametrize(
    ("blob_error", "status", "code"),
    [
        (httpx.ConnectError("boom https://x"), 200, "efos_refresh_failed"),
        (httpx.ReadTimeout("slow"), 200, "efos_refresh_timeout"),
        (None, 500, "efos_refresh_failed"),
    ],
)
def test_main_failures_print_a_fixed_message(
    tmp_path, monkeypatch, capsys, blob_error, status, code
):
    monkeypatch.setenv("CFDI_CACHE_DIR", str(tmp_path))
    blob = FakeBlob(status=status)
    blob.error = blob_error
    assert efos.main(["refresh"], transport=httpx.MockTransport(blob)) == 1
    captured = capsys.readouterr()
    assert captured.err.strip() == efos_refresh_message(code)
    for leaked in ("boom", "https://", "slow"):
        assert leaked not in captured.err


def test_main_too_large_and_invalid_messages(tmp_path, lists, monkeypatch, capsys):
    monkeypatch.setenv("CFDI_CACHE_DIR", str(tmp_path))
    blob = FakeBlob(lists("bad_header"))
    assert efos.main(["refresh"], transport=httpx.MockTransport(blob)) == 1
    err = capsys.readouterr().err
    assert err.startswith(efos_refresh_message("efos_refresh_invalid", detail="")[:60])
    assert "'Situación del contribuyente'" in err  # missing column, from our own table
    assert "Situacion del contribuyente" not in err  # cell text from the file is never shown
    assert "unexpected cells: 1 " in err
    monkeypatch.setattr(efos, "EFOS_CSV_MAX_DECODED_BYTES", 10)
    assert efos.main(["refresh"], transport=httpx.MockTransport(blob)) == 1
    assert capsys.readouterr().err.strip() == efos_refresh_message(
        "efos_refresh_too_large", max_bytes=10
    )


def test_main_write_failure_message(tmp_path, lists, monkeypatch, capsys):
    monkeypatch.setenv("CFDI_CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(efos.os, "replace", lambda source, target: (_ for _ in ()).throw(OSError()))
    blob = FakeBlob(lists("listado_completo"))
    assert efos.main(["refresh"], transport=httpx.MockTransport(blob)) == 1
    assert capsys.readouterr().err.strip() == efos_refresh_message("efos_refresh_write_failed")


@pytest.mark.parametrize("argv", [[], ["update"], ["refresh", "now"]])
def test_main_usage(argv, capsys):
    assert efos.main(argv) == 2
    assert capsys.readouterr().err.strip() == efos_refresh_message("efos_refresh_usage")


def test_module_runs_as_a_command_and_shows_usage_without_arguments():
    """python -m cfdi_lens.trust.efos with no subcommand only prints the usage (no network)."""
    done = subprocess.run(
        [sys.executable, "-m", "cfdi_lens.trust.efos"],
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 2
    assert done.stderr.strip() == efos_refresh_message("efos_refresh_usage")
