"""Settings from environment variables."""

import os
from pathlib import Path

import pytest

from cfdi_lens.config import (
    DEFAULT_MAX_FILE_BYTES,
    DEFAULT_MAX_FILES,
    cache_dir,
    data_dir_from_env,
    settings_from_env,
    status_check_enabled,
)


def test_defaults():
    settings = settings_from_env({"CFDI_DATA_DIR": "data/synthetic"})
    assert settings.data_dir == Path("data/synthetic")
    assert settings.own_rfc is None
    assert settings.max_file_bytes == DEFAULT_MAX_FILE_BYTES == 5 * 1024 * 1024
    assert settings.max_files == DEFAULT_MAX_FILES == 10_000


def test_all_values():
    settings = settings_from_env(
        {
            "CFDI_DATA_DIR": "/tmp/x",
            "CFDI_OWN_RFC": " eku9003173c9 ",
            "CFDI_MAX_FILE_BYTES": "1024",
            "CFDI_MAX_FILES": "3",
        }
    )
    assert settings.own_rfc == "EKU9003173C9"
    assert settings.max_file_bytes == 1024
    assert settings.max_files == 3


def test_data_dir_is_required():
    with pytest.raises(ValueError, match="CFDI_DATA_DIR"):
        settings_from_env({})


@pytest.mark.parametrize("value", ["0", "-1", "abc"])
def test_limits_must_be_positive_integers(value):
    with pytest.raises(ValueError, match="CFDI_MAX_FILES"):
        settings_from_env({"CFDI_DATA_DIR": "d", "CFDI_MAX_FILES": value})


@pytest.mark.parametrize(("value", "enabled"), [("1", True), ("true", True), (" TRUE ", True)])
def test_status_check_enabled_values(value, enabled):
    assert status_check_enabled({"CFDI_ENABLE_STATUS_CHECK": value}) is enabled


@pytest.mark.parametrize("value", ["", "0", "false", "yes", "on", "2"])
def test_status_check_is_off_unless_explicitly_enabled(value):
    assert status_check_enabled({"CFDI_ENABLE_STATUS_CHECK": value}) is False
    assert status_check_enabled({}) is False


def test_cache_dir_defaults_to_the_user_cache_outside_the_repository():
    assert cache_dir({}) == Path.home() / ".cache" / "cfdi-lens"
    assert cache_dir({"CFDI_CACHE_DIR": "   "}) == Path.home() / ".cache" / "cfdi-lens"


def test_cache_dir_from_the_environment():
    assert cache_dir({"CFDI_CACHE_DIR": " /tmp/cfdi-cache "}) == Path("/tmp/cfdi-cache")
    assert cache_dir({"CFDI_CACHE_DIR": "~/x"}) == Path.home() / "x"


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A temporary home folder for ~ (HOME on POSIX, USERPROFILE on Windows)."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    return tmp_path


def test_tilde_is_expanded_in_cfdi_data_dir_and_cfdi_cache_dir(home):
    env = {"CFDI_DATA_DIR": " ~/facturas ", "CFDI_CACHE_DIR": "~/cache"}
    assert data_dir_from_env(env) == home / "facturas"
    assert settings_from_env(env).data_dir == home / "facturas"
    assert cache_dir(env) == home / "cache"


@pytest.mark.skipif(os.name == "nt", reason="Windows guesses a folder for any ~user")
def test_an_unknown_tilde_user_is_left_as_written():
    env = {"CFDI_DATA_DIR": "~no-such-user-7731/x", "CFDI_CACHE_DIR": "~no-such-user-7731/y"}
    assert data_dir_from_env(env) == Path("~no-such-user-7731/x")
    assert settings_from_env(env).data_dir == Path("~no-such-user-7731/x")
    assert cache_dir(env) == Path("~no-such-user-7731/y")


def test_data_dir_from_env_reads_cfdi_data_dir_as_the_loader_does():
    assert data_dir_from_env({"CFDI_DATA_DIR": " data/synthetic "}) == Path("data/synthetic")
    assert data_dir_from_env({"CFDI_DATA_DIR": "  "}) is None
    assert data_dir_from_env({}) is None
