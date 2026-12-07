"""Отмена загрузки в кеш: временный файл удалён, запись не создана, сервер закрыт."""

from __future__ import annotations

import contextlib
import http.server
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest

from neurowave.errors import CacheError
from neurowave.storage.cache import (
    DOWNLOAD_CHUNK,
    CacheCancelled,
    MediaCache,
    download_to_cache,
)

PAYLOAD = b"z" * (DOWNLOAD_CHUNK * 4)


@contextlib.contextmanager
def serve(payload: bytes) -> Iterator[str]:
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 - имя из http.server
            self.send_response(200)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            try:
                self.wfile.write(payload)
            except OSError:
                pass

        def log_message(self, *args: object) -> None:
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/track"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(5)


class CancelAfter(threading.Event):
    """Событие, которое «взводится» после заданного числа проверок."""

    def __init__(self, checks_before_cancel: int) -> None:
        super().__init__()
        self._left = checks_before_cancel

    def is_set(self) -> bool:
        if self._left <= 0:
            return True
        self._left -= 1
        return False


def _assert_clean(directory: Path, cache: MediaCache) -> None:
    assert not list(directory.glob(".part-*"))
    assert not cache.has("k")
    assert cache.get("k") is None
    assert cache.stats().count == 0


def test_cancelled_is_a_cache_error() -> None:
    assert issubclass(CacheCancelled, CacheError)


def test_cancel_before_first_chunk(tmp_path: Path) -> None:
    cache = MediaCache(tmp_path / "c", quota_bytes=10**9)
    cancel = threading.Event()
    cancel.set()
    with serve(PAYLOAD) as url:
        with pytest.raises(CacheCancelled, match="Загрузка в кеш отменена"):
            download_to_cache(cache, "k", url, timeout=5, cancel=cancel)
    _assert_clean(tmp_path / "c", cache)


def test_cancel_in_the_middle_of_download(tmp_path: Path) -> None:
    cache = MediaCache(tmp_path / "c", quota_bytes=10**9)
    cancel = CancelAfter(2)  # два чанка прочитаны, перед третьим — отмена
    with serve(PAYLOAD) as url:
        with pytest.raises(CacheCancelled):
            download_to_cache(cache, "k", url, timeout=5, cancel=cancel)
    _assert_clean(tmp_path / "c", cache)


def test_cancel_after_last_chunk_still_wins_over_put(tmp_path: Path) -> None:
    cache = MediaCache(tmp_path / "c", quota_bytes=10**9)
    # 4 чанка + проверка перед чтением «пустого» чанка = 5 проверок; отмена на шестой (после цикла)
    cancel = CancelAfter(5)
    with serve(PAYLOAD) as url:
        with pytest.raises(CacheCancelled):
            download_to_cache(cache, "k", url, timeout=5, cancel=cancel)
    _assert_clean(tmp_path / "c", cache)


def test_without_cancel_download_is_unchanged(tmp_path: Path) -> None:
    cache = MediaCache(tmp_path / "c", quota_bytes=10**9)
    with serve(PAYLOAD) as url:
        path = download_to_cache(cache, "k", url, timeout=5)
    assert path.stat().st_size == len(PAYLOAD)
    assert cache.has("k")


def test_unset_event_does_not_interfere(tmp_path: Path) -> None:
    cache = MediaCache(tmp_path / "c", quota_bytes=10**9)
    with serve(PAYLOAD) as url:
        path = download_to_cache(cache, "k", url, timeout=5, cancel=threading.Event())
    assert path.stat().st_size == len(PAYLOAD)
