"""TrayController: команды трея идут через диспетчер, Qt-поток не ждёт плеер."""

from __future__ import annotations

import threading
from types import SimpleNamespace
from typing import Any

from neurowave.dispatcher import CommandDispatcher
from neurowave.domain import Quality
from neurowave.integrations.tray import TrayController, TraySnapshot
from neurowave.state import PlayerStatus
from tests.conftest import make_track

WAIT = 5.0


class FakePlayer:
    def __init__(self) -> None:
        self.threads: dict[str, int] = {}
        self.done = threading.Event()
        self.fail: Exception | None = None
        self.current_track = None
        self.current_quality: Quality | None = None
        self.state = SimpleNamespace(status=PlayerStatus.PLAYING)

    def _call(self, name: str) -> None:
        self.threads[name] = threading.get_ident()
        self.done.set()
        if self.fail is not None:
            raise self.fail

    def toggle_pause(self) -> None:
        self._call("toggle_pause")

    def next_track(self) -> None:
        self._call("next_track")

    def previous_track(self) -> None:
        self._call("previous_track")


def make(player: FakePlayer | None = None) -> tuple[FakePlayer, TrayController]:
    player = player or FakePlayer()
    return player, TrayController(player)


def test_commands_run_in_dispatcher_thread_not_in_caller() -> None:
    player, controller = make()
    try:
        controller.toggle_pause()
        assert player.done.wait(WAIT)
        assert player.threads["toggle_pause"] != threading.get_ident()
        player.done.clear()
        controller.next_track()
        assert player.done.wait(WAIT)
        player.done.clear()
        controller.previous_track()
        assert player.done.wait(WAIT)
        assert set(player.threads) == {"toggle_pause", "next_track", "previous_track"}
        assert len(set(player.threads.values())) == 1
    finally:
        controller.shutdown()


def test_navigation_bumps_generation_but_pause_does_not() -> None:
    player = FakePlayer()
    dispatcher = CommandDispatcher()
    controller = TrayController(player, dispatcher)
    try:
        before = dispatcher.generation
        controller.toggle_pause()
        assert dispatcher.generation == before
        controller.next_track()
        assert dispatcher.generation == before + 1
        controller.previous_track()
        assert dispatcher.generation == before + 2
        assert dispatcher.wait_idle(WAIT)
    finally:
        controller.shutdown()
        dispatcher.shutdown()


def test_injected_dispatcher_is_not_closed_by_shutdown() -> None:
    dispatcher = CommandDispatcher()
    try:
        TrayController(FakePlayer(), dispatcher).shutdown()
        assert dispatcher.run("ping", lambda: 42) == 42
    finally:
        dispatcher.shutdown()


def test_command_error_is_drained_once_with_action_prefix() -> None:
    player, controller = make()
    player.fail = RuntimeError("mpv молчит")
    try:
        controller.toggle_pause()
        assert player.done.wait(WAIT)
        assert controller._dispatcher.wait_idle(WAIT)
        assert controller.drain_errors() == ["Пауза: не выполнено"]
        assert controller.drain_errors() == []
        player.done.clear()
        controller.next_track()
        assert player.done.wait(WAIT)
        assert controller._dispatcher.wait_idle(WAIT)
        assert controller.drain_errors() == ["Следующий: не выполнено"]
    finally:
        controller.shutdown()


def snapshot_for(status: PlayerStatus, track: Any, quality: Quality | None) -> TraySnapshot:
    player, controller = make()
    player.state = SimpleNamespace(status=status)
    player.current_track = track
    player.current_quality = quality
    try:
        return controller.snapshot()
    finally:
        controller.shutdown()


def test_snapshot_playing() -> None:
    track = make_track(1)
    snap = snapshot_for(PlayerStatus.PLAYING, track, Quality("mp3", 320))
    assert snap.play_label == "Пауза"
    assert snap.quality_label == f"Источник: {Quality('mp3', 320).label()}"
    assert snap.tooltip == f"NeuroWave — {track.label}"


def test_snapshot_paused() -> None:
    snap = snapshot_for(PlayerStatus.PAUSED, make_track(1), None)
    assert snap.play_label == "Играть"
    assert snap.quality_label == "Источник: —"


def test_snapshot_without_track() -> None:
    snap = snapshot_for(PlayerStatus.IDLE, None, None)
    assert snap == TraySnapshot(play_label="Играть", quality_label="Источник: —", tooltip="NeuroWave")
