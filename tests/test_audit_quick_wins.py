"""Регрессии быстрых побед аудита 22.12.2026: Play после Stop, поздние ошибки."""

from __future__ import annotations

import time

import pytest

from neurowave.errors import PlayerError
from neurowave.integrations.mpris import PlayerTarget
from neurowave.state import PlayerStatus
from tests.conftest import make_track


def test_play_after_stop_restarts_current_track_and_keeps_queue(player, backend):
    player.play_tracks([make_track(i) for i in range(1, 6)], start=2)
    player.stop()
    assert player.toggle_pause() is PlayerStatus.PLAYING
    assert player.current_track.id == "3"
    assert [t.id for t in player.queue.items] == ["1", "2", "3", "4", "5"]
    assert player.queue.position == 2
    assert backend.loaded_url == "https://audio.test/3.mp3"


def test_play_current_with_empty_queue_gives_clear_error(player):
    with pytest.raises(PlayerError, match="Очередь пуста"):
        player.play_current()


def test_mpris_play_after_stop_keeps_queue(player):
    player.play_tracks([make_track(i) for i in range(1, 6)], start=1)
    player.stop()
    PlayerTarget(player).play()
    assert player.state.status is PlayerStatus.PLAYING
    assert [t.id for t in player.queue.items] == ["1", "2", "3", "4", "5"]
    assert player.current_track.id == "2"


def test_late_errors_stop_queue_after_two(player, adapter):
    """Зависший сервер: ошибка приходит поздно, но трек не играл (позиция 0)."""
    player.queue.set_repeat("all")
    player.play_tracks([make_track(i) for i in range(1, 9)])
    for _ in range(8):
        if player.state.status is PlayerStatus.STOPPED:
            break
        # Трек «открывался» минуту, но ни секунды не играл.
        player._started_at = time.monotonic() - 60
        player._handle_end("error")
    assert player.state.status is PlayerStatus.STOPPED
    assert len(adapter.stream_calls) <= 3


def test_track_that_really_played_resets_failure_count(player, backend):
    player.play_tracks([make_track(i) for i in range(1, 5)])
    backend.seek(15_000)
    player._handle_end("error")
    # Одна ошибка после реального прослушивания не останавливает очередь.
    assert player.state.status is PlayerStatus.PLAYING
    assert player.current_track.id == "2"


def _serve_once(payload: bytes, declared: int | None):
    import http.server
    import threading

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            self.send_response(200)
            if declared is not None:
                self.send_header("Content-Length", str(declared))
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


def test_truncated_download_is_not_cached(tmp_path):
    from neurowave.errors import CacheError
    from neurowave.storage.cache import MediaCache, download_to_cache

    server, url = _serve_once(b"x" * 1000, declared=1_000_000)
    cache = MediaCache(tmp_path / "c", quota_bytes=10**9)
    try:
        with pytest.raises(CacheError):
            download_to_cache(cache, "k", url, timeout=5)
    finally:
        server.shutdown()
        server.server_close()
    assert cache.get("k") is None
    assert not list((tmp_path / "c").glob(".part-*"))


def test_download_without_content_length_is_not_cached(tmp_path):
    from neurowave.errors import CacheError
    from neurowave.storage.cache import MediaCache, download_to_cache

    server, url = _serve_once(b"x" * 1000, declared=None)
    cache = MediaCache(tmp_path / "c", quota_bytes=10**9)
    try:
        with pytest.raises(CacheError):
            download_to_cache(cache, "k", url, timeout=5)
    finally:
        server.shutdown()
        server.server_close()
    assert cache.get("k") is None
