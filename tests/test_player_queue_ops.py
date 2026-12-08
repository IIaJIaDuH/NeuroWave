"""UI-02 B1: операции очереди плеера с защитой ``expected_key``."""

from __future__ import annotations

import threading

import pytest

from neurowave.audio import NullBackend
from neurowave.config import Settings
from neurowave.errors import PlayerError, TrackUnavailable
from neurowave.player import PlayerService, QueueView
from neurowave.queue import Queue
from neurowave.state import PlayerStatus
from tests.conftest import FakeAdapter, make_track, stress_iterations

STALE = "Очередь изменилась — обновите список"


def _service(count: int = 5, adapter: FakeAdapter | None = None) -> PlayerService:
    adapter = adapter or FakeAdapter([make_track(i) for i in range(1, count + 1)])
    return PlayerService(
        adapter=adapter,
        backend=NullBackend(),
        queue=Queue(),
        settings=Settings(),
        prefetch=False,
    )


@pytest.fixture
def svc():
    service = _service()
    service.play_tracks(service.adapter.wave_tracks())
    yield service
    service.close()


def _ids(service: PlayerService) -> list[str]:
    return [t.id for t in service.queue.items]


# --- Queue ------------------------------------------------------------
def test_queue_remove_at_by_position_with_duplicates() -> None:
    q = Queue()
    q.extend([make_track(1), make_track(2), make_track(1), make_track(3)])
    q.jump(2)
    q.remove_at(0)
    assert [t.id for t in q.items] == ["2", "1", "3"]
    assert q.position == 1
    q.remove_at(2)
    assert [t.id for t in q.items] == ["2", "1"]
    assert q.position == 1


def test_queue_remove_at_rejects_bad_position() -> None:
    q = Queue()
    q.extend([make_track(1)])
    with pytest.raises(PlayerError):
        q.remove_at(3)


def test_queue_clear_upcoming() -> None:
    q = Queue()
    q.extend([make_track(i) for i in range(1, 6)])
    q.jump(2)
    assert q.clear_upcoming() == 2
    assert [t.id for t in q.items] == ["1", "2", "3"]
    assert q.position == 2
    assert q.clear_upcoming() == 0


def test_queue_clear_upcoming_without_current_clears_all() -> None:
    q = Queue()
    q.extend([make_track(1), make_track(2)])
    assert q.clear_upcoming() == 2
    assert len(q) == 0


def test_queue_move_keeps_current_with_duplicates() -> None:
    q = Queue()
    q.extend([make_track(1), make_track(2), make_track(1)])
    q.jump(2)
    q.move(2, 0)
    assert [t.id for t in q.items] == ["1", "1", "2"]
    assert q.position == 0


# --- PlayerService ----------------------------------------------------
def test_enqueue_appends_only_available(svc: PlayerService) -> None:
    extra = [make_track(10), make_track(11, available=False), make_track(12)]
    assert svc.enqueue(extra) == 2
    assert _ids(svc) == ["1", "2", "3", "4", "5", "10", "12"]


def test_play_next_inserts_after_current(svc: PlayerService) -> None:
    index = svc.play_next(make_track(20))
    assert index == 1
    assert _ids(svc)[:3] == ["1", "20", "2"]


def test_play_next_rejects_unavailable(svc: PlayerService) -> None:
    with pytest.raises(TrackUnavailable):
        svc.play_next(make_track(20, available=False))
    assert _ids(svc) == ["1", "2", "3", "4", "5"]


def test_remove_at_removes_upcoming(svc: PlayerService) -> None:
    key = svc.queue.items[2].key
    svc.remove_at(2, key)
    assert _ids(svc) == ["1", "2", "4", "5"]
    assert svc.queue.position == 0


def test_remove_at_past_track_shifts_position(svc: PlayerService) -> None:
    svc.next_track()
    svc.next_track()
    key = svc.queue.items[0].key
    svc.remove_at(0, key)
    assert svc.queue.position == 1
    assert svc.current_track is not None and svc.current_track.id == "3"


def test_remove_current_is_rejected(svc: PlayerService) -> None:
    with pytest.raises(PlayerError, match="текущий"):
        svc.remove_at(0, svc.queue.items[0].key)
    assert _ids(svc) == ["1", "2", "3", "4", "5"]


def test_move_changes_order(svc: PlayerService) -> None:
    svc.move(3, 1, svc.queue.items[3].key)
    assert _ids(svc) == ["1", "4", "2", "3", "5"]
    assert svc.queue.position == 0


def test_play_at_jumps_and_plays(svc: PlayerService) -> None:
    track = svc.play_at(3, svc.queue.items[3].key)
    assert track is not None and track.id == "4"
    assert svc.current_track is not None and svc.current_track.id == "4"
    assert svc.state.status is PlayerStatus.PLAYING


def test_play_at_after_stop_starts_playback(svc: PlayerService) -> None:
    svc.stop()
    track = svc.play_at(1, svc.queue.items[1].key)
    assert track is not None and track.id == "2"
    assert svc.state.status is PlayerStatus.PLAYING


def test_play_at_unavailable_moves_on() -> None:
    tracks = [make_track(1), make_track(2, available=False), make_track(3)]
    service = _service(adapter=FakeAdapter(tracks))
    try:
        service.queue.extend(tracks)
        service.queue.jump(0)
        track = service.play_at(1, tracks[1].key)
        assert track is not None and track.id == "3"
    finally:
        service.close()


def test_stale_key_is_rejected_everywhere(svc: PlayerService) -> None:
    before = _ids(svc)
    position = svc.queue.position
    wrong = "nope:999"
    for call in (
        lambda: svc.remove_at(2, wrong),
        lambda: svc.move(2, 3, wrong),
        lambda: svc.play_at(2, wrong),
    ):
        with pytest.raises(PlayerError) as info:
            call()
        assert str(info.value) == STALE
    assert _ids(svc) == before
    assert svc.queue.position == position
    assert svc.current_track is not None and svc.current_track.id == "1"


def test_out_of_range_position_uses_stale_message(svc: PlayerService) -> None:
    with pytest.raises(PlayerError) as info:
        svc.remove_at(99, "x")
    assert str(info.value) == STALE


def test_duplicates_are_addressed_by_position(svc: PlayerService) -> None:
    svc.enqueue([make_track(2)])
    key = svc.queue.items[5].key
    svc.remove_at(5, key)
    assert _ids(svc) == ["1", "2", "3", "4", "5"]


def test_clear_upcoming(svc: PlayerService) -> None:
    svc.next_track()
    assert svc.clear_upcoming() == 3
    assert _ids(svc) == ["1", "2"]
    assert svc.current_track is not None and svc.current_track.id == "2"


def test_queue_snapshot_is_immutable_view(svc: PlayerService) -> None:
    view = svc.queue_snapshot()
    assert isinstance(view, QueueView)
    assert [t.id for t in view.items] == ["1", "2", "3", "4", "5"]
    assert view.position == 0
    assert view.wave_active is False
    svc.enqueue([make_track(9)])
    assert len(view.items) == 5
    with pytest.raises(AttributeError):
        view.position = 3  # type: ignore[misc]


def test_wave_active_property() -> None:
    service = _service()
    try:
        assert service.wave_active is False
        service.start_wave()
        assert service.wave_active is True
        assert service.queue_snapshot().wave_active is True
        service.play_tracks(service.adapter.wave_tracks())
        assert service.wave_active is False
    finally:
        service.close()


@pytest.mark.stress
def test_play_at_and_remove_at_from_two_threads() -> None:
    service = _service()
    try:
        service.play_tracks(service.adapter.wave_tracks())
        errors: list[BaseException] = []
        iterations = stress_iterations(60)
        barrier = threading.Barrier(2)

        def worker(kind: str) -> None:
            barrier.wait()
            for i in range(iterations):
                view = service.queue_snapshot()
                if not view.items:
                    service.enqueue([make_track(100 + i), make_track(200 + i), make_track(300 + i)])
                    continue
                position = i % len(view.items)
                key = view.items[position].key
                try:
                    if kind == "play":
                        service.play_at(position, key)
                    else:
                        service.remove_at(position, key)
                        service.enqueue([make_track(1000 + i)])
                except PlayerError:
                    pass  # устаревший снимок или текущий трек — штатный отказ
                except BaseException as exc:  # noqa: BLE001
                    errors.append(exc)
                    return

        threads = [threading.Thread(target=worker, args=(k,)) for k in ("play", "remove")]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)
        assert not errors, errors
        view = service.queue_snapshot()
        assert -1 <= view.position < max(1, len(view.items))
        if view.items:
            current = service.current_track
            assert current is not None and current.key == view.items[view.position].key
    finally:
        service.close()


def test_queue_snapshot_does_not_wait_for_busy_player(svc: PlayerService) -> None:
    """GUI зовёт снимок по таймеру: занятый замок (сеть в команде) не вешает окно."""
    fresh = svc.queue_snapshot()
    held = threading.Event()
    release = threading.Event()

    def busy() -> None:
        with svc._lock:
            held.set()
            release.wait(5)

    worker = threading.Thread(target=busy)
    worker.start()
    try:
        assert held.wait(5)
        result: list[QueueView] = []
        reader = threading.Thread(target=lambda: result.append(svc.queue_snapshot()))
        reader.start()
        reader.join(1)
        assert not reader.is_alive(), "снимок очереди ждал замок плеера"
        assert result == [fresh]
    finally:
        release.set()
        worker.join(5)


def test_queue_snapshot_is_fresh_when_player_is_free(svc: PlayerService) -> None:
    svc.queue_snapshot()
    svc.clear_upcoming()
    view = svc.queue_snapshot()
    assert len(view.items) == view.position + 1
