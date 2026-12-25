"""Where the tracker keeps its files (XDG base directories)."""

import os
from pathlib import Path


def _xdg(var: str, default: str) -> Path:
    value = os.environ.get(var)
    return Path(value) if value else Path.home() / default


def data_dir() -> Path:
    return _xdg("XDG_DATA_HOME", ".local/share") / "linux-time-tracker"


def config_dir() -> Path:
    return _xdg("XDG_CONFIG_HOME", ".config")


def default_db_path() -> Path:
    return data_dir() / "usage.db"


def runtime_dir() -> Path:
    value = os.environ.get("XDG_RUNTIME_DIR")
    return Path(value) if value else data_dir()


def lock_path() -> Path:
    return runtime_dir() / "linux-time-tracker.lock"
