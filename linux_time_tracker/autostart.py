"""Start the tracker when you log in, via an XDG autostart entry."""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path
from typing import Optional

from . import paths

FILENAME = "linux-time-tracker.desktop"


def autostart_file() -> Path:
    return paths.config_dir() / "autostart" / FILENAME


def tracker_command() -> list[str]:
    launcher = os.environ.get("LINUX_TIME_TRACKER_LAUNCHER")
    if launcher and os.access(launcher, os.X_OK):
        return [launcher, "daemon"]
    exe = shutil.which("linux-time-tracker")
    if exe:
        return [exe, "daemon"]
    return [sys.executable, "-m", "linux_time_tracker", "daemon"]


def _exec_line(argv: list[str]) -> str:
    # Desktop Entry Exec values quote arguments with double quotes.
    def q(arg: str) -> str:
        if all(c.isalnum() or c in "/._-+=:@" for c in arg):
            return arg
        return '"' + arg.replace("\\", "\\\\").replace('"', '\\"').replace("$", "\\$").replace("`", "\\`") + '"'

    return " ".join(q(a) for a in argv)


def desktop_entry(argv: Optional[list[str]] = None) -> str:
    argv = argv or tracker_command()
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=Linux Time Tracker (background)\n"
        "Comment=Records how long each application has focus\n"
        f"Exec={_exec_line(argv)}\n"
        "Icon=io.github.sedki7.LinuxTimeTracker\n"
        "NoDisplay=true\n"
        "X-GNOME-Autostart-enabled=true\n"
        "X-GNOME-Autostart-Delay=5\n"
    )


def is_enabled() -> bool:
    path = autostart_file()
    if not path.exists():
        return False
    return "X-GNOME-Autostart-enabled=false" not in path.read_text(errors="replace")


def enable(argv: Optional[list[str]] = None) -> Path:
    path = autostart_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(desktop_entry(argv))
    return path


def disable() -> None:
    try:
        autostart_file().unlink()
    except FileNotFoundError:
        pass


__all__ = ["autostart_file", "desktop_entry", "disable", "enable", "is_enabled"]
