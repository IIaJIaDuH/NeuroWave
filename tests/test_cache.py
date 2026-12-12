from __future__ import annotations

import pytest

from neurowave.errors import CacheError
from neurowave.storage.cache import MediaCache


class Clock:
    def __init__(self, now: float = 1_000.0):
        self.now = now

    def __call__(self) -> float:
        return self.now


def test_put_and_get(tmp_path):
    cache = MediaCache(tmp_path / "c", quota_bytes=100, ttl_seconds=3600)
    path = cache.put_bytes("key-1", b"0123456789")
    assert path.exists()
    assert cache.get("key-1") == path
    assert cache.has("key-1")
    assert cache.stats().count == 1
    assert cache.stats().bytes_used == 10


def test_ttl_expiry_removes_file(tmp_path):
    clock = Clock()
    cache = MediaCache(tmp_path / "c", quota_bytes=100, ttl_seconds=10, clock=clock)
    path = cache.put_bytes("key", b"data")
    clock.now += 11
    assert cache.get("key") is None
    assert not path.exists()
    assert cache.stats().count == 0


def test_quota_evicts_least_recently_used(tmp_path):
    cache = MediaCache(tmp_path / "c", quota_bytes=20, ttl_seconds=0)
    cache.put_bytes("a", b"a" * 10)
    cache.put_bytes("b", b"b" * 10)
    cache.get("a")  # a свежее b
    cache.put_bytes("c", b"c" * 10)
    assert cache.has("a")
    assert not cache.has("b")
    assert cache.has("c")
    assert cache.stats().bytes_used == 20


def test_oversized_object_rejected(tmp_path):
    cache = MediaCache(tmp_path / "c", quota_bytes=5)
    with pytest.raises(CacheError):
        cache.put_bytes("big", b"x" * 6)


def test_empty_data_rejected(tmp_path):
    cache = MediaCache(tmp_path / "c")
    with pytest.raises(CacheError):
        cache.put_bytes("empty", b"")


def test_index_survives_restart(tmp_path):
    directory = tmp_path / "c"
    cache = MediaCache(directory, quota_bytes=100)
    cache.put_bytes("key", b"payload")
    reopened = MediaCache(directory, quota_bytes=100)
    assert reopened.has("key")
    assert reopened.get("key") is not None


def test_clear_removes_everything(tmp_path):
    cache = MediaCache(tmp_path / "c", quota_bytes=100)
    cache.put_bytes("key", b"payload")
    cache.clear()
    assert cache.stats().count == 0
    assert cache.get("key") is None


def test_store_file(tmp_path):
    source = tmp_path / "input.bin"
    source.write_bytes(b"abc")
    cache = MediaCache(tmp_path / "c", quota_bytes=100)
    path = cache.store_file("from-file", source)
    assert path.read_bytes() == b"abc"


# --- R-05: кеш общий для основного потока и потока предзагрузки -----------
@pytest.mark.stress
def test_cache_survives_concurrent_writers_and_readers(tmp_path):
    import threading

    from tests.conftest import stress_iterations

    cache = MediaCache(tmp_path / "c", quota_bytes=64 * 1024, ttl_seconds=0)
    errors: list[BaseException] = []

    def writer(prefix: str) -> None:
        try:
            for index in range(stress_iterations(300)):
                cache.put_bytes(f"{prefix}-{index % 40}", b"x" * 1024)
        except BaseException as exc:  # pragma: no cover - диагностика гонки
            errors.append(exc)

    def reader() -> None:
        try:
            for index in range(stress_iterations(1500)):
                cache.get(f"a-{index % 40}")
                cache.stats()
                cache.has(f"b-{index % 40}")
        except BaseException as exc:  # pragma: no cover
            errors.append(exc)

    import sys

    threads = [threading.Thread(target=writer, args=(p,)) for p in "ab"]
    threads += [threading.Thread(target=reader) for _ in range(2)]
    previous = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)  # частое переключение потоков проявляет гонку
    try:
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
    finally:
        sys.setswitchinterval(previous)

    assert errors == []
    files = {p.name for p in (tmp_path / "c").glob("*.cache")}
    assert files == {entry.filename for entry in cache._entries.values()}
    assert cache.stats().bytes_used <= 64 * 1024


# --- R-06: предзагрузка пишет на диск кусками, а не держит трек в памяти ---
def _serve(payload: bytes, *, declared: int | None = None):
    import http.server
    import threading

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 - имя из http.server
            self.send_response(200)
            self.send_header("Content-Length", str(declared if declared is not None else len(payload)))
            self.end_headers()
            try:
                self.wfile.write(payload)
            except OSError:
                pass

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_port}/track"


def test_download_streams_to_disk_without_buffering_whole_track(tmp_path):
    import tracemalloc

    from neurowave.storage.cache import download_to_cache

    payload = b"a" * (24 * 1024 * 1024)
    server, url = _serve(payload)
    cache = MediaCache(tmp_path / "c", quota_bytes=10**9)
    try:
        tracemalloc.start()
        path = download_to_cache(cache, "yandex:1", url, timeout=10)
        _, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
    finally:
        server.shutdown()
        server.server_close()
    assert path.stat().st_size == len(payload)
    assert peak < 4 * 1024 * 1024, f"пик памяти {peak} байт: трек читается целиком"
    assert not list((tmp_path / "c").glob(".part-*"))


def test_download_rejects_declared_oversize_and_cleans_up(tmp_path):
    from neurowave.storage.cache import download_to_cache

    server, url = _serve(b"x" * 10, declared=10_000)
    cache = MediaCache(tmp_path / "c", quota_bytes=10**9)
    try:
        with pytest.raises(CacheError):
            download_to_cache(cache, "k", url, timeout=5, max_bytes=1000)
    finally:
        server.shutdown()
        server.server_close()
    assert not list((tmp_path / "c").glob(".part-*"))
    assert cache.get("k") is None


def test_download_stops_when_stream_exceeds_limit(tmp_path):
    from neurowave.storage.cache import download_to_cache

    server, url = _serve(b"x" * 5000, declared=0)  # размер не объявлен честно
    cache = MediaCache(tmp_path / "c", quota_bytes=10**9)
    try:
        with pytest.raises(CacheError):
            download_to_cache(cache, "k", url, timeout=5, max_bytes=1000)
    finally:
        server.shutdown()
        server.server_close()
    assert not list((tmp_path / "c").glob(".part-*"))


def test_stale_partial_downloads_are_removed_on_open(tmp_path):
    import os
    import time

    directory = tmp_path / "c"
    directory.mkdir()
    stale = directory / ".part-old"
    stale.write_bytes(b"half")
    old = time.time() - 7200
    os.utime(stale, (old, old))
    fresh = directory / ".part-new"
    fresh.write_bytes(b"in progress")

    MediaCache(directory)
    assert not stale.exists()
    assert fresh.exists()  # возможно, его прямо сейчас пишет другая сессия


def test_two_instances_on_same_directory_see_each_other(tmp_path):
    # Сессия и `neurowave cache clear` в другом терминале — два процесса
    # с одним каталогом. Индекс одного не должен затирать записи другого.
    first = MediaCache(tmp_path, quota_bytes=10_000, ttl_seconds=0)
    second = MediaCache(tmp_path, quota_bytes=10_000, ttl_seconds=0)

    first.put_bytes("a", b"aaa")
    assert second.get("a") is not None

    second.put_bytes("b", b"bbb")
    first.put_bytes("c", b"ccc")
    reopened = MediaCache(tmp_path, quota_bytes=10_000, ttl_seconds=0)
    assert {k for k in "abc" if reopened.has(k)} == {"a", "b", "c"}

    second.clear()
    assert not first.has("a")
    assert first.stats().count == 0


def _fill_cache(directory: str, prefix: str, count: int) -> None:
    cache = MediaCache(directory, quota_bytes=10_000_000, ttl_seconds=0)
    for i in range(count):
        cache.put_bytes(f"{prefix}-{i}", b"x" * 64)


def test_concurrent_processes_do_not_lose_index_entries(tmp_path):
    import multiprocessing

    ctx = multiprocessing.get_context("fork")
    procs = [
        ctx.Process(target=_fill_cache, args=(str(tmp_path), f"p{n}", 25))
        for n in range(4)
    ]
    for proc in procs:
        proc.start()
    for proc in procs:
        proc.join(timeout=60)
        assert proc.exitcode == 0

    cache = MediaCache(tmp_path, quota_bytes=10_000_000, ttl_seconds=0)
    assert cache.stats().count == 100
