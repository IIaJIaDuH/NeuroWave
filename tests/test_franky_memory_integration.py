"""Integration with PlayerService via NullBackend (not physical sound)."""

from __future__ import annotations

from threading import Event

from neurowave.franky.memory import MemoryStore
from neurowave.franky.recorder import ListeningRecorder
from neurowave.franky.taste import Outcome
from neurowave.player import PlayerService
from tests.conftest import make_track


def sample(player, at, pos):
    token = player.memory_poll_token()
    assert token is not None
    player.memory_poll_sample(token, at, pos)


def test_manual_skip_eof_and_stale_generation(adapter, backend, tmp_path):
    store = MemoryStore(tmp_path / "memory.db", enabled=True)
    recorder = ListeningRecorder(store)
    player = PlayerService(adapter, backend, prefetch=False)
    player.attach_memory(recorder)
    try:
        a = make_track(1, provider="yandex", duration_ms=2000)
        b = make_track(2, provider="yandex", duration_ms=2000)
        player.play_tracks([a, b])
        sample(player, 0, 0)
        sample(player, 1000, 1000)
        old = player.memory_poll_token()
        assert old is not None
        player.next_track()
        player.memory_poll_sample(old, 1500, 1500)
        sample(player, 2000, 0)
        sample(player, 3000, 1000)
        sample(player, 4000, 2000)
        backend.finish()
    finally:
        player.close()
    by_id = {o.track.id: o for o in store.observations()}
    assert by_id["1"].outcome is Outcome.USER_SKIP
    assert by_id["1"].listened_ms == 1000
    assert by_id["2"].outcome is Outcome.FINISHED
    assert by_id["2"].listened_ms == 2000


def test_seek_pause_and_failure(adapter, backend, tmp_path):
    store = MemoryStore(tmp_path / "memory.db", enabled=True)
    player = PlayerService(adapter, backend, prefetch=False)
    player.attach_memory(ListeningRecorder(store))
    try:
        player.play_tracks([make_track(1, provider="yandex"), make_track(2, provider="yandex")])
        sample(player, 0, 0)
        sample(player, 1000, 1000)
        old = player.memory_poll_token()
        assert old is not None
        player.seek(50_000)
        player.memory_poll_sample(old, 1200, 50_000)
        sample(player, 2000, 50_000)
        player.toggle_pause()
        assert player.memory_poll_token() is None
        player.toggle_pause()
        sample(player, 3000, 50_000)
        sample(player, 4000, 51_000)
        backend.finish("error")
        assert player.current_track.id == "2"
    finally:
        player.close()
    result, = store.observations()
    assert result.outcome is Outcome.FAILED
    assert result.listened_ms == 2000
    assert not store.profile().tracks


def test_worker_failure_does_not_stop_music(adapter, backend, tmp_path, monkeypatch):
    store = MemoryStore(tmp_path / "memory.db", enabled=True)
    attempted = Event()

    def fail(_):
        attempted.set()
        raise OSError("private path")

    monkeypatch.setattr(store, "record", fail)
    player = PlayerService(adapter, backend, prefetch=False)
    player.attach_memory(ListeningRecorder(store))
    try:
        player.play_tracks([make_track(1, provider="yandex"), make_track(2, provider="yandex")])
        sample(player, 0, 0)
        sample(player, 1000, 1000)
        player.next_track()
        assert attempted.wait(2)
        assert player.current_track.id == "2"
        assert backend.is_playing()
    finally:
        player.close()


def test_default_is_disabled(player):
    assert player.memory_poll_token() is None


def test_zero_progress_skip_is_not_recorded(adapter, backend, tmp_path):
    store = MemoryStore(tmp_path / "memory.db", enabled=True)
    player = PlayerService(adapter, backend, prefetch=False)
    player.attach_memory(ListeningRecorder(store))
    try:
        player.play_tracks([make_track(1, provider="yandex"), make_track(2, provider="yandex")])
        player.next_track()
    finally:
        player.close()
    assert store.observations() == ()


def test_skip_of_a_resumed_track_is_not_dislike(adapter, backend, tmp_path):
    """Сеанс продолжил трек с середины: пропуск через секунду не значит «не нравится»."""
    from neurowave.playback.session import encode
    from neurowave.queue import Queue
    from neurowave.storage.db import Database

    db = Database(tmp_path / "state.db")
    queue = Queue()
    queue.extend([make_track(1, provider="yandex", duration_ms=180_000), make_track(2, provider="yandex")])
    queue.jump(0)
    db.save_queue(encode(queue.snapshot(), 150_000, False))
    store = MemoryStore(tmp_path / "memory.db", enabled=True)
    player = PlayerService(adapter, backend, prefetch=False, store=db)
    player.attach_memory(ListeningRecorder(store))
    try:
        player.open_session()
        player.toggle_pause()
        assert player.current_track.id == "1"
        sample(player, 0, 150_000)
        sample(player, 1000, 151_000)
        player.next_track()
        sample(player, 2000, 0)
        sample(player, 3000, 1000)
        player.next_track()
    finally:
        player.close()
        db.close()
    by_id = {o.track.id: o for o in store.observations()}
    assert by_id["1"].outcome is Outcome.STOPPED and by_id["1"].listened_ms == 1000
    assert by_id["2"].outcome is Outcome.USER_SKIP
    assert "yandex:1" not in store.profile().tracks


def test_skip_after_seek_is_not_dislike(adapter, backend, tmp_path):
    store = MemoryStore(tmp_path / "memory.db", enabled=True)
    player = PlayerService(adapter, backend, prefetch=False)
    player.attach_memory(ListeningRecorder(store))
    try:
        player.play_tracks([make_track(n, provider="yandex", duration_ms=180_000) for n in (1, 2, 3)])
        player.seek(170_000)
        sample(player, 0, 170_000)
        sample(player, 1000, 171_000)
        player.next_track()
        sample(player, 2000, 0)
        sample(player, 3000, 1000)
        player.next_track()  # без перемотки это по-прежнему ручной пропуск
    finally:
        player.close()
    by_id = {o.track.id: o.outcome for o in store.observations()}
    assert by_id == {"1": Outcome.STOPPED, "2": Outcome.USER_SKIP}
