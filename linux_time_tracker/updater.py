"""Check for and install new versions from the git clone you installed from.

``install.sh`` remembers the folder it ran from. When that folder is a git
clone, the app can fetch from GitHub, see whether new commits are waiting,
and on your click run ``git pull`` and ``install.sh --update``. It uses your
own git sign-in, never asks for a password (it fails instead), and won't
touch a clone with uncommitted changes.
"""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from . import paths

FETCH_TIMEOUT = 45
INSTALL_TIMEOUT = 300


def source_file() -> Path:
    return paths.data_dir() / "source"


def source_dir() -> Optional[Path]:
    """The clone install.sh ran from, if it's still there and is a git clone."""
    env = os.environ.get("LINUX_TIME_TRACKER_SOURCE")
    candidate = Path(env) if env else None
    if candidate is None:
        try:
            candidate = Path(source_file().read_text().strip())
        except OSError:
            return None
    if (candidate / ".git").exists() and (candidate / "install.sh").is_file():
        return candidate
    return None


def _git(src: Path, *args: str, timeout: float = 20) -> subprocess.CompletedProcess:
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_ASKPASS="true", SSH_ASKPASS="true",
               GIT_SSH_COMMAND=os.environ.get("GIT_SSH_COMMAND", "ssh -o BatchMode=yes"))
    return subprocess.run(["git", "-C", str(src), *args], capture_output=True, text=True,
                          timeout=timeout, env=env)


@dataclass
class UpdateInfo:
    available: bool = False
    behind: int = 0
    changes: list[str] = field(default_factory=list)  # newest first
    error: Optional[str] = None


def check(src: Optional[Path] = None) -> UpdateInfo:
    src = src or source_dir()
    if src is None:
        return UpdateInfo(error="This copy wasn't installed from a git clone, so it can't update itself.")
    try:
        fetched = _git(src, "fetch", "--quiet", timeout=FETCH_TIMEOUT)
        if fetched.returncode != 0:
            return UpdateInfo(error="Couldn't reach GitHub to check for updates.")
        count = _git(src, "rev-list", "--count", "HEAD..@{u}")
        if count.returncode != 0:
            return UpdateInfo(error="The clone isn't following a branch on GitHub.")
        behind = int(count.stdout.strip() or 0)
        changes = []
        if behind:
            log = _git(src, "log", "--format=%s", "-n", "5", "HEAD..@{u}")
            changes = [line for line in log.stdout.splitlines() if line.strip()]
        return UpdateInfo(available=behind > 0, behind=behind, changes=changes)
    except (OSError, subprocess.SubprocessError, ValueError):
        return UpdateInfo(error="Couldn't check for updates.")


def apply(src: Optional[Path] = None) -> tuple[bool, str]:
    """Pull the new version and reinstall it. Returns (ok, message)."""
    src = src or source_dir()
    if src is None:
        return False, "This copy wasn't installed from a git clone, so it can't update itself."
    try:
        status = _git(src, "status", "--porcelain", "--untracked-files=no")
        if status.stdout.strip():
            return False, (f"The folder {src} has changes of your own, so I didn't update it. "
                           "Commit or undo them, then try again.")
        pulled = _git(src, "pull", "--ff-only", "--quiet", timeout=FETCH_TIMEOUT)
        if pulled.returncode != 0:
            return False, "git pull didn't finish. Run it in the folder to see why: " + str(src)
        done = subprocess.run(["bash", str(src / "install.sh"), "--update"], cwd=str(src),
                              capture_output=True, text=True, timeout=INSTALL_TIMEOUT)
        if done.returncode != 0:
            tail = (done.stdout + done.stderr).strip().splitlines()[-3:]
            return False, "The installer stopped: " + " ".join(tail)
        return True, "Updated to the latest version."
    except (OSError, subprocess.SubprocessError):
        return False, "The update didn't finish."
