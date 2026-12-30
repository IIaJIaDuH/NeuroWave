import json
import sqlite3
from contextlib import closing
from dataclasses import replace

import pytest

from neurowave.domain import Track
from neurowave.franky.listening import ListeningSession
from neurowave.franky.memory import MemoryStore
from neurowave.franky.taste import Observation, Outcome, rank_candidates


TRACK = Track("id", "Song", ("Artist",), duration_ms=120_000, provider="yandex",
              url="https://private.invalid/secret", cover_url="file:///private/cover.png")


def observation(session_id="s", outcome=Outcome.FINISHED):
    return Observation(session_id, TRACK, 110_000, outcome)


def test_counts_confirmed_progress_only():
    session = ListeningSession("s", TRACK)
    for at, pos in [(0, 0), (1000, 1000), (2000, 2000)]:
        session.sample(at, pos, playing=True)
    assert session.listened_ms == 2000
    session.sample(3000, 2000, playing=False)
    session.sample(9000, 2000, playing=True)
    session.sample(10_000, 3000, playing=True)
    session.invalidate()
    session.sample(11_000, 90_000, playing=True)
    session.sample(12_000, 91_000, playing=True)
    assert session.listened_ms == 4000
    result = session.finish(Outcome.USER_SKIP)
    assert result == Observation("s", TRACK, 4000, Outcome.USER_SKIP)
    assert session.finish(Outcome.FINISHED) is None
    session.sample(13_000, 92_000, playing=True)
    assert session.listened_ms == 4000


def test_large_jumps_buffering_stale_and_gaps_are_neutral():
    session = ListeningSession("s", TRACK)
    for at, pos in [(0, 0), (1000, 50_000), (2000, 50_000), (1000, 51_000),
                    (10_000, 58_000), (11_000, 1000), (12_000, 2000)]:
        session.sample(at, pos, playing=True)
    assert session.listened_ms == 1000
    session.invalidate()
    session.sample(11_500, 2500, playing=True)
    session.sample(13_000, 3000, playing=True)
    assert session.listened_ms == 1000


def test_invalid_sample():
    session = ListeningSession("s", TRACK)
    with pytest.raises(ValueError):
        session.sample(0, -1, playing=True)


def test_disabled_does_not_create_anything(tmp_path):
    path = tmp_path / "private" / "franky-memory.db"
    store = MemoryStore(path)
    assert not store.record(observation())
    assert store.observations() == ()
    assert store.clear() == 0
    assert json.loads(store.export_json()) == []
    assert not path.parent.exists()


def test_persistence_privacy_dedup_and_clear(tmp_path):
    path = tmp_path / "memory.db"
    store = MemoryStore(path, enabled=True)
    assert store.record(observation())
    assert not store.record(observation())
    with pytest.raises(ValueError):
        store.record(replace(observation(), listened_ms=1))
    assert path.stat().st_mode & 0o777 == 0o600
    reopened = MemoryStore(path)
    result, = reopened.observations()
    assert result.track.key == TRACK.key
    assert result.track.url is None and result.track.cover_url is None
    assert "secret" not in reopened.export_json() and "/private/" not in reopened.export_json()
    assert rank_candidates(reopened.profile(), [TRACK])[0].score > 0
    assert not reopened.record(observation("other"))
    assert reopened.clear() == 1
    assert reopened.observations() == ()


def test_retention_and_row_limit(tmp_path):
    now = [1_000_000]
    store = MemoryStore(tmp_path / "memory.db", enabled=True, retention_days=1,
                        max_rows=2, clock=lambda: now[0])
    for name in ("a", "b", "c"):
        assert store.record(observation(name))
    assert [item.session_id for item in store.observations()] == ["c", "b"]
    now[0] += 86401
    assert store.observations() == ()
    assert store.record(observation("d"))
    with closing(sqlite3.connect(store.path)) as conn:
        assert conn.execute("SELECT count(*) FROM observations").fetchone() == (1,)


def test_refuses_unrelated_database(tmp_path):
    path = tmp_path / "other.db"
    path.touch(mode=0o600)
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("CREATE TABLE unrelated (id INTEGER)")
    with pytest.raises(ValueError):
        MemoryStore(path, enabled=True).record(observation())
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("PRAGMA user_version").fetchone() == (0,)
        assert conn.execute("SELECT * FROM unrelated").fetchall() == []


def test_refuses_public_file(tmp_path):
    path = tmp_path / "memory.db"
    path.touch(mode=0o644)
    path.chmod(0o644)
    with pytest.raises(PermissionError):
        MemoryStore(path, enabled=True).record(observation())
