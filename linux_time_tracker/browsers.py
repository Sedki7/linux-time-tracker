"""Which website is open in the focused browser.

Browsers don't let other programs see their tabs, so a small extension (in
``browser-extension/``) tells us. It talks to ``linux-time-tracker
native-host``, a process the browser starts itself through native messaging.
The host writes one small state file per browser; the tracker reads it when
that browser has focus. Only the site's host name is kept, never the full
address, and private (incognito) windows are not reported.
"""

from __future__ import annotations

import json
import os
import re
import struct
import sys
import time
from pathlib import Path
from typing import BinaryIO, Optional

from . import paths

HOST_NAME = "io.github.sedki7.linux_time_tracker"
FIREFOX_EXTENSION_ID = "linux-time-tracker@sedki7.github.io"
CHROME_EXTENSION_ID = "ojjgdcddighkibibabingemmlcjiiapa"

# (key, display name, words that identify the browser in an app id or name).
# Order matters: more specific names first.
BROWSERS = [
    ("firefox", "Firefox", ("firefox", "librewolf", "floorp", "waterfox", "zen")),
    ("edge", "Microsoft Edge", ("microsoft-edge", "msedge", "edge")),
    ("brave", "Brave", ("brave",)),
    ("opera", "Opera", ("opera",)),
    ("vivaldi", "Vivaldi", ("vivaldi",)),
    ("chromium", "Chromium", ("chromium",)),
    ("chrome", "Google Chrome", ("google-chrome", "chrome")),
]
BROWSER_KEYS = {key for key, _, _ in BROWSERS}
STALE_AFTER = 15 * 60  # ignore a state file nobody has refreshed for this long

_HOST_RE = re.compile(r"^(?=.{1,253}$)[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*$")


def browser_key_for_app(app_id: str, app_name: str = "") -> Optional[str]:
    """'firefox_firefox.desktop' -> 'firefox'; None if it isn't a known browser."""
    text = f"{app_id} {app_name}".lower()
    for key, _, words in BROWSERS:
        if any(w in text for w in words):
            return key
    return None


def browser_key_for_name(name: str) -> Optional[str]:
    """Browser name reported by the extension ('Google Chrome', 'Firefox') -> key."""
    return browser_key_for_app(name.replace(" ", "-"), name)


def display_name(key: str) -> str:
    for k, name, _ in BROWSERS:
        if k == key:
            return name
    return key.title()


def clean_site(value: object) -> Optional[str]:
    """Accept only a plain host name; drop 'www.'."""
    if not isinstance(value, str):
        return None
    host = value.strip().lower().rstrip(".")
    if host.startswith("www."):
        host = host[4:]
    return host if _HOST_RE.match(host) else None


def state_dir() -> Path:
    return paths.runtime_dir() / "linux-time-tracker-browsers"


def write_state(key: str, site: Optional[str], focused: bool, now: Optional[float] = None,
                directory: Optional[Path] = None) -> Path:
    directory = directory or state_dir()
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{key}.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"site": site, "focused": bool(focused),
                               "updated": time.time() if now is None else now}))
    os.replace(tmp, path)
    return path


def read_states(now: Optional[float] = None, directory: Optional[Path] = None) -> dict[str, dict]:
    directory = directory or state_dir()
    now = time.time() if now is None else now
    out = {}
    if not directory.is_dir():
        return out
    for path in directory.glob("*.json"):
        key = path.stem
        if key not in BROWSER_KEYS:
            continue
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict) or now - float(data.get("updated", 0)) > STALE_AFTER:
            continue
        out[key] = data
    return out


def site_for_app(app_id: str, app_name: str, now: Optional[float] = None,
                 directory: Optional[Path] = None) -> Optional[str]:
    """The website open in this app, if it's a browser with the extension."""
    key = browser_key_for_app(app_id, app_name)
    if key is None:
        return None
    states = read_states(now, directory)
    state = states.get(key)
    if state is None:
        # A browser we can't name from its window (a fork, a renamed build):
        # trust the single browser that says it has focus.
        focused = [s for s in states.values() if s.get("focused")]
        if len(focused) != 1:
            return None
        state = focused[0]
    return clean_site(state.get("site"))


# ---------------------------------------------------------------------------
# Native messaging host (started by the browser)
# ---------------------------------------------------------------------------

MAX_MESSAGE = 64 * 1024


def read_message(stream: BinaryIO) -> Optional[dict]:
    """One native-messaging message: 4-byte native-order length, then JSON."""
    header = stream.read(4)
    if len(header) < 4:
        return None
    (length,) = struct.unpack("=I", header)
    if length > MAX_MESSAGE:
        raise ValueError("message too large")
    body = stream.read(length)
    if len(body) < length:
        return None
    data = json.loads(body.decode("utf-8"))
    return data if isinstance(data, dict) else {}


def send_message(stream: BinaryIO, message: dict) -> None:
    body = json.dumps(message).encode("utf-8")
    stream.write(struct.pack("=I", len(body)))
    stream.write(body)
    stream.flush()


def handle_message(message: dict, directory: Optional[Path] = None) -> Optional[str]:
    """Store one report from the extension. Returns the browser key, or None if ignored."""
    key = browser_key_for_name(str(message.get("browser", "")))
    if key is None:
        return None
    write_state(key, clean_site(message.get("site")), bool(message.get("focused")),
                directory=directory)
    return key


def run_native_host(stdin: Optional[BinaryIO] = None, stdout: Optional[BinaryIO] = None,
                    directory: Optional[Path] = None) -> int:
    stdin = stdin or sys.stdin.buffer
    stdout = stdout or sys.stdout.buffer
    seen: set[str] = set()
    try:
        while True:
            try:
                message = read_message(stdin)
            except ValueError:
                return 1
            if message is None:
                break
            key = handle_message(message, directory)
            if key:
                seen.add(key)
            send_message(stdout, {"ok": key is not None})
    finally:
        # The browser closed the connection (it quit, or the extension was
        # turned off): stop reporting a site for it.
        for key in seen:
            try:
                (directory or state_dir()).joinpath(f"{key}.json").unlink()
            except OSError:
                pass
    return 0


# ---------------------------------------------------------------------------
# Registering the native host with the browsers
# ---------------------------------------------------------------------------

# Where each Chromium-based browser looks for native messaging hosts.
CHROMIUM_CONFIG_DIRS = {
    "chrome": ".config/google-chrome",
    "chrome-beta": ".config/google-chrome-beta",
    "chromium": ".config/chromium",
    "brave": ".config/BraveSoftware/Brave-Browser",
    "edge": ".config/microsoft-edge",
    "vivaldi": ".config/vivaldi",
}
# Firefox and forks; the snap copy is Ubuntu's default Firefox.
FIREFOX_CONFIG_DIRS = [".mozilla", "snap/firefox/common/.mozilla", ".librewolf"]


def host_manifest(host_path: str, firefox: bool) -> dict:
    manifest = {
        "name": HOST_NAME,
        "description": "Linux Time Tracker: time per website",
        "path": host_path,
        "type": "stdio",
    }
    if firefox:
        manifest["allowed_extensions"] = [FIREFOX_EXTENSION_ID]
    else:
        manifest["allowed_origins"] = [f"chrome-extension://{CHROME_EXTENSION_ID}/"]
    return manifest


def install_native_host(host_path: str, home: Optional[Path] = None,
                        only_existing: bool = True) -> list[Path]:
    """Write the host manifest for every browser that has a profile folder."""
    home = home or Path.home()
    written = []
    targets = [(home / d, "NativeMessagingHosts", False) for d in CHROMIUM_CONFIG_DIRS.values()]
    targets += [(home / d, "native-messaging-hosts", True) for d in FIREFOX_CONFIG_DIRS]
    for base, sub, firefox in targets:
        if only_existing and not base.is_dir():
            continue
        folder = base / sub
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{HOST_NAME}.json"
        path.write_text(json.dumps(host_manifest(host_path, firefox), indent=2) + "\n")
        written.append(path)
    return written


def remove_native_host(home: Optional[Path] = None) -> list[Path]:
    home = home or Path.home()
    removed = []
    folders = [home / d / "NativeMessagingHosts" for d in CHROMIUM_CONFIG_DIRS.values()]
    folders += [home / d / "native-messaging-hosts" for d in FIREFOX_CONFIG_DIRS]
    for folder in folders:
        path = folder / f"{HOST_NAME}.json"
        if path.exists():
            path.unlink()
            removed.append(path)
    return removed
