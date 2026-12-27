from linux_time_tracker import autostart
from linux_time_tracker.daemon import AlreadyRunning, Daemon, acquire_lock, is_running
from linux_time_tracker.db import Store
from linux_time_tracker.tracker import Observation, Sample

import pytest


class ScriptedBackend:
    name = "scripted"
    description = "test backend"

    def __init__(self, observations):
        self.observations = list(observations)

    def observe(self):
        item = self.observations.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def test_daemon_records_and_respects_pause():
    store = Store(":memory:")
    app = Sample("a.desktop", "Alpha")
    backend = ScriptedBackend([Observation(app)] * 3 + [Observation(app)] * 2)
    d = Daemon(store, interval=5, backend=backend)
    for now in (0, 5, 10):
        d.step(now)
    assert store.get_meta("current_app") == "Alpha"
    store.set_meta("paused", "1")
    d.step(15)
    d.step(20)
    store.set_meta("paused", "0")
    d.step(25)
    d.step(30)
    spans = [(s.start, s.end) for s in store.sessions_between(0, 100)]
    assert spans == [(0, 10), (25, 30)]


def test_backend_errors_count_as_no_focus():
    store = Store(":memory:")
    app = Sample("a.desktop", "Alpha")
    backend = ScriptedBackend([Observation(app), Observation(app), RuntimeError("locked"), Observation(app), Observation(app)])
    d = Daemon(store, interval=5, backend=backend)
    for now in (0, 5, 10, 15, 20):
        d.step(now)
    d.tracker.close()
    assert [(s.start, s.end) for s in store.sessions_between(0, 100)] == [(0, 5), (15, 20)]


def test_single_instance_lock(tmp_path):
    path = tmp_path / "t.lock"
    assert not is_running(path)
    handle = acquire_lock(path)
    assert is_running(path)
    with pytest.raises(AlreadyRunning):
        acquire_lock(path)
    handle.close()
    assert not is_running(path)


def test_autostart_entry(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert not autostart.is_enabled()
    path = autostart.enable(["/home/me/My Apps/linux-time-tracker", "daemon"])
    text = path.read_text()
    assert 'Exec="/home/me/My Apps/linux-time-tracker" daemon' in text
    assert autostart.is_enabled()
    autostart.disable()
    assert not autostart.is_enabled()


def test_daemon_adds_website_and_sends_limit_reminders(monkeypatch):
    from datetime import datetime

    store = Store(":memory:")
    firefox = Sample("firefox_firefox.desktop", "Firefox")
    sent = []
    now = datetime(2026, 12, 20, 12, 0).timestamp()  # midday, far from a day change
    store.set_limit("firefox_firefox.desktop", "Firefox", 1200)
    backend = ScriptedBackend([Observation(firefox)] * 300)
    d = Daemon(store, interval=5, backend=backend,
               notifier=lambda title, body, urgent: sent.append((title, urgent)),
               site_lookup=lambda app_id, name: "github.com" if "firefox" in app_id else None)
    for i in range(0, 260):
        d.step(now + i * 5)
    d.tracker.close()
    sessions = store.sessions_between(now - 10, now + 1000)
    assert {s.site for s in sessions} == {"github.com"}
    assert store.get_meta("current_site") == "github.com"
    stages = [t for t, _ in sent]
    assert stages[0] == "Firefox: 5m left today"
    assert stages[1] == "Firefox: daily limit reached"
    assert sent[1][1] is True
