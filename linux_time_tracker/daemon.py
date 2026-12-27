"""The background process that polls the focused app and records sessions."""

from __future__ import annotations

import fcntl
import logging
import os
import signal
import threading
import time
from pathlib import Path
from typing import Optional

from dataclasses import replace
from datetime import date

from . import browsers, limits, paths
from .backends import Backend, detect_backend
from .db import Store
from .report import day_bounds
from .tracker import DEFAULT_IDLE_THRESHOLD, Observation, Tracker

log = logging.getLogger("linux-time-tracker")

DEFAULT_INTERVAL = 5.0
REDETECT_AFTER_FAILURES = 6


class AlreadyRunning(RuntimeError):
    pass


def acquire_lock(path: Optional[Path] = None):
    """Hold an exclusive lock so only one tracker runs per user session."""
    path = path or paths.lock_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = open(path, "a+")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        raise AlreadyRunning(str(path))
    handle.seek(0)
    handle.truncate()
    handle.write(str(os.getpid()))
    handle.flush()
    return handle


def is_running(path: Optional[Path] = None) -> bool:
    path = path or paths.lock_path()
    if not path.exists():
        return False
    with open(path, "a+") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        fcntl.flock(handle, fcntl.LOCK_UN)
    return False


class Daemon:
    def __init__(self, store: Store, interval: float = DEFAULT_INTERVAL,
                 idle_threshold: float = DEFAULT_IDLE_THRESHOLD, backend: Optional[Backend] = None,
                 notifier=limits.notify, site_lookup=browsers.site_for_app):
        self.store = store
        self.interval = interval
        self.tracker = Tracker(store, idle_threshold=idle_threshold, max_gap=max(30.0, interval * 4))
        self.backend = backend
        self._fixed_backend = backend is not None
        self._failures = 0
        self._stop = threading.Event()
        self.notifier = notifier
        self.site_lookup = site_lookup

    def stop(self, *_args) -> None:
        self._stop.set()

    def _ensure_backend(self) -> None:
        if self.backend is not None:
            return
        backend, why = detect_backend()
        self.backend = backend
        if backend is None:
            self.store.set_meta("status", why)
            self.store.set_meta("backend", "")
            log.warning("no backend: %s", why)
        else:
            self.store.set_meta("status", "tracking")
            self.store.set_meta("backend", backend.description)
            log.info("using backend %s (%s)", backend.name, why)

    def step(self, now: Optional[float] = None) -> None:
        now = time.time() if now is None else now
        self.store.set_meta("heartbeat", repr(now))
        self.store.set_meta("interval", repr(self.interval))

        if self.store.get_meta("paused") == "1":
            self.tracker.tick(now, Observation(None))
            self.store.set_meta("current_app", "")
            return

        self._ensure_backend()
        obs = Observation(None)
        if self.backend is not None:
            try:
                obs = self.backend.observe()
                self._failures = 0
                self.store.set_meta("status", "tracking")
            except Exception as exc:  # backend tools can fail transiently (e.g. lock screen)
                self._failures += 1
                log.debug("backend %s failed: %s", self.backend.name, exc)
                if self._failures >= REDETECT_AFTER_FAILURES and not self._fixed_backend:
                    self.backend = None
                    self._failures = 0
        if obs.sample is not None and self.site_lookup is not None:
            try:
                site = self.site_lookup(obs.sample.app_id, obs.sample.app_name)
            except Exception:  # a broken state file must never stop tracking
                site = None
            if site:
                obs = replace(obs, sample=replace(obs.sample, site=site))
        self.tracker.tick(now, obs)
        current = self.tracker.current
        self.store.set_meta("current_app", current.app_name if current else "")
        self.store.set_meta("current_site", (current.site or "") if current else "")
        if current is not None:
            self.check_limit(now, current.app_id, current.app_name)

    def check_limit(self, now: float, app_id: str, app_name: str) -> None:
        limit = self.store.limits().get(app_id)
        if limit is None:
            return
        today = date.fromtimestamp(now)
        t0, t1 = day_bounds(today)
        used = self.store.app_seconds_between(app_id, t0, t1)
        key = f"limit:{today.isoformat()}:{app_id}"
        saved = (self.store.get_meta(key) or "").split("|")
        last_stage = saved[0] or None if saved else None
        last_sent = float(saved[1]) if len(saved) > 1 and saved[1] else 0.0
        reminder = limits.next_reminder(app_name, used, limit[1], last_stage, last_sent, now)
        if reminder is None:
            return
        self.notifier(reminder.title, reminder.body, reminder.stage != "warn")
        self.store.set_meta(key, f"{reminder.stage}|{now}")

    def run(self) -> None:
        while not self._stop.is_set():
            started = time.monotonic()
            try:
                self.step()
            except Exception:
                log.exception("tracking step failed")
            elapsed = time.monotonic() - started
            self._stop.wait(max(0.5, self.interval - elapsed))
        self.tracker.close()
        self.store.set_meta("current_app", "")
        self.store.set_meta("status", "stopped")


def main(interval: float = DEFAULT_INTERVAL, idle_threshold: float = DEFAULT_IDLE_THRESHOLD,
         db_path: Optional[str] = None) -> int:
    try:
        lock = acquire_lock()
    except AlreadyRunning:
        log.info("the tracker is already running")
        return 0
    store = Store(db_path or paths.default_db_path())
    daemon = Daemon(store, interval=interval, idle_threshold=idle_threshold)
    signal.signal(signal.SIGTERM, daemon.stop)
    signal.signal(signal.SIGINT, daemon.stop)
    signal.signal(signal.SIGHUP, daemon.stop)
    log.info("tracking into %s every %.0fs", store.path, interval)
    try:
        daemon.run()
    finally:
        store.close()
        lock.close()
    return 0
