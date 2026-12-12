"""R-01 и R-10: бесконечная «Моя волна» и полный feedback сервису."""

from __future__ import annotations

import pytest

from neurowave.audio import NullBackend
from neurowave.config import Settings
from neurowave.domain import Quality, StreamInfo, Track
from neurowave.player import WAVE_KEEP_PLAYED, PlayerService
from neurowave.providers.router import ProviderRouter
from neurowave.state import PlayerStatus
from neurowave.storage.db import Database
from tests.conftest import make_track, stress_iterations


class EndlessWave:
    """Волна, которая каждый раз отдаёт новую пачку треков."""

    def __init__(self, batch: int = 3, fail_after: int | None = None) -> None:
        self.batch = batch
        self.calls: list[str | None] = []
        self.feedback: list[tuple[str, str | None, float | None]] = []
        self.fail_after = fail_after
        self._next = 1

    def wave_tracks(self, after: str | None = None) -> list[Track]:
        self.calls.append(after)
        if self.fail_after is not None and len(self.calls) > self.fail_after:
            raise ConnectionError("сеть пропала")
        tracks = [make_track(self._next + i) for i in range(self.batch)]
        self._next += self.batch
        return tracks

    def stream_url(self, track_id: str) -> StreamInfo:
        return StreamInfo(f"https://audio.test/{track_id}.mp3", Quality("mp3", 320))

    def wave_feedback(self, kind, track_id=None, total_played_seconds=None) -> bool:
        self.feedback.append((kind, track_id, total_played_seconds))
        return True


def _player(adapter, **kwargs) -> PlayerService:
    return PlayerService(
        adapter=adapter, backend=NullBackend(), settings=Settings(), prefetch=False, **kwargs
    )


def test_wave_keeps_playing_past_first_batch():
    adapter = EndlessWave(batch=3)
    player = _player(adapter)
    try:
        player.start_wave()
        for _ in range(10):
            player._handle_end("eof")
        assert player.state.status is PlayerStatus.PLAYING
        assert len(adapter.calls) >= 3
        keys = [track.key for track in player.queue.items]
        assert len(keys) == len(set(keys)), "в очереди не должно быть дублей"
        assert player.current_track.id == "11"
    finally:
        player.close()


def test_wave_continuation_uses_current_track_id():
    adapter = EndlessWave(batch=2)
    player = _player(adapter)
    try:
        player.start_wave()  # [1, 2] — впереди 1 трек: догрузка сразу
        assert adapter.calls[0] is None
        assert adapter.calls[1] == "1"
    finally:
        player.close()


def test_wave_refill_through_router_passes_raw_id():
    adapter = EndlessWave(batch=2)
    router = ProviderRouter({"yandex": lambda: adapter}, default="yandex")
    player = _player(adapter, router=router)
    try:
        player.start_wave()
        assert adapter.calls[1] == "1"  # без префикса провайдера
    finally:
        player.close()


def test_router_supports_plugins_without_after_argument():
    class OldPlugin(EndlessWave):
        def wave_tracks(self) -> list[Track]:  # type: ignore[override]
            return super().wave_tracks()

    adapter = OldPlugin(batch=2)
    router = ProviderRouter({"yandex": lambda: adapter}, default="yandex")
    assert len(router.wave_tracks(after="yandex:1")) == 2


def test_failed_refill_does_not_stop_current_track():
    adapter = EndlessWave(batch=2, fail_after=1)
    events: list[str] = []
    player = _player(adapter, listener=lambda event, payload: events.append(event))
    try:
        player.start_wave()
        assert player.state.status is PlayerStatus.PLAYING
        assert "wave_refill_failed" in events
        player._handle_end("eof")  # второй трек играет, хоть догрузка и падает
        assert player.state.status is PlayerStatus.PLAYING
        player._handle_end("eof")  # треков больше нет и догрузить нечем
        assert player.state.status is PlayerStatus.STOPPED
    finally:
        player.close()


@pytest.mark.stress
def test_long_wave_session_keeps_queue_bounded():
    adapter = EndlessWave(batch=5)
    player = _player(adapter)
    try:
        player.start_wave()
        for _ in range(stress_iterations(200)):
            player._handle_end("eof")
        assert player.state.status is PlayerStatus.PLAYING
        # Обрезка идёт при догрузке, поэтому между догрузками позиция может
        # уйти вперёд не больше чем на одну пачку.
        assert player.queue.position <= WAVE_KEEP_PLAYED + adapter.batch
        assert len(player.queue) <= WAVE_KEEP_PLAYED + 2 * adapter.batch
    finally:
        player.close()


def test_finished_feedback_reports_track_duration():
    adapter = EndlessWave(batch=3)
    player = _player(adapter)
    try:
        player.start_wave()
        player._handle_end("eof")
        finished = [item for item in adapter.feedback if item[0] == "finished"]
        assert finished and finished[0][2] == 180.0  # make_track: 180 000 мс
    finally:
        player.close()


def test_skip_feedback_reports_played_seconds():
    adapter = EndlessWave(batch=3)
    backend = NullBackend()
    player = PlayerService(adapter=adapter, backend=backend, settings=Settings(), prefetch=False)
    try:
        player.start_wave()
        backend.seek(42_000)
        player.next_track()
        skip = [item for item in adapter.feedback if item[0] == "skip"]
        assert skip and skip[0][2] is not None and skip[0][2] >= 42.0
    finally:
        player.close()


def test_history_marks_finished_tracks(tmp_path):
    adapter = EndlessWave(batch=3)
    store = Database(tmp_path / "state.db")
    player = _player(adapter, store=store)
    try:
        player.start_wave()
        player._handle_end("eof")  # первый дослушан
        player.next_track()  # второй пропущен
        rows = store._conn.execute("SELECT track_id, finished FROM history ORDER BY id").fetchall()
        assert [(row["track_id"], row["finished"]) for row in rows[:2]] == [("1", 1), ("2", 0)]
    finally:
        player.close()
        store.close()
