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
CREATE TABLE IF NOT EXISTS limits (
    app_id   TEXT PRIMARY KEY,
    app_name TEXT NOT NULL,
    seconds  REAL NOT NULL
);
"""


@dataclass(frozen=True)
class Session:
    app_id: str
    app_name: str
    start: float
    end: float
    site: Optional[str] = None  # website (host name) when the app is a browser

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
        columns = {row[1] for row in self._conn.execute("PRAGMA table_info(sessions)")}
        if "site" not in columns:  # databases from version 0.1
            self._conn.execute("ALTER TABLE sessions ADD COLUMN site TEXT")
        self._conn.execute("CREATE INDEX IF NOT EXISTS idx_sessions_site ON sessions(site)")
        self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # --- sessions -----------------------------------------------------
    def start_session(self, app_id: str, app_name: str, start: float,
                      site: Optional[str] = None) -> int:
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO sessions(app_id, app_name, start, end, site) VALUES (?, ?, ?, ?, ?)",
                (app_id, app_name, start, start, site),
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
                "SELECT app_id, app_name, start, end, site FROM sessions "
                "WHERE start < ? AND end > ? ORDER BY start",
                (t1, t0),
            ).fetchall()
        return [Session(*row) for row in rows]

    def add_sessions(self, sessions: Iterable[Session]) -> None:
        with self._lock:
            self._conn.executemany(
                "INSERT INTO sessions(app_id, app_name, start, end, site) VALUES (?, ?, ?, ?, ?)",
                [(s.app_id, s.app_name, s.start, s.end, s.site) for s in sessions],
            )
            self._conn.commit()

    def first_session_start(self) -> Optional[float]:
        with self._lock:
            row = self._conn.execute("SELECT MIN(start) FROM sessions").fetchone()
        return row[0] if row and row[0] is not None else None

    def app_seconds_between(self, app_id: str, t0: float, t1: float) -> float:
        """Seconds that ``app_id`` had focus inside [t0, t1)."""
        with self._lock:
            row = self._conn.execute(
                "SELECT COALESCE(SUM(MIN(end, ?) - MAX(start, ?)), 0) FROM sessions "
                "WHERE app_id = ? AND start < ? AND end > ?",
                (t1, t0, app_id, t1, t0),
            ).fetchone()
        return float(row[0] or 0)

    # --- daily limits ---------------------------------------------------
    def set_limit(self, app_id: str, app_name: str, seconds: float) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO limits(app_id, app_name, seconds) VALUES (?, ?, ?) "
                "ON CONFLICT(app_id) DO UPDATE SET app_name = excluded.app_name, "
                "seconds = excluded.seconds",
                (app_id, app_name, seconds),
            )
            self._conn.commit()

    def remove_limit(self, app_id: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM limits WHERE app_id = ?", (app_id,))
            self._conn.commit()

    def limits(self) -> dict[str, tuple[str, float]]:
        """app_id -> (app_name, seconds per day)."""
        with self._lock:
            rows = self._conn.execute("SELECT app_id, app_name, seconds FROM limits").fetchall()
        return {app_id: (name, secs) for app_id, name, secs in rows}

    def known_apps(self, since: float) -> list[tuple[str, str]]:
        """(app_id, latest name) of every app used since ``since``, most used first."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT app_id, app_name, SUM(end - start) AS total, MAX(start) FROM sessions "
                "WHERE end > ? GROUP BY app_id ORDER BY total DESC",
                (since,),
            ).fetchall()
        return [(r[0], r[1]) for r in rows]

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
