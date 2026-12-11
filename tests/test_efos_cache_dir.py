"""The 69-B copy folder must resolve outside the project and outside CFDI_DATA_DIR. No network."""

import os

import httpx
import pytest
from conftest import REPO_ROOT, call_tool

from cfdi_lens.config import project_root
from cfdi_lens.messages import tool_message
from cfdi_lens.trust import efos

NEVER_CREATED = REPO_ROOT / "cache-dir-test-never-created"


class Blob:
    """MockTransport handler that records requests and serves the synthetic list."""

    def __init__(self, body: bytes = b""):
        self.body = body
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return httpx.Response(200, content=iter([self.body]))


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    path = tmp_path / "facturas"
    path.mkdir()
    monkeypatch.setenv("CFDI_DATA_DIR", str(path))
    return path


@pytest.fixture
def synthetic_list(synthetic_dir, expected) -> bytes:
    return (synthetic_dir / expected["efos"]["listado_completo"]["file"]).read_bytes()


def forbidden_cache_dir(kind: str, tmp_path, data_dir):
    if kind == "project_root":
        return REPO_ROOT
    if kind == "inside_project":
        return NEVER_CREATED
    if kind == "data_dir":
        return data_dir
    if kind == "inside_data_dir":
        return data_dir / "cache"
    if kind == "symlink_to_project":
        link = tmp_path / "link-project"
        link.symlink_to(REPO_ROOT / "data", target_is_directory=True)
        return link / "cache"
    if kind == "symlink_to_data_dir":
        link = tmp_path / "link-data"
        link.symlink_to(data_dir, target_is_directory=True)
        return link
    if kind == "copy_folder_symlink_into_data_dir":
        cache = tmp_path / "cache"
        cache.mkdir()
        (data_dir / "x").mkdir()
        (cache / "69b").symlink_to(data_dir / "x", target_is_directory=True)
        return cache
    raise AssertionError(kind)


FORBIDDEN = [
    "project_root",
    "inside_project",
    "data_dir",
    "inside_data_dir",
    "symlink_to_project",
    "symlink_to_data_dir",
    "copy_folder_symlink_into_data_dir",
]


def test_project_root_is_this_source_checkout():
    assert project_root() == REPO_ROOT


@pytest.mark.parametrize("kind", FORBIDDEN)
def test_refresh_refuses_before_downloading_or_writing(tmp_path, data_dir, kind, synthetic_list):
    cache = forbidden_cache_dir(kind, tmp_path, data_dir)
    before = sorted(os.listdir(data_dir))
    blob = Blob(synthetic_list)
    with pytest.raises(efos.CacheDirNotAllowed):
        efos.refresh(cache, transport=httpx.MockTransport(blob))
    assert blob.requests == []
    assert not NEVER_CREATED.exists()
    assert not (REPO_ROOT / "69b").exists()
    assert sorted(os.listdir(data_dir)) == before


@pytest.mark.parametrize("kind", FORBIDDEN)
def test_loading_the_copy_refuses_the_same_folders(tmp_path, data_dir, kind):
    cache = forbidden_cache_dir(kind, tmp_path, data_dir)
    with pytest.raises(efos.CacheDirNotAllowed):
        efos.load_local_copy(cache)


async def test_tool_returns_a_fixed_error(tmp_path, data_dir, monkeypatch):
    monkeypatch.setenv("CFDI_CACHE_DIR", str(data_dir / "cache"))
    result = await call_tool("check_efos", {"rfc": "WWW010101WWW"})
    assert result.is_error is True
    message = result.content[0].text
    assert message.endswith(tool_message("efos_cache_dir_not_allowed"))
    assert str(tmp_path) not in message


def test_refresh_command_prints_the_fixed_message(tmp_path, data_dir, monkeypatch, capsys):
    monkeypatch.setenv("CFDI_CACHE_DIR", str(NEVER_CREATED))
    blob = Blob()
    assert efos.main(["refresh"], transport=httpx.MockTransport(blob)) == 1
    assert capsys.readouterr().err.strip() == tool_message("efos_cache_dir_not_allowed")
    assert blob.requests == []
    assert not NEVER_CREATED.exists()


def test_a_sibling_folder_with_the_same_name_prefix_is_allowed(tmp_path, data_dir, synthetic_list):
    cache = tmp_path / "facturas-cache"  # starts like CFDI_DATA_DIR but is not inside it
    efos.refresh(cache, transport=httpx.MockTransport(Blob(synthetic_list)))
    assert (cache / "69b" / "listado_completo.csv").read_bytes() == synthetic_list


def test_without_cfdi_data_dir_only_the_project_is_refused(tmp_path, monkeypatch, synthetic_list):
    monkeypatch.delenv("CFDI_DATA_DIR", raising=False)
    efos.refresh(tmp_path, transport=httpx.MockTransport(Blob(synthetic_list)))
    assert (tmp_path / "69b" / "listado_completo.csv").is_file()
    with pytest.raises(efos.CacheDirNotAllowed):
        efos.refresh(NEVER_CREATED, transport=httpx.MockTransport(Blob(synthetic_list)))


@pytest.mark.parametrize("inside", ["data_dir", "project"])
def test_tilde_paths_are_expanded_before_the_folder_rule(
    tmp_path, monkeypatch, synthetic_list, capsys, inside
):
    """CFDI_DATA_DIR and CFDI_CACHE_DIR with ~ are checked after expansion (refresh command)."""
    home = REPO_ROOT if inside == "project" else tmp_path
    (tmp_path / "facturas").mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    if inside == "project":
        monkeypatch.setenv("CFDI_DATA_DIR", str(tmp_path / "facturas"))
        monkeypatch.setenv("CFDI_CACHE_DIR", "~/" + NEVER_CREATED.name)
    else:
        monkeypatch.setenv("CFDI_DATA_DIR", "~/facturas")
        monkeypatch.setenv("CFDI_CACHE_DIR", "~/facturas/cache")
    blob = Blob(synthetic_list)
    assert efos.main(["refresh"], transport=httpx.MockTransport(blob)) == 1
    assert capsys.readouterr().err.strip() == tool_message("efos_cache_dir_not_allowed")
    assert blob.requests == []
    assert os.listdir(tmp_path / "facturas") == []
    assert not NEVER_CREATED.exists()
    assert not any(path.name.startswith("~") for path in tmp_path.iterdir())


def test_message_names_the_variables_but_no_path():
    text = tool_message("efos_cache_dir_not_allowed")
    assert "CFDI_CACHE_DIR" in text and "CFDI_DATA_DIR" in text
    assert "datos reales de contribuyentes" in text
    assert "/" not in text.replace("~/.cache/cfdi-lens", "")
