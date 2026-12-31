"""Opt-in local storage for finalized listening observations, separate from state.db."""

from __future__ import annotations

import json
import os
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from typing import Callable

from ..domain import Track
from .taste import Observation, Outcome, TasteProfile, build_profile

SCHEMA_VERSION = 1
MAX_PAYLOAD_BYTES = 64 * 1024


def _payload(obs: Observation) -> str:
    # Do not serialize Track.to_dict(): it includes URLs and artwork paths.
    track = obs.track
    return json.dumps({
        "session_id": obs.session_id,
        "track": {"id": track.id, "provider": track.provider, "title": track.title,
                  "artists": list(track.artists), "duration_ms": track.duration_ms},
        "listened_ms": obs.listened_ms,
        "outcome": obs.outcome.value,
    }, ensure_ascii=False, sort_keys=True)


def _decode(payload: str) -> Observation:
    data = json.loads(payload)
    return Observation(data["session_id"], Track.from_dict(data["track"]),
                       data["listened_ms"], Outcome(data["outcome"]))


class MemoryStore:
    """Only explicit record() calls write; disabled recording creates no files.

    Use a dedicated private path (e.g. data_dir/franky-memory.db), never the
    player database. Read/export/clear remain available after opting out.
    Retention is enforced on writes and filtered on reads.
    All calls are blocking; invoke on a worker, not the player or Qt thread.
    """

    def __init__(self, path: Path, *, enabled: bool = False, retention_days: int = 90,
                 max_rows: int = 10_000, clock: Callable[[], float] = time.time):
        if type(retention_days) is not int or not 1 <= retention_days <= 365:
            raise ValueError("Retention must be 1–365 days")
        if type(max_rows) is not int or not 1 <= max_rows <= 100_000:
            raise ValueError("Row limit must be 1–100000")
        self.path = Path(path)
        self.enabled = enabled
        self.retention_days = retention_days
        self.max_rows = max_rows
        self._clock = clock

    def _connect(self, *, create: bool = False) -> sqlite3.Connection:
        if create:
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            except FileExistsError:
                pass
            else:
                os.close(fd)
        if self.path.is_symlink() or not self.path.is_file():
            raise ValueError("Expected a dedicated regular memory database")
        if self.path.stat().st_mode & 0o077:
            raise PermissionError("Memory database must be private (0600)")
        conn = sqlite3.connect(self.path, timeout=1.0)
        try:
            conn.execute("PRAGMA secure_delete=ON")
            return conn
        except BaseException:
            conn.close()
            raise

    @staticmethod
    def _schema(conn: sqlite3.Connection, *, create: bool = False) -> None:
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version == 0 and create:
            if conn.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone():
                raise ValueError("Not an empty Franky memory database")
            conn.execute("CREATE TABLE observations (session_id TEXT PRIMARY KEY, observed_at INTEGER NOT NULL, "
                         "payload TEXT NOT NULL)")
            conn.execute("CREATE INDEX observations_age ON observations(observed_at)")
            conn.execute("PRAGMA user_version=1")
        elif version != SCHEMA_VERSION:
            raise ValueError("Unsupported Franky memory schema")
        # Do not create tables in an unrelated database of the same version.
        conn.execute("SELECT session_id, observed_at, payload FROM observations LIMIT 0")

    def _cutoff(self, now: int) -> int:
        return now - self.retention_days * 86400

    def record(self, obs: Observation) -> bool:
        if not self.enabled:
            return False
        payload = _payload(obs)
        if len(payload.encode("utf-8")) > MAX_PAYLOAD_BYTES:
            raise ValueError("Observation metadata is too large")
        now = int(self._clock())
        with closing(self._connect(create=True)) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            self._schema(conn, create=True)
            conn.execute("DELETE FROM observations WHERE observed_at < ?", (self._cutoff(now),))
            existing = conn.execute("SELECT payload FROM observations WHERE session_id=?", (obs.session_id,)).fetchone()
            if existing is not None:
                if existing[0] != payload:
                    raise ValueError("Conflicting observation for one session")
                return False
            conn.execute("INSERT INTO observations VALUES (?, ?, ?)", (obs.session_id, now, payload))
            conn.execute("DELETE FROM observations WHERE rowid IN (SELECT rowid FROM observations "
                         "ORDER BY observed_at DESC, rowid DESC LIMIT -1 OFFSET ?)", (self.max_rows,))
        return True

    def _rows(self) -> list[tuple[int, str]]:
        if not self.path.exists():
            return []
        with closing(self._connect()) as conn:
            self._schema(conn)
            return conn.execute("SELECT observed_at, payload FROM observations WHERE observed_at >= ? "
                                "ORDER BY observed_at DESC, rowid DESC LIMIT ?",
                                (self._cutoff(int(self._clock())), self.max_rows)).fetchall()

    def observations(self) -> tuple[Observation, ...]:
        return tuple(_decode(payload) for _, payload in self._rows())

    def profile(self) -> TasteProfile:
        return build_profile(self.observations())

    def export_json(self) -> str:
        """Return private history to the caller, never send it anywhere."""
        return json.dumps([{"observed_at": stamp, **json.loads(payload)} for stamp, payload in self._rows()],
                          ensure_ascii=False, indent=2)

    def clear(self) -> int:
        """Delete this feature's observations only, even when disabled."""
        if not self.path.exists():
            return 0
        with closing(self._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            self._schema(conn)
            return conn.execute("DELETE FROM observations").rowcount
