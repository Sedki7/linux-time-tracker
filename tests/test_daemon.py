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
