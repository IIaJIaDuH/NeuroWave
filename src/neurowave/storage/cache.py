"""Ограниченный дисковый кеш: LRU + TTL + квота.

Кеш — только техническая буферизация прослушивания. Он не является
офлайн-библиотекой и не должен хранить контент дольше разрешённого срока.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import shutil
import tempfile
import threading
import time
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable, Iterator

from .. import USER_AGENT
from ..errors import CacheError

INDEX_NAME = ".index.json"
LOCK_NAME = ".index.lock"

try:  # POSIX: блокировка между процессами; на других платформах — только потоки
    import fcntl
except ImportError:  # pragma: no cover
    fcntl = None  # type: ignore[assignment]
#: Предел одного трека в кеше независимо от квоты: hi-res FLAC укладывается,
#: а ошибочный бесконечный поток не забьёт диск целиком.
MAX_TRACK_BYTES = 512 * 1024**2
DOWNLOAD_CHUNK = 256 * 1024


@dataclass(frozen=True)
class CacheStats:
    count: int
    bytes_used: int
    quota_bytes: int

    @property
    def megabytes_used(self) -> float:
        return round(self.bytes_used / 1024**2, 1)

    @property
    def megabytes_quota(self) -> float:
        return round(self.quota_bytes / 1024**2, 1)


@dataclass(frozen=True)
class DiskShortage:
    """Свободного места меньше, чем квота кеша."""

    free_bytes: int
    quota_bytes: int


def disk_shortage(directory: Path | str, quota_bytes: int, used_bytes: int = 0) -> DiskShortage | None:
    """Нехватка места под квоту кеша или ``None``.

    Проверяется диск ближайшего существующего предка ``directory`` (каталога
    кеша может ещё не быть). ``used_bytes`` — что уже занимает кеш: при
    вытеснении это место освободится, поэтому нехваткой не считается.
    ``None`` при квоте 0, достаточном месте или ошибке чтения диска.
    """
    if quota_bytes <= 0:
        return None
    try:
        probe = Path(directory)
        while not probe.exists() and probe.parent != probe:
            probe = probe.parent
        free = shutil.disk_usage(probe).free
    except OSError:
        return None
    if free + max(0, used_bytes) >= quota_bytes:
        return None
    return DiskShortage(free_bytes=free, quota_bytes=quota_bytes)


def shortage_text(shortage: DiskShortage) -> str:
    """Строка для пользователя: «свободно 3.2 ГБ — меньше квоты кеша 5 ГБ»."""
    return (
        f"свободно {_gigabytes(shortage.free_bytes)} ГБ — "
        f"меньше квоты кеша {_gigabytes(shortage.quota_bytes)} ГБ"
    )


def _gigabytes(value: int) -> str:
    text = f"{value / 1024**3:.1f}"
    return text[:-2] if text.endswith(".0") else text


@dataclass
class _Entry:
    key: str
    filename: str
    size: int
    created_at: float
    last_used: float


class MediaCache:
    def __init__(
        self,
        directory: Path | str,
        quota_bytes: int = 2 * 1024**3,
        ttl_seconds: int = 7 * 24 * 3600,
        clock: Callable[[], float] = time.time,
    ):
        self._dir = Path(directory)
        self._dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._quota = max(0, int(quota_bytes))
        self._ttl = max(0, int(ttl_seconds))
        self._clock = clock
        self._entries: dict[str, _Entry] = {}
        self._index_file = self._dir / INDEX_NAME
        # Кешем пользуются основной поток (get, stats) и поток предзагрузки
        # (put_file): без блокировки словарь записей меняется во время обхода.
        self._lock = threading.RLock()
        self._lock_file = self._dir / LOCK_NAME
        self._depth = 0  # вложенность _locked(): файл блокируется один раз
        self._lock_fd: int | None = None
        with self._locked():
            pass  # _locked() читает индекс с диска
        self._remove_stale_parts()

    # --- публичное ----------------------------------------------------
    @property
    def directory(self) -> Path:
        return self._dir

    def has(self, key: str) -> bool:
        with self._locked():
            entry = self._entries.get(key)
            return entry is not None and not self._expired(entry)

    def get(self, key: str) -> Path | None:
        with self._locked():
            return self._get_locked(key)

    def _get_locked(self, key: str) -> Path | None:
        entry = self._entries.get(key)
        if entry is None:
            return None
        if self._expired(entry):
            self._drop(key)
            return None
        path = self._dir / entry.filename
        if not path.exists():
            self._drop(key)
            return None
        entry.last_used = self._clock()
        self._save_index()
        return path

    def put_bytes(self, key: str, data: bytes) -> Path:
        if not data:
            raise CacheError("Нельзя кешировать пустые данные")
        if len(data) > self._quota:
            raise CacheError("Трек больше разрешённой квоты кеша")
        fd, tmp_name = self.temp_file()
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
        except BaseException:
            _unlink_quietly(tmp_name)
            raise
        return self.put_file(key, tmp_name)

    def temp_file(self) -> tuple[int, str]:
        """Временный файл в каталоге кеша: из него ``put_file`` делает запись."""
        return tempfile.mkstemp(prefix=".part-", dir=str(self._dir))

    def put_file(self, key: str, tmp_path: Path | str) -> Path:
        """Принять готовый файл из каталога кеша (см. :meth:`temp_file`).

        Файл переносится атомарно (``os.replace``), без чтения в память.
        При отказе временный файл удаляется.
        """
        tmp = Path(tmp_path)
        try:
            size = tmp.stat().st_size
            if size <= 0:
                raise CacheError("Нельзя кешировать пустые данные")
            if size > self._quota:
                raise CacheError("Трек больше разрешённой квоты кеша")
            with self._locked():
                self._make_room(size, protect=key)
                filename = self._filename_for(key)
                path = self._dir / filename
                os.replace(tmp, path)
                now = self._clock()
                self._entries[key] = _Entry(
                    key=key,
                    filename=filename,
                    size=size,
                    created_at=now,
                    last_used=now,
                )
                self._save_index()
                return path
        except BaseException:
            _unlink_quietly(tmp)
            raise

    def store_file(self, key: str, source: Path | str) -> Path:
        source_path = Path(source)
        try:
            return self.put_bytes(key, source_path.read_bytes())
        except OSError as exc:
            raise CacheError(f"Не удалось прочитать {source_path}: {exc}") from exc

    def discard(self, key: str) -> bool:
        """Удалить запись и файл (например, если mpv не смог его прочитать)."""
        with self._locked():
            if key not in self._entries:
                return False
            self._drop(key)
            self._save_index()
            return True

    def evict_expired(self) -> int:
        with self._locked():
            return self._evict_expired_locked()

    def _evict_expired_locked(self) -> int:
        expired = [key for key, entry in self._entries.items() if self._expired(entry)]
        for key in expired:
            self._drop(key)
        if expired:
            self._save_index()
        return len(expired)

    def clear(self) -> None:
        with self._locked():
            self._clear_locked()

    def _clear_locked(self) -> None:
        for entry in list(self._entries.values()):
            try:
                (self._dir / entry.filename).unlink()
            except OSError:
                pass
        self._entries.clear()
        self._save_index()

    def stats(self) -> CacheStats:
        with self._locked():
            return CacheStats(
                count=len(self._entries),
                bytes_used=sum(entry.size for entry in self._entries.values()),
                quota_bytes=self._quota,
            )

    def set_quota(self, quota_bytes: int) -> None:
        with self._locked():
            self._quota = max(0, int(quota_bytes))
            self._evict_to_quota()
            self._save_index()

    # --- внутреннее ---------------------------------------------------
    def _expired(self, entry: _Entry) -> bool:
        if self._ttl <= 0:
            return False
        return self._clock() - entry.created_at > self._ttl

    def _drop(self, key: str) -> None:
        entry = self._entries.pop(key, None)
        if entry is None:
            return
        try:
            (self._dir / entry.filename).unlink()
        except OSError:
            pass

    def _filename_for(self, key: str) -> str:
        return hashlib.sha256(key.encode("utf-8")).hexdigest()[:40] + ".cache"

    def _make_room(self, incoming: int, protect: str) -> None:
        self._evict_expired_locked()
        total = sum(entry.size for entry in self._entries.values())
        if total + incoming <= self._quota:
            return
        for entry in sorted(
            (e for k, e in self._entries.items() if k != protect),
            key=lambda e: e.last_used,
        ):
            self._drop(entry.key)
            total -= entry.size
            if total + incoming <= self._quota:
                break

    def _evict_to_quota(self) -> None:
        total = sum(entry.size for entry in self._entries.values())
        if total <= self._quota:
            return
        for entry in sorted(self._entries.values(), key=lambda e: e.last_used):
            self._drop(entry.key)
            total -= entry.size
            if total <= self._quota:
                break

    def _remove_stale_parts(self, max_age: float = 3600.0) -> None:
        """Убрать недокачанные ``.part-*`` прошлых сессий (падение, kill)."""
        now = time.time()
        for part in self._dir.glob(".part-*"):
            try:
                if now - part.stat().st_mtime > max_age:
                    part.unlink()
            except OSError:
                continue

    @contextlib.contextmanager
    def _locked(self) -> Iterator[None]:
        """Замок потоков + flock между процессами, с перечитыванием индекса.

        Кешем пользуются одновременно несколько процессов: идущая сессия и
        ``neurowave cache clear`` в другом терминале. Индекс на диске —
        источник правды: под замком он перечитывается, а каждое изменение
        сразу записывается, поэтому чужие записи не теряются.
        """
        with self._lock:
            outermost = self._depth == 0
            if outermost:
                self._acquire_file_lock()
                self._entries = {}
                self._load_index()
            self._depth += 1
            try:
                yield
            finally:
                self._depth -= 1
                if outermost:
                    self._release_file_lock()

    def _acquire_file_lock(self) -> None:
        if fcntl is None:
            return
        try:
            fd = os.open(self._lock_file, os.O_RDWR | os.O_CREAT, 0o600)
        except OSError:
            return  # без файла блокировки кеш работает как раньше
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
        except OSError:
            os.close(fd)
            return
        self._lock_fd = fd

    def _release_file_lock(self) -> None:
        fd, self._lock_fd = self._lock_fd, None
        if fd is None:
            return
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)

    def _load_index(self) -> None:
        if not self._index_file.exists():
            return
        try:
            raw = json.loads(self._index_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        for item in raw.get("entries", []) if isinstance(raw, dict) else []:
            try:
                entry = _Entry(**item)
            except TypeError:
                continue
            path = self._dir / entry.filename
            if not path.exists():
                continue
            entry.size = int(entry.size) if entry.size else path.stat().st_size
            self._entries[entry.key] = entry

    def _save_index(self) -> None:
        payload: dict[str, Any] = {
            "version": 1,
            "entries": [asdict(entry) for entry in self._entries.values()],
        }
        fd, tmp_name = tempfile.mkstemp(prefix=".index-", dir=str(self._dir))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, ensure_ascii=False)
            os.replace(tmp_name, self._index_file)
        except BaseException:
            _unlink_quietly(tmp_name)
            raise


def _unlink_quietly(path: Path | str) -> None:
    try:
        os.unlink(path)
    except OSError:
        pass


class CacheCancelled(CacheError):
    """Загрузка в кеш отменена вызывающим (устаревшая предзагрузка)."""


def _raise_if_cancelled(cancel: threading.Event | None) -> None:
    if cancel is not None and cancel.is_set():
        raise CacheCancelled("Загрузка в кеш отменена")


def download_to_cache(
    cache: MediaCache,
    key: str,
    url: str,
    timeout: float = 20.0,
    max_bytes: int | None = None,
    cancel: threading.Event | None = None,
) -> Path:
    """Скачать поток в кеш (для предзагрузки следующего трека).

    Данные пишутся кусками во временный файл в каталоге кеша и переносятся
    атомарно: трек не держится в памяти целиком (FLAC — это десятки МБ).

    ``cancel`` проверяется перед каждым чтением и после цикла: взведённое
    событие прерывает загрузку с :class:`CacheCancelled`, а временный файл
    удаляется той же веткой, что и при любом другом отказе.
    """
    quota = cache.stats().quota_bytes
    limit = min(quota, MAX_TRACK_BYTES) if max_bytes is None else min(quota, max_bytes)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    fd, tmp_name = cache.temp_file()
    try:
        with os.fdopen(fd, "wb") as handle:
            try:
                with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
                    declared = response.headers.get("Content-Length") if response.headers else None
                    # Без объявленного размера полноту не проверить: такой
                    # ответ в кеш не кладём, трек сыграет напрямую из сети.
                    if not declared or not declared.isdigit():
                        raise CacheError(
                            "Сервер не объявил размер трека, в кеш не сохраняем"
                        )
                    expected = int(declared)
                    if expected > limit:
                        raise CacheError("Ответ больше разрешённого размера трека в кеше")
                    written = 0
                    while True:
                        _raise_if_cancelled(cancel)
                        chunk = response.read(DOWNLOAD_CHUNK)
                        if not chunk:
                            break
                        written += len(chunk)
                        if written > limit:
                            raise CacheError("Ответ больше разрешённого размера трека в кеше")
                        handle.write(chunk)
                    _raise_if_cancelled(cancel)
                    if written != expected:
                        # Обрыв сети: недокачанный файл не целый трек.
                        raise CacheError(
                            f"Загрузка оборвалась: получено {written} из {expected} байт"
                        )
            except OSError as exc:
                raise CacheError(f"Не удалось загрузить трек в кеш: {exc}") from exc
            handle.flush()
            os.fsync(handle.fileno())
    except BaseException:
        _unlink_quietly(tmp_name)
        raise
    return cache.put_file(key, tmp_name)
