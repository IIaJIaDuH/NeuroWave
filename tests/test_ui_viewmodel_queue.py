"""UI-02 B2: команды очереди во view-model и снимок очереди."""

from __future__ import annotations

import pytest

from neurowave.audio import NullBackend
from neurowave.config import Settings
from neurowave.dispatcher import CommandDispatcher
from neurowave.player import PlayerService
from neurowave.ui.viewmodel import PlayerViewModel
from tests.conftest import FakeAdapter, make_track


@pytest.fixture
def vm():
    adapter = FakeAdapter([make_track(i) for i in range(1, 6)])
    player = PlayerService(adapter=adapter, backend=NullBackend(), settings=Settings(), prefetch=False)
    model = PlayerViewModel(player, dispatcher=CommandDispatcher())
    yield model, player
    model.close()
    player.close()


def _ids(player: PlayerService) -> list[str]:
    return [t.id for t in player.queue.items]


def test_queue_view_reads_player_snapshot(vm) -> None:
    model, player = vm
    assert model.queue_view().items == ()
    player.play_tracks(player.adapter.wave_tracks())
    view = model.queue_view()
    assert [t.id for t in view.items] == ["1", "2", "3", "4", "5"]
    assert view.position == 0


def test_snapshot_has_wave_flag(vm) -> None:
    model, player = vm
    assert model.snapshot().wave_active is False
    player.start_wave()
    assert model.snapshot().wave_active is True
    assert "wave_active" not in model.snapshot().to_dict()


def test_play_tracks_command(vm) -> None:
    model, player = vm
    model.play_tracks(player.adapter.wave_tracks(), 2)
    assert model.dispatcher.wait_idle()
    assert player.current_track is not None and player.current_track.id == "3"


def test_play_at_command(vm) -> None:
    model, player = vm
    player.play_tracks(player.adapter.wave_tracks())
    model.play_at(3, player.queue.items[3].key)
    assert model.dispatcher.wait_idle()
    assert player.current_track is not None and player.current_track.id == "4"


def test_enqueue_and_play_next_commands(vm) -> None:
    model, player = vm
    player.play_tracks(player.adapter.wave_tracks())
    model.enqueue([make_track(10)])
    model.play_next(make_track(20))
    assert model.dispatcher.wait_idle()
    assert _ids(player) == ["1", "20", "2", "3", "4", "5", "10"]


def test_remove_move_clear_commands(vm) -> None:
    model, player = vm
    player.play_tracks(player.adapter.wave_tracks())
    model.remove_at(1, player.queue.items[1].key)
    assert model.dispatcher.wait_idle()
    assert _ids(player) == ["1", "3", "4", "5"]
    model.move(3, 1, player.queue.items[3].key)
    assert model.dispatcher.wait_idle()
    assert _ids(player) == ["1", "5", "3", "4"]
    model.clear_upcoming()
    assert model.dispatcher.wait_idle()
    assert _ids(player) == ["1"]


def test_stale_key_error_reaches_status_and_keeps_queue(vm) -> None:
    model, player = vm
    player.play_tracks(player.adapter.wave_tracks())
    model.remove_at(2, "yandex:other")
    assert model.dispatcher.wait_idle()
    assert _ids(player) == ["1", "2", "3", "4", "5"]
    assert model.last_error is not None
    assert "Очередь изменилась" in model.last_error
