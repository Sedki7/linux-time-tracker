"""Ways of finding out which application has focus.

* GNOME (Wayland or X11): the bundled GNOME Shell extension exposes the
  focused app, idle time and lock state over D-Bus. On GNOME Wayland this is
  the only way, because Wayland doesn't let other programs see other windows.
* Plain X11 (any desktop): ``xprop`` reads _NET_ACTIVE_WINDOW.
* Sway and Hyprland: their IPC tools ``swaymsg`` and ``hyprctl``.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from typing import Callable, Optional

from .apps import DesktopIndex, pretty_class_name
from .tracker import Observation, Sample

Runner = Callable[[list[str]], Optional[str]]

EXT_UUID = "linux-time-tracker@sedki7.github.io"
EXT_BUS_NAME = "org.gnome.Shell"
EXT_OBJECT_PATH = "/io/github/sedki7/TimeTracker"
EXT_INTERFACE = "io.github.sedki7.TimeTracker"


def run_command(cmd: list[str], timeout: float = 2.0) -> Optional[str]:
    """Run a command and return its stdout, or None if it failed."""
    if shutil.which(cmd[0]) is None:
        return None
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None
    return proc.stdout if proc.returncode == 0 else None


# ---------------------------------------------------------------------------
# Parsers for tool output (kept pure so they can be unit-tested)
# ---------------------------------------------------------------------------

_GV_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "a": "\a", "b": "\b", "f": "\f", "v": "\v"}


def parse_gvariant_string(text: str) -> Optional[str]:
    """Extract the first string from gdbus output such as ``('{"a": 1}',)``."""
    text = text.strip()
    i = 0
    while i < len(text) and text[i] not in "'\"":
        i += 1
    if i >= len(text):
        return None
    quote = text[i]
    i += 1
    out = []
    while i < len(text):
        c = text[i]
        if c == "\\" and i + 1 < len(text):
            nxt = text[i + 1]
            if nxt == "u" and i + 5 < len(text):
                out.append(chr(int(text[i + 2 : i + 6], 16)))
                i += 6
                continue
            if nxt == "U" and i + 9 < len(text):
                out.append(chr(int(text[i + 2 : i + 10], 16)))
                i += 10
                continue
            out.append(_GV_ESCAPES.get(nxt, nxt))
            i += 2
            continue
        if c == quote:
            return "".join(out)
        out.append(c)
        i += 1
    return None


def parse_gvariant_uint(text: str) -> Optional[int]:
    m = re.search(r"(?<![\w])(\d+)(?![\w])", text or "")
    return int(m.group(1)) if m else None


def parse_gvariant_bool(text: str) -> Optional[bool]:
    if not text:
        return None
    if "true" in text:
        return True
    if "false" in text:
        return False
    return None


def parse_xprop_active_window(text: str) -> Optional[str]:
    m = re.search(r"window id # (0x[0-9a-fA-F]+)", text or "")
    if not m or int(m.group(1), 16) == 0:
        return None
    return m.group(1)


def parse_xprop_wm_class(text: str) -> Optional[tuple[str, str]]:
    """``WM_CLASS(STRING) = "Navigator", "firefox"`` -> ("Navigator", "firefox")."""
    m = re.search(r'WM_CLASS\([^)]*\)\s*=\s*"([^"]*)"(?:,\s*"([^"]*)")?', text or "")
    if not m:
        return None
    instance = m.group(1)
    klass = m.group(2) or instance
    return instance, klass


def find_focused_sway_node(tree: dict) -> Optional[dict]:
    if tree.get("focused") and tree.get("type") in ("con", "floating_con"):
        return tree
    for child in tree.get("nodes", []) + tree.get("floating_nodes", []):
        found = find_focused_sway_node(child)
        if found:
            return found
    return None


# ---------------------------------------------------------------------------
# Backends
# ---------------------------------------------------------------------------


class Backend:
    name = "base"
    description = ""

    def observe(self) -> Observation:
        raise NotImplementedError


class _ClassResolver:
    """Turns window class names into (app_id, app_name) using .desktop files."""

    def __init__(self, index_factory: Callable[[], DesktopIndex] = DesktopIndex.from_system):
        self._factory = index_factory
        self._index: Optional[DesktopIndex] = None
        self._misses = 0

    def resolve(self, *classes: str) -> Optional[Sample]:
        classes = tuple(c for c in classes if c)
        if not classes:
            return None
        if self._index is None:
            self._index = self._factory()
        app = self._index.lookup(*classes)
        if app is None and self._misses < 20:
            # Maybe the app was installed after we started: rebuild once in a while.
            self._misses += 1
            if self._misses in (1, 5, 20):
                self._index = self._factory()
                app = self._index.lookup(*classes)
        if app is not None:
            return Sample(app.desktop_id, app.name)
        main = classes[-1]
        return Sample("wm:" + main.lower(), pretty_class_name(main))


class IdleProbe:
    """Idle time and screen lock for backends that don't report them."""

    def __init__(self, run: Runner = run_command):
        self.run = run

    def idle_seconds(self) -> float:
        out = self.run([
            "gdbus", "call", "--session", "--dest", "org.gnome.Mutter.IdleMonitor",
            "--object-path", "/org/gnome/Mutter/IdleMonitor/Core",
            "--method", "org.gnome.Mutter.IdleMonitor.GetIdletime",
        ])
        ms = parse_gvariant_uint(out) if out else None
        if ms is None:
            out = self.run(["xprintidle"])
            ms = parse_gvariant_uint(out) if out else None
        return (ms or 0) / 1000.0

    def locked(self) -> bool:
        for dest, path, iface in (
            ("org.gnome.ScreenSaver", "/org/gnome/ScreenSaver", "org.gnome.ScreenSaver"),
            ("org.freedesktop.ScreenSaver", "/org/freedesktop/ScreenSaver", "org.freedesktop.ScreenSaver"),
        ):
            out = self.run([
                "gdbus", "call", "--session", "--dest", dest,
                "--object-path", path, "--method", f"{iface}.GetActive",
            ])
            value = parse_gvariant_bool(out) if out else None
            if value is not None:
                return value
        return False


class GnomeExtensionBackend(Backend):
    name = "gnome-extension"
    description = "GNOME Shell extension"

    def __init__(self, run: Runner = run_command):
        self.run = run

    def query(self) -> Optional[dict]:
        out = self.run([
            "gdbus", "call", "--session", "--dest", EXT_BUS_NAME,
            "--object-path", EXT_OBJECT_PATH, "--method", f"{EXT_INTERFACE}.GetFocus",
        ])
        if not out:
            return None
        payload = parse_gvariant_string(out)
        if payload is None:
            return None
        try:
            data = json.loads(payload)
        except ValueError:
            return None
        return data if isinstance(data, dict) else None

    def available(self) -> bool:
        return self.query() is not None

    def observe(self) -> Observation:
        data = self.query()
        if data is None:
            raise RuntimeError("the GNOME Shell extension did not answer")
        sample = None
        if data.get("app_id"):
            sample = Sample(str(data["app_id"]), str(data.get("app_name") or data["app_id"]))
        return Observation(
            sample=sample,
            idle_seconds=float(data.get("idle_ms") or 0) / 1000.0,
            locked=bool(data.get("locked")),
        )


class X11Backend(Backend):
    name = "x11"
    description = "X11 (xprop)"

    def __init__(self, run: Runner = run_command, resolver: Optional[_ClassResolver] = None,
                 idle: Optional[IdleProbe] = None):
        self.run = run
        self.resolver = resolver or _ClassResolver()
        self.idle = idle or IdleProbe(run)

    def available(self) -> bool:
        return self.run(["xprop", "-root", "_NET_ACTIVE_WINDOW"]) is not None

    def focused_classes(self) -> Optional[tuple[str, str]]:
        out = self.run(["xprop", "-root", "_NET_ACTIVE_WINDOW"])
        win = parse_xprop_active_window(out or "")
        if win is None:
            return None
        out = self.run(["xprop", "-id", win, "WM_CLASS"])
        return parse_xprop_wm_class(out or "")

    def observe(self) -> Observation:
        classes = self.focused_classes()
        sample = self.resolver.resolve(*classes) if classes else None
        return Observation(sample, self.idle.idle_seconds(), self.idle.locked())


class SwayBackend(Backend):
    name = "sway"
    description = "Sway (swaymsg)"

    def __init__(self, run: Runner = run_command, resolver: Optional[_ClassResolver] = None,
                 idle: Optional[IdleProbe] = None):
        self.run = run
        self.resolver = resolver or _ClassResolver()
        self.idle = idle or IdleProbe(run)

    def available(self) -> bool:
        return self.run(["swaymsg", "-t", "get_version"]) is not None

    def observe(self) -> Observation:
        out = self.run(["swaymsg", "-t", "get_tree"])
        sample = None
        if out:
            node = find_focused_sway_node(json.loads(out))
            if node:
                xclass = (node.get("window_properties") or {}).get("class", "")
                sample = self.resolver.resolve(node.get("app_id") or "", xclass)
        return Observation(sample, self.idle.idle_seconds(), self.idle.locked())


class HyprlandBackend(Backend):
    name = "hyprland"
    description = "Hyprland (hyprctl)"

    def __init__(self, run: Runner = run_command, resolver: Optional[_ClassResolver] = None,
                 idle: Optional[IdleProbe] = None):
        self.run = run
        self.resolver = resolver or _ClassResolver()
        self.idle = idle or IdleProbe(run)

    def available(self) -> bool:
        return self.run(["hyprctl", "version"]) is not None

    def observe(self) -> Observation:
        out = self.run(["hyprctl", "activewindow", "-j"])
        sample = None
        if out and out.strip().startswith("{"):
            data = json.loads(out)
            sample = self.resolver.resolve(data.get("initialClass", ""), data.get("class", ""))
        return Observation(sample, self.idle.idle_seconds(), self.idle.locked())


def detect_backend(env: Optional[dict] = None, run: Runner = run_command) -> tuple[Optional[Backend], str]:
    """Pick the best backend for this session. Returns (backend, explanation)."""
    env = os.environ if env is None else env
    session = env.get("XDG_SESSION_TYPE", "").lower()
    desktop = env.get("XDG_CURRENT_DESKTOP", "").lower()

    if env.get("HYPRLAND_INSTANCE_SIGNATURE"):
        b = HyprlandBackend(run)
        if b.available():
            return b, "Hyprland detected"
    if env.get("SWAYSOCK"):
        b = SwayBackend(run)
        if b.available():
            return b, "Sway detected"

    ext = GnomeExtensionBackend(run)
    if ext.available():
        return ext, "GNOME Shell extension is answering"

    if session != "wayland" and env.get("DISPLAY"):
        b = X11Backend(run)
        if b.available():
            return b, "X11 session"

    if "gnome" in desktop or "ubuntu" in desktop:
        return None, (
            "GNOME on Wayland needs the companion extension. Run ./install.sh, then "
            f"log out and back in and run: gnome-extensions enable {EXT_UUID}"
        )
    if session == "wayland":
        return None, ("This Wayland desktop isn't supported yet (supported: GNOME with the "
                      "extension, Sway, Hyprland). An X11 session works on any desktop.")
    return None, "No graphical session found (DISPLAY is not set)."
