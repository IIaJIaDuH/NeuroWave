"""Аудит, неделя 2: прерванная миграция и битая база не ломают запуск."""

from __future__ import annotations

import sqlite3

import pytest

from neurowave.cli import main
from neurowave.errors import NeuroWaveError
from neurowave.storage.db import _SCHEMA_V1, Database


def make_v1(path) -> None:
    conn = sqlite3.connect(str(path))
    conn.executescript(_SCHEMA_V1)
    conn.execute("PRAGMA user_version = 1")
    conn.execute(
        "INSERT INTO history(track_id, title, artists, played_at, finished) "
        "VALUES('777', 'Старый трек', 'Старый артист', 100.0, 0)"
    )
    conn.execute(
        "INSERT INTO likes(track_id, title, artists, updated_at) "
        "VALUES('777', 'Старый трек', 'Старый артист', 100.0)"
    )
    conn.commit()
    conn.close()


def run_sql(path, *statements: str) -> None:
    conn = sqlite3.connect(str(path))
    for statement in statements:
        conn.execute(statement)
    conn.commit()
    conn.close()


def columns(path, table: str) -> set[str]:
    conn = sqlite3.connect(str(path))
    try:
        return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
    finally:
        conn.close()


def assert_migrated(path) -> None:
    for _ in range(2):  # повторный запуск тоже обязан работать
        db = Database(path)
        try:
            assert db.schema_version == 2
            recent = db.recent_tracks(limit=5)
            assert [track.key for track in recent] == ["yandex:777"]
            assert db.liked_ids() == {"yandex:777"}
        finally:
            db.close()


# --- п.4: частично применённая миграция v1 -> v2 ---------------------------


def test_partial_migration_only_provider_column(tmp_path) -> None:
    """Обрыв после первого ALTER: раньше каждый запуск падал duplicate column."""
    path = tmp_path / "state.db"
    make_v1(path)
    run_sql(path, "ALTER TABLE history ADD COLUMN provider TEXT")

    assert_migrated(path)


def test_partial_migration_columns_and_likes_v2(tmp_path) -> None:
    """Обрыв после колонок, индекса и заполненной likes_v2, версия ещё 1."""
    path = tmp_path / "state.db"
    make_v1(path)
    run_sql(
        path,
        "ALTER TABLE history ADD COLUMN provider TEXT",
        "ALTER TABLE history ADD COLUMN track_key TEXT",
        "UPDATE history SET provider='yandex', track_key='yandex:' || track_id",
        "CREATE INDEX idx_history_track_key ON history(track_key)",
        "CREATE TABLE likes_v2 (track_key TEXT PRIMARY KEY, provider TEXT, "
        "track_id TEXT NOT NULL, title TEXT, artists TEXT, updated_at REAL NOT NULL)",
        "INSERT INTO likes_v2 SELECT 'yandex:' || track_id, 'yandex', track_id, "
        "title, artists, updated_at FROM likes",
    )

    assert_migrated(path)


def test_partial_migration_likes_already_renamed(tmp_path) -> None:
    """Обрыв после DROP/RENAME likes, но до записи user_version = 2."""
    path = tmp_path / "state.db"
    make_v1(path)
    run_sql(
        path,
        "ALTER TABLE history ADD COLUMN provider TEXT",
        "ALTER TABLE history ADD COLUMN track_key TEXT",
        "CREATE TABLE likes_v2 (track_key TEXT PRIMARY KEY, provider TEXT, "
        "track_id TEXT NOT NULL, title TEXT, artists TEXT, updated_at REAL NOT NULL)",
        "INSERT INTO likes_v2 SELECT 'yandex:' || track_id, 'yandex', track_id, "
        "title, artists, updated_at FROM likes",
        "DROP TABLE likes",
        "ALTER TABLE likes_v2 RENAME TO likes",
    )

    assert_migrated(path)


def test_partial_migration_likes_dropped_before_rename(tmp_path) -> None:
    """Обрыв между DROP TABLE likes и RENAME likes_v2."""
    path = tmp_path / "state.db"
    make_v1(path)
    run_sql(
        path,
        "CREATE TABLE likes_v2 (track_key TEXT PRIMARY KEY, provider TEXT, "
        "track_id TEXT NOT NULL, title TEXT, artists TEXT, updated_at REAL NOT NULL)",
        "INSERT INTO likes_v2 SELECT 'yandex:' || track_id, 'yandex', track_id, "
        "title, artists, updated_at FROM likes",
        "DROP TABLE likes",
    )

    assert_migrated(path)


def test_failed_migration_rolls_back_wholly(tmp_path) -> None:
    """Сбой посреди миграции: ни колонок, ни версии — база как до попытки.

    Несовместимая likes_v2 — точка сбоя после ALTER history. После её
    ручного удаления повторный запуск обязан довести миграцию до конца.
    """
    path = tmp_path / "state.db"
    make_v1(path)
    run_sql(path, "CREATE TABLE likes_v2 (foo TEXT)")

    with pytest.raises((sqlite3.DatabaseError, NeuroWaveError)):
        Database(path)

    conn = sqlite3.connect(str(path))
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 1
        assert conn.execute("SELECT track_id FROM likes").fetchall() == [("777",)]
    finally:
        conn.close()
    assert "provider" not in columns(path, "history")
    assert "track_key" not in columns(path, "history")

    run_sql(path, "DROP TABLE likes_v2")
    assert_migrated(path)


# --- п.5: битая база --------------------------------------------------------


def test_corrupt_database_quarantined_and_recreated(tmp_path) -> None:
    path = tmp_path / "state.db"
    garbage = b"this is not a sqlite database" * 100
    path.write_bytes(garbage)
    (tmp_path / "state.db-wal").write_bytes(b"stale wal")

    db = Database(path)
    try:
        assert db.schema_version == 2
        backup = db.quarantined_path
        assert backup is not None
        assert backup.exists()
        assert backup.read_bytes() == garbage  # не удалён, а отложен
        assert "corrupt" in backup.name
        assert any(ch.isdigit() for ch in backup.name)  # дата/время в имени
        # WAL битой базы не должен применяться к новой.
        assert not (tmp_path / "state.db-wal").exists() or (
            tmp_path / "state.db-wal"
        ).read_bytes() != b"stale wal"
        db.set_setting("volume", 42)
        assert db.get_setting("volume") == 42
    finally:
        db.close()

    # Следующий запуск здоровой базы ничего больше не откладывает.
    backups_before = sorted(p.name for p in tmp_path.glob("*.corrupt-*"))
    db = Database(path)
    try:
        assert db.quarantined_path is None
        assert db.get_setting("volume") == 42
    finally:
        db.close()
    assert sorted(p.name for p in tmp_path.glob("*.corrupt-*")) == backups_before


def test_empty_file_is_not_quarantined(tmp_path) -> None:
    path = tmp_path / "state.db"
    path.write_bytes(b"")

    db = Database(path)
    try:
        assert db.schema_version == 2
        assert db.quarantined_path is None
    finally:
        db.close()
    assert list(tmp_path.glob("*.corrupt-*")) == []


def test_newer_schema_is_not_quarantined(tmp_path) -> None:
    path = tmp_path / "state.db"
    make_v1(path)
    run_sql(path, "PRAGMA user_version = 99")

    with pytest.raises(NeuroWaveError):
        Database(path)
    assert list(tmp_path.glob("*.corrupt-*")) == []


def test_login_available_with_corrupt_database(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setenv("NEUROWAVE_HOME", str(tmp_path))
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True)
    (data_dir / "state.db").write_bytes(b"garbage" * 200)

    code = main(["--provider", "local", "login"])

    captured = capsys.readouterr()
    assert code == 0
    assert "поврежден" in captured.err
    assert "corrupt" in captured.err  # куда отложили битый файл
    assert "file is not a database" not in captured.err
    assert "Traceback" not in captured.err
    assert list(data_dir.glob("state.db.corrupt-*"))


def test_truncated_database_quarantined(tmp_path) -> None:
    path = tmp_path / "state.db"
    db = Database(path)
    db.set_setting("volume", 42)
    db.close()
    data = path.read_bytes()
    path.write_bytes(data[:100])  # заголовок цел, страницы отрезаны
    for suffix in ("-wal", "-shm"):
        sidecar = tmp_path / f"state.db{suffix}"
        if sidecar.exists():
            sidecar.unlink()

    db = Database(path)
    try:
        assert db.schema_version == 2
        assert db.quarantined_path is not None
        assert db.quarantined_path.read_bytes() == data[:100]
    finally:
        db.close()


def test_missing_tables_in_current_schema_repaired(tmp_path) -> None:
    """Версия 2, но таблиц нет: чиним на месте, историю не теряем."""
    path = tmp_path / "state.db"
    make_v1(path)
    assert_migrated(path)
    run_sql(path, "DROP TABLE likes", "DROP TABLE queue_state", "DROP TABLE settings")

    db = Database(path)
    try:
        assert db.schema_version == 2
        assert db.quarantined_path is None
        assert [track.key for track in db.recent_tracks(limit=5)] == ["yandex:777"]
        assert db.liked_ids() == set()
        assert db.load_queue() is None
    finally:
        db.close()
    assert list(tmp_path.glob("*.corrupt-*")) == []


def test_lock_and_permission_errors_are_not_corruption() -> None:
    """Заблокированную/недоступную базу откладывать в сторону нельзя."""
    from neurowave.storage.db import _is_corruption

    for code, message in [(5, "database is locked"), (8, "attempt to write a readonly database"), (14, "unable to open database file")]:
        exc = sqlite3.OperationalError(message)
        exc.sqlite_errorcode = code
        assert _is_corruption(exc) is False
    for code, message in [(11, "database disk image is malformed"), (26, "file is not a database")]:
        exc = sqlite3.DatabaseError(message)
        exc.sqlite_errorcode = code
        assert _is_corruption(exc) is True
