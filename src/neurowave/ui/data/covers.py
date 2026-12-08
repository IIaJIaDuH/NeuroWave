"""Обложки треков: адрес, проверка источников, дисковый кеш и загрузка. Без Qt.

Всё здесь блокирующее (сеть, диск): звать только из рабочего потока загрузчика
(:class:`~neurowave.ui.data.loader.Loader`), GUI-поток такие вызовы не делает.

Разрешены только два источника: ``https`` с хостом из белого списка провайдера
и ``file://`` внутри корня локальной библиотеки. Запрос несёт лишь заголовок
``User-Agent`` — без токена, cookie и ``Authorization``.
"""

from __future__ import annotations

import hashlib
import logging
import os
import tempfile
import urllib.request
from contextlib import suppress
from http.client import HTTPMessage
from pathlib import Path
from typing import IO, Any, Callable
from urllib.parse import SplitResult, unquote, urlsplit

from neurowave import USER_AGENT

log = logging.getLogger(__name__)

MAX_COVER_BYTES = 2 * 1024 * 1024  # больше — ответ не принимается
DISK_LIMIT_BYTES = 64 * 1024 * 1024  # суммарный предел кеша на диске
DEFAULT_TIMEOUT = 5.0
MAX_REDIRECTS = 3

_HTTPS_PORT = 443
_DIGEST_SIZE = 32  # SHA-256 в начале каждого файла кеша
_MAX_FILE_BYTES = MAX_COVER_BYTES + _DIGEST_SIZE
_CHUNK = 64 * 1024
_CACHE_SUFFIX = ".img"
_TEMP_PREFIX = ".tmp-"
_TEMP_SUFFIX = ".part"

Opener = Callable[[urllib.request.Request, float], Any]


def cover_url_for(track_cover: str | None, size: int) -> str | None:
    """Подставить размер вместо маркера ``%%``: ``200x200``, ``400x400``.

    Пустой или отсутствующий адрес даёт ``None`` (заглушка).
    """
    if size <= 0:
        raise ValueError("size must be positive")
    if not track_cover:
        return None
    return track_cover.replace("%%", f"{size}x{size}")


def is_allowed(url: str, hosts: frozenset[str], local_root: Path | None) -> bool:
    """Можно ли загружать ``url``.

    ``https`` — хост ровно из ``hosts`` (имена в нижнем регистре), без ``user@``,
    порт не указан или 443. ``file://`` — путь после ``resolve()`` лежит внутри
    ``local_root``. Любой другой вид адреса или ошибка разбора — ``False``.
    """
    try:
        parts = urlsplit(url)
        scheme = parts.scheme.lower()
        if scheme == "https":
            return _is_allowed_https(parts, hosts)
        if scheme == "file":
            return _is_allowed_file(parts, local_root)
    except (ValueError, OSError, RuntimeError):
        return False
    return False


def _is_allowed_https(parts: SplitResult, hosts: frozenset[str]) -> bool:
    if "@" in parts.netloc:
        return False
    host = parts.hostname
    if not host or host not in hosts:
        return False
    return parts.port in (None, _HTTPS_PORT)


def _is_allowed_file(parts: SplitResult, local_root: Path | None) -> bool:
    if local_root is None or parts.netloc not in ("", "localhost"):
        return False
    path = _file_path(parts)
    return path.resolve().is_relative_to(local_root.resolve())


def _file_path(parts: SplitResult) -> Path:
    return Path(unquote(parts.path))


def _read_bounded(reader: Any) -> bytes | None:
    """Прочитать не больше ``MAX_COVER_BYTES + 1`` байт; больше лимита — ``None``."""
    chunks: list[bytes] = []
    total = 0
    while total <= MAX_COVER_BYTES:
        chunk = reader.read(min(_CHUNK, MAX_COVER_BYTES + 1 - total))
        if not chunk:
            break
        chunks.append(chunk)
        total += len(chunk)
    if total > MAX_COVER_BYTES:
        return None
    return b"".join(chunks)


def _remove_quietly(path: Path | str) -> None:
    with suppress(OSError):
        Path(path).unlink(missing_ok=True)


class CoverStore:
    """Дисковый кеш байтов обложек: ``<directory>/<sha256(url)>.img``.

    Каждый файл — 32 байта SHA-256 от данных, затем сами данные; несовпадение
    суммы означает повреждение, и файл удаляется. Предел ``limit`` относится к
    сумме размеров всех ``.img``; при превышении удаляются файлы с самым
    старым временем доступа (``get`` обновляет его через ``os.utime``).
    """

    def __init__(self, directory: Path, limit: int = DISK_LIMIT_BYTES) -> None:
        self._directory = Path(directory)
        self._limit = int(limit)

    def _path(self, url: str) -> Path:
        digest = hashlib.sha256(url.encode("utf-8")).hexdigest()
        return self._directory / f"{digest}{_CACHE_SUFFIX}"

    def get(self, url: str) -> bytes | None:
        """Данные из кеша или ``None``; битый файл удаляется и считается промахом."""
        path = self._path(url)
        try:
            if not path.is_file():
                return None
            raw = path.read_bytes() if path.stat().st_size <= _MAX_FILE_BYTES else b""
        except OSError as exc:
            log.debug("кеш обложки не прочитан: %s", type(exc).__name__)
            _remove_quietly(path)
            return None
        data = raw[_DIGEST_SIZE:]
        if len(data) == 0 or hashlib.sha256(data).digest() != raw[:_DIGEST_SIZE]:
            log.debug("битый файл кеша обложки удалён")
            _remove_quietly(path)
            return None
        self._touch(path)
        return data

    def put(self, url: str, data: bytes) -> None:
        """Атомарно записать данные (временный файл + ``os.replace``).

        Пустые данные и данные больше ``MAX_COVER_BYTES`` не сохраняются.
        Ошибки диска не пробрасываются.
        """
        if not data or len(data) > MAX_COVER_BYTES:
            return
        payload = hashlib.sha256(data).digest() + data
        if len(payload) > self._limit:
            return
        path = self._path(url)
        temp_name: str | None = None
        stored = False
        try:
            self._directory.mkdir(parents=True, exist_ok=True)
            fd, temp_name = tempfile.mkstemp(dir=self._directory, prefix=_TEMP_PREFIX, suffix=_TEMP_SUFFIX)
            os.close(fd)
            with open(temp_name, "wb") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_name, path)
            temp_name = None
            stored = True
        except OSError as exc:
            log.debug("обложка не сохранена в кеш: %s", type(exc).__name__)
        finally:
            if temp_name is not None:
                _remove_quietly(temp_name)
        if stored:
            self.prune()

    def prune(self) -> None:
        """Удалить самые давно использованные файлы, пока сумма не станет ≤ предела."""
        try:
            candidates = list(self._directory.glob(f"*{_CACHE_SUFFIX}"))
        except OSError:
            return
        entries: list[tuple[int, int, Path]] = []
        for path in candidates:
            try:
                stat = path.stat()
            except OSError:
                continue
            entries.append((stat.st_mtime_ns, stat.st_size, path))
        total = sum(size for _, size, _ in entries)
        if total <= self._limit:
            return
        entries.sort(key=lambda item: item[0])
        for _mtime, size, path in entries:
            if total <= self._limit:
                break
            _remove_quietly(path)
            total -= size

    @staticmethod
    def _touch(path: Path) -> None:
        with suppress(OSError):
            os.utime(path, None)


class _AllowedRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Редирект только на разрешённый https-хост; число редиректов ограничено."""

    max_redirections = MAX_REDIRECTS

    def __init__(self, hosts: frozenset[str]) -> None:
        super().__init__()
        self._hosts = hosts

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: HTTPMessage,
        newurl: str,
    ) -> urllib.request.Request | None:
        if not is_allowed(newurl, self._hosts, None):
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class CoverFetcher:
    """Получить байты обложки: кеш, затем файл или сеть, затем снова кеш.

    ``opener(request, timeout)`` возвращает объект с ``read(n)``, ``status`` и
    ``close()``. По умолчанию — ``urllib`` с :class:`_AllowedRedirectHandler`.
    """

    def __init__(
        self,
        store: CoverStore,
        hosts: frozenset[str],
        local_root: Path | None,
        opener: Opener | None = None,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        self._store = store
        self._hosts = frozenset(hosts)
        self._local_root = local_root
        self._timeout = float(timeout)
        if opener is None:
            urlopen = urllib.request.build_opener(_AllowedRedirectHandler(self._hosts))

            def default_opener(request: urllib.request.Request, timeout_s: float) -> Any:
                return urlopen.open(request, timeout=timeout_s)

            self._opener: Opener = default_opener
        else:
            self._opener = opener

    def fetch(self, url: str) -> bytes | None:
        """Байты обложки или ``None`` при любом отказе (запрещённый адрес, сеть, размер, диск)."""
        if not is_allowed(url, self._hosts, self._local_root):
            return None
        if urlsplit(url).scheme.lower() == "file":
            # Локальная обложка уже на диске: копия в кеше не нужна и после
            # замены cover.jpg показывала бы старую картинку.
            return self._read_local(url)
        cached = self._store.get(url)
        if cached is not None:
            return cached
        data = self._download(url)
        if data is None:
            return None
        self._store.put(url, data)
        return data

    def _read_local(self, url: str) -> bytes | None:
        if self._local_root is None:
            return None
        try:
            path = _file_path(urlsplit(url)).resolve()
            if not path.is_relative_to(self._local_root.resolve()) or not path.is_file():
                return None
            if path.stat().st_size > MAX_COVER_BYTES:
                return None
            with path.open("rb") as handle:
                data = _read_bounded(handle)
        except OSError as exc:
            log.info("локальная обложка не прочитана: %s", type(exc).__name__)
            return None
        return data or None

    def _download(self, url: str) -> bytes | None:
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT}, method="GET")
        try:
            response = self._opener(request, self._timeout)
        except Exception as exc:
            log.info("обложка не загружена: %s", type(exc).__name__)
            return None
        try:
            if getattr(response, "status", None) != 200:
                return None
            data = _read_bounded(response)
        except Exception as exc:
            log.info("обложка не прочитана: %s", type(exc).__name__)
            return None
        finally:
            _close_quietly(response)
        return data or None


def _close_quietly(response: Any) -> None:
    close = getattr(response, "close", None)
    if callable(close):
        with suppress(Exception):
            close()


__all__ = [
    "DISK_LIMIT_BYTES",
    "MAX_COVER_BYTES",
    "CoverFetcher",
    "CoverStore",
    "cover_url_for",
    "is_allowed",
]
