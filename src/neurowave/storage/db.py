"""SQLite для истории, лайков, снимка очереди и настроек.

Схема версионируется через ``PRAGMA user_version``; вся миграция вместе с
номером версии выполняется в одной транзакции, чтобы не оставить наполовину
обновлённую базу. Частично применённая миграция прежних версий (колонки уже
добавлены, версия ещё старая) доводится до конца, а не падает на
``duplicate column name`` при каждом запуске.

Повреждённый файл базы не роняет приложение: он откладывается рядом с
суффиксом ``.corrupt-<дата-время>`` (не удаляется), создаётся новая база,
а путь к отложенному файлу доступен как ``Database.quarantined_path``.

С версии 2 история и лайки хранят **квалифицированный** ключ
``provider:track_id``: без него «123» из разных сервисов — один и тот же трек.
Старые строки версии 1 помечаются провайдером ``yandex`` (других тогда не было).
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping

from ..domain import Track
from ..errors import NeuroWaveError

log = logging.getLogger(__name__)

SCHEMA_VERSION = 2

# SQLITE_CORRUPT / SQLITE_NOTADB: именно повреждение файла, а не блокировка,
# права доступа или нехватка места (их откладывать в сторону нельзя).
_CORRUPTION_CODES = {11, 26}


class _CorruptDatabase(Exception):
    """Файл базы повреждён (в т.ч. по результату ``PRAGMA quick_check``)."""


def _is_corruption(exc: BaseException) -> bool:
    if isinstance(exc, _CorruptDatabase):
        return True
    if not isinstance(exc, sqlite3.DatabaseError):
        return False
    code = getattr(exc, "sqlite_errorcode", None)
    if code is not None:
        return (code & 0xFF) in _CORRUPTION_CODES
    message = str(exc).lower()
    return "not a database" in message or "malformed" in message


_SCHEMA_V1 = """
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS history (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    track_id  TEXT NOT NULL,
    title     TEXT NOT NULL,
    artists   TEXT NOT NULL,
    played_at REAL NOT NULL,
    finished  INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_history_played_at ON history(played_at);
CREATE TABLE IF NOT EXISTS likes (
    track_id   TEXT PRIMARY KEY,
    title      TEXT,
    artists    TEXT,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS queue_state (
    id         INTEGER PRIMARY KEY CHECK (id = 1),
    payload    TEXT NOT NULL,
    updated_at REAL NOT NULL
);
"""

# v2: квалифицированные ключи. Таблица likes перестраивается, потому что её
# первичный ключ был сырым track_id. Шаги миграции — в ``_migrate_to_v2``:
# каждый проверяет, не сделан ли он уже прерванным обновлением.
_LIKES_V2_DDL = """
CREATE TABLE likes_v2 (
    track_key  TEXT PRIMARY KEY,
    provider   TEXT,
    track_id   TEXT NOT NULL,
    title      TEXT,
    artists    TEXT,
    updated_at REAL NOT NULL
)
"""


class Database:
    def __init__(self, path: Path | str, *, recover_corrupt: bool = True):
        # recover_corrupt=False — только диагностика (bug-report): битая база
        # должна дать диагноз, а не молча пересоздаться при сборе отчёта.
        self._path = Path(path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        #: Куда отложен повреждённый файл, если база была пересоздана.
        self.quarantined_path: Path | None = None
        try:
            self._conn = self._open()
        except BaseException as exc:
            if not recover_corrupt or not _is_corruption(exc):
                raise
            self.quarantined_path = self._quarantine()
            try:
                self._conn = self._open()
            except BaseException as retry_exc:
                raise NeuroWaveError(
                    f"База данных повреждена и отложена в {self.quarantined_path}, "
                    f"но создать новую базу {self._path} не удалось: {retry_exc}"
                ) from retry_exc
            log.warning(
                "База данных повреждена и отложена в %s; создана новая база %s",
                self.quarantined_path,
                self._path,
            )

    def _open(self) -> sqlite3.Connection:
        # Историю пишет и главный поток, и поток автоперехода трека/MPRIS:
        # соединение общее, но доступ к нему сериализован блокировкой.
        conn = sqlite3.connect(str(self._path), timeout=5.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        self._conn = conn
        try:
            # Повреждённый файл отказывает уже на PRAGMA, а не на миграции.
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            # Битые страницы могут не мешать PRAGMA и миграции текущей версии,
            # а всплыть позже технической ошибкой в любой команде.
            row = conn.execute("PRAGMA quick_check").fetchone()
            if row is None or str(row[0]).lower() != "ok":
                raise _CorruptDatabase(
                    f"quick_check: {row[0] if row is not None else 'нет результата'}"
                )
            self._migrate()
        except BaseException:
            # Конструктор не вернул объект — закрыть соединение некому.
            conn.close()
            raise
        return conn

    def _quarantine(self) -> Path:
        """Отложить повреждённый файл (и его WAL/SHM) в сторону, не удаляя."""
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        candidate = self._path.with_name(f"{self._path.name}.corrupt-{stamp}")
        suffix = 1
        while candidate.exists():
            candidate = self._path.with_name(
                f"{self._path.name}.corrupt-{stamp}-{suffix}"
            )
            suffix += 1
        try:
            if self._path.exists():
                self._path.rename(candidate)
            # WAL/SHM битой базы нельзя оставлять новой: она применила бы чужие
            # страницы. Откладываем рядом с тем же суффиксом.
            for sidecar_suffix in ("-wal", "-shm", "-journal"):
                sidecar = Path(f"{self._path}{sidecar_suffix}")
                if sidecar.exists():
                    sidecar.rename(Path(f"{candidate}{sidecar_suffix}"))
        except OSError as exc:
            raise NeuroWaveError(
                f"База данных {self._path} повреждена, но отложить её в сторону "
                f"не удалось: {exc}. Переместите файл вручную и запустите снова."
            ) from exc
        return candidate

    @property
    def path(self) -> Path:
        return self._path

    @property
    def schema_version(self) -> int:
        with self._lock:
            return int(self._conn.execute("PRAGMA user_version").fetchone()[0])

    def _migrate(self) -> None:
        version = self.schema_version
        if version > SCHEMA_VERSION:
            raise NeuroWaveError(
                f"База создана более новой версией приложения (schema {version})"
            )
        if version == SCHEMA_VERSION and self._schema_complete():
            return
        # Одна транзакция на всю миграцию вместе с номером версии:
        # executescript здесь нельзя — он сам коммитит перед выполнением,
        # и обрыв оставлял колонки без новой версии (duplicate column
        # на каждом следующем запуске).
        self._conn.execute("BEGIN IMMEDIATE")
        try:
            # IF NOT EXISTS: чинит и частично созданную схему v1.
            self._execute_script(_SCHEMA_V1)
            self._migrate_to_v2()
            self._conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            self._conn.commit()
        except BaseException:
            self._conn.rollback()
            raise

    def _schema_complete(self) -> bool:
        """Все таблицы и ключевые колонки текущей версии на месте.

        Версия 2 при отсутствующих таблицах (ручная правка, сбой ФС) иначе
        всплывала бы технической ошибкой в первой же команде; миграция
        ниже пересоздаёт недостающее, не трогая уцелевшие данные.
        """
        required = {
            "settings": {"key", "value"},
            "history": {"track_id", "provider", "track_key"},
            "likes": {"track_key", "track_id"},
            "queue_state": {"id", "payload"},
        }
        return all(columns <= self._columns(table) for table, columns in required.items())

    def _execute_script(self, script: str) -> None:
        """Выполнить скрипт по одному оператору, не выходя из транзакции."""
        buffer = ""
        for line in script.splitlines(keepends=True):
            buffer += line
            if sqlite3.complete_statement(buffer):
                self._conn.execute(buffer)
                buffer = ""
        if buffer.strip():
            self._conn.execute(buffer)

    def _columns(self, table: str) -> set[str]:
        return {
            str(row[1]) for row in self._conn.execute(f"PRAGMA table_info({table})")
        }

    def _migrate_to_v2(self) -> None:
        """v1 -> v2 идемпотентно: каждый шаг пропускает уже сделанное."""
        history = self._columns("history")
        if "track_id" not in history:
            raise NeuroWaveError(
                "Схема базы не распознана: в таблице history нет track_id; "
                "миграция отменена, база не изменена"
            )
        if "provider" not in history:
            self._conn.execute("ALTER TABLE history ADD COLUMN provider TEXT")
        if "track_key" not in history:
            self._conn.execute("ALTER TABLE history ADD COLUMN track_key TEXT")
        self._conn.execute(
            "UPDATE history SET "
            "track_key = COALESCE(track_key, COALESCE(provider, 'yandex') || ':' || track_id), "
            "provider = COALESCE(provider, 'yandex')"
        )
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_history_track_key ON history(track_key)"
        )

        likes = self._columns("likes")
        likes_v2 = self._columns("likes_v2")
        if "track_key" in likes:
            # Перестройка уже завершена прежним запуском; осталась только
            # версия схемы. Забытая likes_v2 сливается и убирается.
            if likes_v2:
                if "track_key" not in likes_v2:
                    raise NeuroWaveError(
                        "Схема базы не распознана: таблица likes_v2 несовместима; "
                        "миграция отменена, база не изменена"
                    )
                self._conn.execute(
                    "INSERT OR IGNORE INTO likes"
                    "(track_key, provider, track_id, title, artists, updated_at) "
                    "SELECT track_key, provider, track_id, title, artists, updated_at "
                    "FROM likes_v2"
                )
                self._conn.execute("DROP TABLE likes_v2")
            return
        if "track_id" not in likes:
            raise NeuroWaveError(
                "Схема базы не распознана: в таблице likes нет track_id; "
                "миграция отменена, база не изменена"
            )
        if not likes_v2:
            self._conn.execute(_LIKES_V2_DDL)
        elif "track_key" not in likes_v2:
            raise NeuroWaveError(
                "Схема базы не распознана: таблица likes_v2 несовместима; "
                "миграция отменена, база не изменена"
            )
        self._conn.execute(
            "INSERT OR IGNORE INTO likes_v2"
            "(track_key, provider, track_id, title, artists, updated_at) "
            "SELECT 'yandex:' || track_id, 'yandex', track_id, title, artists, updated_at "
            "FROM likes"
        )
        self._conn.execute("DROP TABLE likes")
        self._conn.execute("ALTER TABLE likes_v2 RENAME TO likes")

    # --- служебные значения -------------------------------------------
    # Пользовательские настройки живут только в settings.json (ConfigStore).
    # Таблица ``settings`` оставлена без миграции: её читают миграция старых
    # данных и откат на прежнюю версию, а под ключ-значение пойдут служебные
    # данные ядра (не настройки). Новым кодом настройки сюда не писать.
    def get_setting(self, key: str, default: Any = None) -> Any:
        with self._lock:
            row = self._conn.execute(
                "SELECT value FROM settings WHERE key = ?", (key,)
            ).fetchone()
        if row is None:
            return default
        try:
            return json.loads(row["value"])
        except json.JSONDecodeError:
            return default

    def set_setting(self, key: str, value: Any) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO settings(key, value) VALUES(?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, json.dumps(value, ensure_ascii=False)),
            )

    # --- история ------------------------------------------------------
    def record_play(self, track: Track, played_at: float | None = None) -> int:
        with self._lock, self._conn:
            cursor = self._conn.execute(
                "INSERT INTO history(track_id, provider, track_key, title, artists, played_at) "
                "VALUES(?, ?, ?, ?, ?, ?)",
                (
                    track.id,
                    track.provider,
                    track.key,
                    track.title,
                    ", ".join(track.artists),
                    float(played_at if played_at is not None else time.time()),
                ),
            )
        # INSERT всегда выставляет lastrowid; None бывает только у запросов без вставки.
        assert cursor.lastrowid is not None
        return int(cursor.lastrowid)

    def mark_finished(self, history_id: int, finished: bool = True) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "UPDATE history SET finished = ? WHERE id = ?",
                (1 if finished else 0, int(history_id)),
            )

    def recent_tracks(self, limit: int = 20) -> list[Track]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT track_id, provider, title, artists FROM history "
                "GROUP BY track_key ORDER BY MAX(played_at) DESC LIMIT ?",
                (max(0, int(limit)),),
            ).fetchall()
        return [
            Track(
                id=str(row["track_id"]),
                title=row["title"] or "Без названия",
                artists=tuple(filter(None, (row["artists"] or "").split(", "))),
                provider=row["provider"],
            )
            for row in rows
        ]

    # --- лайки --------------------------------------------------------
    def like(self, track: Track, updated_at: float | None = None) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO likes(track_key, provider, track_id, title, artists, updated_at) "
                "VALUES(?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(track_key) DO UPDATE SET title=excluded.title, "
                "artists=excluded.artists, updated_at=excluded.updated_at",
                (
                    track.key,
                    track.provider,
                    track.id,
                    track.title,
                    ", ".join(track.artists),
                    float(updated_at if updated_at is not None else time.time()),
                ),
            )

    def unlike(self, track_key: str) -> None:
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM likes WHERE track_key = ?", (track_key,))

    def liked_ids(self) -> set[str]:
        with self._lock:
            rows = self._conn.execute("SELECT track_key FROM likes").fetchall()
        return {str(row["track_key"]) for row in rows}

    def is_liked(self, track_key: str) -> bool:
        with self._lock:
            row = self._conn.execute(
                "SELECT 1 FROM likes WHERE track_key = ?", (track_key,)
            ).fetchone()
        return row is not None

    # --- очередь ------------------------------------------------------
    def save_queue(self, snapshot: Mapping[str, Any]) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO queue_state(id, payload, updated_at) VALUES(1, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET payload=excluded.payload, "
                "updated_at=excluded.updated_at",
                (json.dumps(snapshot, ensure_ascii=False), time.time()),
            )

    def load_queue(self) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT payload FROM queue_state WHERE id = 1"
            ).fetchone()
        if row is None:
            return None
        try:
            data = json.loads(row["payload"])
        except json.JSONDecodeError:
            return None
        return data if isinstance(data, dict) else None

    def close(self) -> None:
        with self._lock:
            self._conn.close()
