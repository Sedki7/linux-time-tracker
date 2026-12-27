"""Turns a stream of focus observations into stored sessions.

This module holds no I/O of its own besides the Store, so it can be driven
with a fake clock in tests.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from .db import Store

DEFAULT_IDLE_THRESHOLD = 300.0  # seconds without input before you count as away
DEFAULT_MAX_GAP = 30.0  # a longer gap between polls (sleep, crash) starts a new session


@dataclass(frozen=True)
class Sample:
    """The application that has focus right now."""

    app_id: str
    app_name: str
    site: Optional[str] = None  # website host name when the app is a browser

    @property
    def key(self) -> tuple[str, Optional[str]]:
        return (self.app_id, self.site)


@dataclass(frozen=True)
class Observation:
    sample: Optional[Sample]
    idle_seconds: float = 0.0
    locked: bool = False


@dataclass
class _Open:
    session_id: int
    sample: Sample
    start: float
    end: float


class Tracker:
    def __init__(
        self,
        store: Store,
        idle_threshold: float = DEFAULT_IDLE_THRESHOLD,
        max_gap: float = DEFAULT_MAX_GAP,
    ):
        self.store = store
        self.idle_threshold = idle_threshold
        self.max_gap = max_gap
        self._open: Optional[_Open] = None

    @property
    def current(self) -> Optional[Sample]:
        return self._open.sample if self._open else None

    def tick(self, now: float, obs: Observation) -> None:
        cur = self._open
        idle = obs.idle_seconds >= self.idle_threshold
        active = obs.sample is not None and not obs.locked and not idle

        if not active:
            if cur is not None and idle:
                # The user stopped touching the machine idle_seconds ago:
                # don't count that time towards the app.
                went_idle = max(cur.start, now - obs.idle_seconds)
                if went_idle < cur.end:
                    self._set_end(went_idle)
            self._close()
            return

        sample = obs.sample
        assert sample is not None
        contiguous = cur is not None and 0 <= now - cur.end <= self.max_gap

        if cur is not None and contiguous and cur.sample.key == sample.key:
            self._set_end(now)
            return

        # Focus moved to another app, or the previous session went stale.
        start = cur.end if (cur is not None and contiguous) else now
        self._close()
        session_id = self.store.start_session(sample.app_id, sample.app_name, start, sample.site)
        self._open = _Open(session_id, sample, start, start)
        if now > start:
            self._set_end(now)

    def close(self) -> None:
        """Finish the open session (call on shutdown)."""
        self._close()

    def _set_end(self, end: float) -> None:
        assert self._open is not None
        self._open.end = end
        self.store.set_session_end(self._open.session_id, end)

    def _close(self) -> None:
        cur = self._open
        self._open = None
        if cur is not None and cur.end <= cur.start:
            # Never got a second heartbeat: nothing worth keeping.
            self.store.delete_session(cur.session_id)
