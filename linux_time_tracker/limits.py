"""Daily time limits per app, and the reminders the tracker sends for them."""

from __future__ import annotations

import re
import shutil
import subprocess
from dataclasses import dataclass
from typing import Optional

from .report import format_duration

WARN_BEFORE = 5 * 60  # remind this long before the limit
REPEAT_EVERY = 10 * 60  # while over the limit and still using the app


def parse_duration(text: str) -> int:
    """'1h30m', '1h 30m', '45m', '90' (minutes), '2h' -> seconds."""
    text = text.strip().lower().replace(" ", "")
    if re.fullmatch(r"\d+", text):
        return int(text) * 60
    m = re.fullmatch(r"(?:(\d+)h)?(?:(\d+)m(?:in)?)?", text)
    if not m or not (m.group(1) or m.group(2)):
        raise ValueError(f"can't read {text!r} as a duration; try 1h30m or 45m")
    return int(m.group(1) or 0) * 3600 + int(m.group(2) or 0) * 60


@dataclass(frozen=True)
class Reminder:
    stage: str  # "warn", "reached" or "over"
    title: str
    body: str


def next_reminder(app_name: str, used: float, limit: float, last_stage: Optional[str],
                  last_sent: float, now: float) -> Optional[Reminder]:
    """What to tell the user now, given what was already sent today."""
    if limit <= 0:
        return None
    nice_limit = format_duration(limit)
    if used >= limit:
        if last_stage not in ("reached", "over"):
            return Reminder("reached", f"{app_name}: daily limit reached",
                            f"You've used {app_name} for {nice_limit} today, your daily limit.")
        if now - last_sent >= REPEAT_EVERY:
            over = format_duration(used - limit)
            return Reminder("over", f"{app_name}: over your limit",
                            f"You're {over} over your {nice_limit} limit for today.")
        return None
    if limit > 2 * WARN_BEFORE and used >= limit - WARN_BEFORE and last_stage is None:
        left = format_duration(limit - used)
        return Reminder("warn", f"{app_name}: {left} left today",
                        f"You're close to your {nice_limit} daily limit.")
    return None


def notify(title: str, body: str, urgent: bool = False) -> bool:
    """Show a desktop notification. Returns False if no notification service answered."""
    icon = "io.github.sedki7.LinuxTimeTracker"
    if shutil.which("notify-send"):
        cmd = ["notify-send", "--app-name=Time Tracker", f"--icon={icon}",
               f"--urgency={'critical' if urgent else 'normal'}", title, body]
    elif shutil.which("gdbus"):
        cmd = ["gdbus", "call", "--session", "--dest", "org.freedesktop.Notifications",
               "--object-path", "/org/freedesktop/Notifications",
               "--method", "org.freedesktop.Notifications.Notify",
               "Time Tracker", "0", icon, title, body, "[]",
               f"{{'urgency': <byte {2 if urgent else 1}>}}", "10000"]
    else:
        return False
    try:
        return subprocess.run(cmd, capture_output=True, timeout=5).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False
