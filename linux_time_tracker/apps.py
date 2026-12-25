"""Map raw window classes to installed applications via their .desktop files."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional


@dataclass(frozen=True)
class DesktopApp:
    desktop_id: str  # e.g. "org.gnome.Nautilus.desktop"
    name: str
    icon: str = ""
    no_display: bool = False


def parse_desktop_entry(text: str) -> dict[str, str]:
    """Return the keys of the [Desktop Entry] group (untranslated values only)."""
    entry: dict[str, str] = {}
    in_group = False
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            in_group = line == "[Desktop Entry]"
            continue
        if in_group and "=" in line:
            key, value = line.split("=", 1)
            key = key.strip()
            if "[" not in key:  # skip Name[fr]=... translations
                entry[key] = value.strip()
    return entry


def application_dirs(env: Optional[dict] = None) -> list[Path]:
    env = os.environ if env is None else env
    home = Path(env.get("HOME", str(Path.home())))
    data_home = Path(env.get("XDG_DATA_HOME") or home / ".local/share")
    data_dirs = (env.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")
    dirs = [data_home / "applications"] + [Path(d) / "applications" for d in data_dirs if d]
    dirs += [
        home / ".local/share/flatpak/exports/share/applications",
        Path("/var/lib/flatpak/exports/share/applications"),
        Path("/var/lib/snapd/desktop/applications"),
    ]
    seen, out = set(), []
    for d in dirs:
        if d not in seen:
            seen.add(d)
            out.append(d)
    return out


def _exec_name(exec_line: str) -> str:
    parts = exec_line.split()
    # Skip "env FOO=bar" prefixes.
    while parts and (parts[0] == "env" or ("=" in parts[0] and not parts[0].startswith("/"))):
        parts = parts[1:]
    return os.path.basename(parts[0]).lower() if parts else ""


class DesktopIndex:
    """Lookup table from lower-cased window class names to desktop apps."""

    def __init__(self, entries: Iterable[tuple[str, dict[str, str]]]):
        self._by_key: dict[str, DesktopApp] = {}
        weak: dict[str, DesktopApp] = {}
        for desktop_id, entry in entries:
            if entry.get("Type", "Application") != "Application" or not entry.get("Name"):
                continue
            app = DesktopApp(
                desktop_id=desktop_id,
                name=entry["Name"],
                icon=entry.get("Icon", ""),
                no_display=entry.get("NoDisplay", "").lower() == "true",
            )
            stem = desktop_id[: -len(".desktop")] if desktop_id.endswith(".desktop") else desktop_id
            strong = [entry.get("StartupWMClass", ""), stem, stem.split(".")[-1], stem.split("_")[-1]]
            for key in strong:
                self._add(self._by_key, key, app)
            self._add(weak, _exec_name(entry.get("Exec", "")), app)
        for key, app in weak.items():
            self._by_key.setdefault(key, app)

    @staticmethod
    def _add(table: dict[str, DesktopApp], key: str, app: DesktopApp) -> None:
        key = key.strip().lower()
        if not key:
            return
        old = table.get(key)
        # Prefer visible launchers over hidden helper entries.
        if old is None or (old.no_display and not app.no_display):
            table[key] = app

    @classmethod
    def from_system(cls, env: Optional[dict] = None) -> "DesktopIndex":
        entries = []
        seen = set()
        for directory in application_dirs(env):
            if not directory.is_dir():
                continue
            for path in sorted(directory.rglob("*.desktop")):
                desktop_id = str(path.relative_to(directory)).replace(os.sep, "-")
                if desktop_id in seen:
                    continue  # earlier directories take precedence (XDG spec)
                seen.add(desktop_id)
                try:
                    entries.append((desktop_id, parse_desktop_entry(path.read_text(errors="replace"))))
                except OSError:
                    continue
        return cls(entries)

    def lookup(self, *names: str) -> Optional[DesktopApp]:
        for name in names:
            if name and name.strip().lower() in self._by_key:
                return self._by_key[name.strip().lower()]
        return None


def pretty_class_name(wm_class: str) -> str:
    """'gnome-terminal-server' -> 'Gnome Terminal Server' as a last-resort name."""
    base = wm_class.split(".")[-1] if "." in wm_class else wm_class
    words = base.replace("_", "-").split("-")
    return " ".join(w[:1].upper() + w[1:] for w in words if w) or wm_class
