"""SQLite storage for focus sessions.

A session is one stretch of time during which one application had focus.
The tracker opens a session when an app gains focus and keeps pushing its
``end`` forward on every poll, so a crash loses at most one poll interval.
"""

from __future__ import annotations

import sqlite3
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id       INTEGER PRIMARY KEY,
    app_id   TEXT NOT NULL,
    app_name TEXT NOT NULL,
    start    REAL NOT NULL,
    end      REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sessions_start ON sessions(start);
CREATE INDEX IF NOT EXISTS idx_sessions_end ON sessions(end);
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


@dataclass(frozen=True)
class Session:
    app_id: str
    app_name: str
    start: float
    end: float

    @property
    def duration(self) -> float:
        return max(0.0, self.end - self.start)


class Store:
    """Thin wrapper around the usage database. Safe to share across threads."""

    def __init__(self, path: Path | str):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(self.path, timeout=10, check_same_thread=False)
        if self.path != ":memory:":
            self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.executescript(SCHEMA)
        self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # --- sessions -----------------------------------------------------
    def start_session(self, app_id: str, app_name: str, start: float) -> int:
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO sessions(app_id, app_name, start, end) VALUES (?, ?, ?, ?)",
                (app_id, app_name, start, start),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def set_session_end(self, session_id: int, end: float) -> None:
        with self._lock:
            self._conn.execute("UPDATE sessions SET end = ? WHERE id = ?", (end, session_id))
            self._conn.commit()

    def delete_session(self, session_id: int) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
            self._conn.commit()

    def sessions_between(self, t0: float, t1: float) -> list[Session]:
        """All sessions that overlap the interval [t0, t1)."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT app_id, app_name, start, end FROM sessions "
                "WHERE start < ? AND end > ? ORDER BY start",
                (t1, t0),
            ).fetchall()
        return [Session(*row) for row in rows]

    def add_sessions(self, sessions: Iterable[Session]) -> None:
        with self._lock:
            self._conn.executemany(
                "INSERT INTO sessions(app_id, app_name, start, end) VALUES (?, ?, ?, ?)",
                [(s.app_id, s.app_name, s.start, s.end) for s in sessions],
            )
            self._conn.commit()

    def first_session_start(self) -> Optional[float]:
        with self._lock:
            row = self._conn.execute("SELECT MIN(start) FROM sessions").fetchone()
        return row[0] if row and row[0] is not None else None

    # --- key/value metadata (tracker status, pause flag) ---------------
    def set_meta(self, key: str, value: str) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO meta(key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )
            self._conn.commit()

    def get_meta(self, key: str, default: Optional[str] = None) -> Optional[str]:
        with self._lock:
            row = self._conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row[0] if row else default
