import json

from linux_time_tracker.apps import DesktopIndex, parse_desktop_entry, pretty_class_name
from linux_time_tracker.backends import (
    GnomeExtensionBackend,
    IdleProbe,
    X11Backend,
    _ClassResolver,
    detect_backend,
    find_focused_sway_node,
    parse_gvariant_bool,
    parse_gvariant_string,
    parse_gvariant_uint,
    parse_xprop_active_window,
    parse_xprop_wm_class,
)

FIREFOX_ENTRY = """
[Desktop Entry]
Type=Application
Name=Firefox Web Browser
Name[fr]=Navigateur Web Firefox
Exec=env BAMF=1 /snap/bin/firefox %u
Icon=firefox
StartupWMClass=firefox

[Desktop Action new-window]
Name=New Window
"""

TERMINAL_ENTRY = """[Desktop Entry]
Type=Application
Name=Terminal
Exec=gnome-terminal
Icon=org.gnome.Terminal
StartupWMClass=Gnome-terminal
"""


def index():
    return DesktopIndex([
        ("firefox_firefox.desktop", parse_desktop_entry(FIREFOX_ENTRY)),
        ("org.gnome.Terminal.desktop", parse_desktop_entry(TERMINAL_ENTRY)),
        ("code.desktop", {"Type": "Application", "Name": "Visual Studio Code", "Exec": "/usr/share/code/code"}),
    ])


def test_parse_desktop_entry_ignores_translations_and_other_groups():
    entry = parse_desktop_entry(FIREFOX_ENTRY)
    assert entry["Name"] == "Firefox Web Browser"
    assert "Name[fr]" not in entry


def test_index_lookup_by_wm_class_and_file_name():
    idx = index()
    assert idx.lookup("Navigator", "firefox").desktop_id == "firefox_firefox.desktop"
    assert idx.lookup("gnome-terminal-server", "Gnome-terminal").name == "Terminal"
    assert idx.lookup("Code").desktop_id == "code.desktop"
    assert idx.lookup("unknown-thing") is None


def test_resolver_falls_back_to_class_name():
    r = _ClassResolver(index)
    assert r.resolve("Navigator", "firefox").app_name == "Firefox Web Browser"
    unknown = r.resolve("jetbrains-idea", "jetbrains-idea")
    assert unknown.app_id == "wm:jetbrains-idea"
    assert unknown.app_name == "Jetbrains Idea"


def test_pretty_class_name():
    assert pretty_class_name("org.gnome.Nautilus") == "Nautilus"
    assert pretty_class_name("gnome-terminal-server") == "Gnome Terminal Server"


def test_gvariant_parsers():
    payload = {"app_id": "firefox.desktop", "app_name": "Café 'Fox'", "idle_ms": 1200}
    text = json.dumps(payload, ensure_ascii=False)
    gdbus = "('" + text.replace("\\", "\\\\").replace("'", "\\'") + "',)\n"
    assert json.loads(parse_gvariant_string(gdbus)) == payload
    assert parse_gvariant_string('("it\'s",)') == "it's"
    assert parse_gvariant_string("('\\u00e9',)") == "é"
    assert parse_gvariant_uint("(uint64 4521,)\n") == 4521
    assert parse_gvariant_bool("(true,)") is True
    assert parse_gvariant_bool("(false,)") is False


def test_xprop_parsers():
    assert parse_xprop_active_window("_NET_ACTIVE_WINDOW(WINDOW): window id # 0x3a00003\n") == "0x3a00003"
    assert parse_xprop_active_window("_NET_ACTIVE_WINDOW(WINDOW): window id # 0x0\n") is None
    assert parse_xprop_wm_class('WM_CLASS(STRING) = "Navigator", "firefox"\n') == ("Navigator", "firefox")
    assert parse_xprop_wm_class('WM_CLASS(STRING) = "xterm"\n') == ("xterm", "xterm")
    assert parse_xprop_wm_class("WM_CLASS:  not found.\n") is None


def test_sway_focused_node():
    tree = {"type": "root", "nodes": [{"type": "output", "nodes": [{"type": "workspace", "nodes": [
        {"type": "con", "focused": False, "app_id": "foot"},
        {"type": "con", "focused": True, "app_id": None, "window_properties": {"class": "Code"}},
    ]}]}]}
    assert find_focused_sway_node(tree)["window_properties"]["class"] == "Code"


class FakeRunner:
    def __init__(self, answers):
        self.answers = answers
        self.calls = []

    def __call__(self, cmd):
        self.calls.append(cmd)
        for key, value in self.answers.items():
            if key in " ".join(cmd):
                return value
        return None


def test_gnome_extension_backend_observation():
    payload = json.dumps({"app_id": "org.gnome.Nautilus.desktop", "app_name": "Files",
                          "idle_ms": 2500, "locked": False})
    run = FakeRunner({"TimeTracker.GetFocus": f"('{payload}',)"})
    obs = GnomeExtensionBackend(run).observe()
    assert obs.sample.app_id == "org.gnome.Nautilus.desktop"
    assert obs.sample.app_name == "Files"
    assert obs.idle_seconds == 2.5
    assert obs.locked is False


def test_x11_backend_observation():
    run = FakeRunner({
        "-root _NET_ACTIVE_WINDOW": "_NET_ACTIVE_WINDOW(WINDOW): window id # 0x1200007",
        "-id 0x1200007 WM_CLASS": 'WM_CLASS(STRING) = "Navigator", "firefox"',
        "GetIdletime": "(uint64 7000,)",
        "org.gnome.ScreenSaver.GetActive": "(false,)",
    })
    backend = X11Backend(run, resolver=_ClassResolver(index), idle=IdleProbe(run))
    obs = backend.observe()
    assert obs.sample.app_name == "Firefox Web Browser"
    assert obs.idle_seconds == 7.0
    assert obs.locked is False


def test_detect_prefers_extension_and_explains_wayland():
    payload = json.dumps({"app_id": "", "idle_ms": 0})
    run = FakeRunner({"TimeTracker.GetFocus": f"('{payload}',)"})
    backend, _ = detect_backend({"XDG_SESSION_TYPE": "wayland", "XDG_CURRENT_DESKTOP": "ubuntu:GNOME"}, run)
    assert backend.name == "gnome-extension"

    backend, why = detect_backend({"XDG_SESSION_TYPE": "wayland", "XDG_CURRENT_DESKTOP": "ubuntu:GNOME"},
                                  FakeRunner({}))
    assert backend is None and "extension" in why

    run = FakeRunner({"-root _NET_ACTIVE_WINDOW": "_NET_ACTIVE_WINDOW(WINDOW): window id # 0x1"})
    backend, _ = detect_backend({"XDG_SESSION_TYPE": "x11", "DISPLAY": ":0"}, run)
    assert backend.name == "x11"
