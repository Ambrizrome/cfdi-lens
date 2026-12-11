"""Server settings read from environment variables.

CFDI_DATA_DIR        folder with the CFDI XML files (required)
CFDI_OWN_RFC         RFC of the user's own company, used to tell issued from received invoices
CFDI_MAX_FILE_BYTES  per-file size cap (default 5 MB)
CFDI_MAX_FILES       cap on the number of XML files read (default 10,000)
CFDI_ENABLE_STATUS_CHECK  "1" or "true" lets check_cfdi_status query SAT (off by default:
                     the query sends the issuer RFC, receiver RFC, total and UUID to SAT)
CFDI_CACHE_DIR       folder for downloaded public data (the 69-B list copy in 69b/);
                     default ~/.cache/cfdi-lens; it may not resolve inside the project or
                     inside CFDI_DATA_DIR

A leading ~ in CFDI_DATA_DIR and CFDI_CACHE_DIR is expanded to the home folder before the
path is used or checked. An unknown ~user is left as written.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

DEFAULT_MAX_FILE_BYTES = 5 * 1024 * 1024
DEFAULT_MAX_FILES = 10_000


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    own_rfc: str | None
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES
    max_files: int = DEFAULT_MAX_FILES


def _positive_int(env: Mapping[str, str], name: str, default: int) -> int:
    raw = env.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise ValueError(f"{name} must be a positive integer, got {raw!r}") from None
    if value <= 0:
        raise ValueError(f"{name} must be a positive integer, got {raw!r}")
    return value


def status_check_enabled(env: Mapping[str, str] | None = None) -> bool:
    """True only if CFDI_ENABLE_STATUS_CHECK is "1" or "true" (case and spaces ignored).

    Read on every call, so the opt-in never depends on the cached invoice store.
    """
    env = os.environ if env is None else env
    return env.get("CFDI_ENABLE_STATUS_CHECK", "").strip().lower() in ("1", "true")


def _env_path(env: Mapping[str, str], name: str) -> Path | None:
    """The folder in env[name] with a leading ~ expanded, or None when it is not set.

    os.path.expanduser leaves an unknown ~user as written; Path.expanduser would raise.
    """
    raw = env.get(name, "").strip()
    return Path(os.path.expanduser(raw)) if raw else None


def cache_dir(env: Mapping[str, str] | None = None) -> Path:
    """CFDI_CACHE_DIR, or ~/.cache/cfdi-lens. Read on every call, like the status opt-in."""
    env = os.environ if env is None else env
    return _env_path(env, "CFDI_CACHE_DIR") or Path.home() / ".cache" / "cfdi-lens"


def data_dir_from_env(env: Mapping[str, str] | None = None) -> Path | None:
    """CFDI_DATA_DIR as the loader reads it, or None when it is not set."""
    env = os.environ if env is None else env
    return _env_path(env, "CFDI_DATA_DIR")


def project_root() -> Path | None:
    """The source checkout this package runs from (src/ layout next to pyproject.toml).

    None for an installed package (site-packages), which has no project folder.
    """
    package = Path(__file__).resolve().parent
    root = package.parent.parent
    if package.parent.name == "src" and (root / "pyproject.toml").is_file():
        return root
    return None


def settings_from_env(env: Mapping[str, str] | None = None) -> Settings:
    """Build Settings from environment variables (os.environ by default)."""
    env = os.environ if env is None else env
    data_dir = data_dir_from_env(env)
    if data_dir is None:
        raise ValueError("CFDI_DATA_DIR is not set")
    own_rfc = env.get("CFDI_OWN_RFC", "").strip().upper() or None
    return Settings(
        data_dir=data_dir,
        own_rfc=own_rfc,
        max_file_bytes=_positive_int(env, "CFDI_MAX_FILE_BYTES", DEFAULT_MAX_FILE_BYTES),
        max_files=_positive_int(env, "CFDI_MAX_FILES", DEFAULT_MAX_FILES),
    )
