"""BE-01 B1/B2: команды окна не теряются, выходы не опрашиваются в GUI-потоке."""

from __future__ import annotations

import os
import threading
import time
from types import SimpleNamespace

import pytest

from neurowave.audio import NullBackend
from neurowave.config import Settings
from neurowave.dispatcher import Command, CommandDispatcher
from neurowave.player import PlayerService
from neurowave.ui.viewmodel import PlayerViewModel
from tests.conftest import FakeAdapter, make_track


def _make(dispatcher=None):
    player = PlayerService(adapter=FakeAdapter(), backend=NullBackend(), settings=Settings(), prefetch=False)
    return player, PlayerViewModel(player, dispatcher=dispatcher or CommandDispatcher())


def _block(dispatcher: CommandDispatcher):
    gate = threading.Event()
    started = threading.Event()

    def hold() -> None:
        started.set()
        gate.wait(5)

    dispatcher.submit("hold", hold)
    assert started.wait(2)
    return gate


def test_volume_before_nav_still_runs() -> None:
    dispatcher = CommandDispatcher()
    player, model = _make(dispatcher)
    try:
        gate = _block(dispatcher)
        calls: list[int] = []
        original = player.set_volume
        player.set_volume = lambda v: (calls.append(v), original(v))[1]  # type: ignore[method-assign]
        model.set_volume(55)
        model.play_tracks([make_track(1)])
        gate.set()
        assert dispatcher.wait_idle(3)
        assert calls == [55]
    finally:
        model.close()


def test_seek_before_nav_is_cancelled() -> None:
    dispatcher = CommandDispatcher()
    player, model = _make(dispatcher)
    try:
        player.play_tracks([make_track(1)])
        gate = _block(dispatcher)
        seeks: list[int] = []
        player.seek = lambda ms: seeks.append(ms)  # type: ignore[method-assign]
        model.seek(10_000)
        model.play_tracks([make_track(2)])
        gate.set()
        assert dispatcher.wait_idle(3)
        assert seeks == []
    finally:
        model.close()


def test_cancelled_tracked_command_reports_error_with_id() -> None:
    dispatcher = CommandDispatcher()
    _, model = _make(dispatcher)
    try:
        command = Command(id=42, name="settings", action=lambda: None, generation=0)
        model._on_command_cancelled(command)
        events = model.drain()
        assert [(e.name, e.payload["message"], e.payload["command_id"]) for e in events] == [
            ("command_error", "команда отменена", 42)
        ]
        assert model.last_error is None
    finally:
        model.close()


def test_cancelled_untracked_command_is_silent() -> None:
    _, model = _make()
    try:
        model._on_command_cancelled(Command(id=1, name="seek", action=lambda: None, generation=0))
        assert model.drain() == []
    finally:
        model.close()


def test_cancel_listener_is_wired_and_released() -> None:
    dispatcher = CommandDispatcher()
    _, model = _make(dispatcher)
    assert model._on_command_cancelled in dispatcher._cancel_listeners
    model.close()
    assert model._on_command_cancelled not in dispatcher._cancel_listeners


# --- B2 ------------------------------------------------------------------
def test_snapshot_does_not_query_outputs() -> None:
    player, model = _make()
    try:
        calls: list[int] = []
        player.outputs = lambda: calls.append(1) or []  # type: ignore[method-assign]
        player.settings.audio_output = "pulse/x"
        assert model.snapshot().output_name == "pulse/x"
        model.set_output_labels([("auto", "Авто"), ("pulse/x", "Колонки")])
        assert model.snapshot().output_name == "Колонки"
        assert calls == []
    finally:
        model.close()


pytest.importorskip("PySide6.QtWidgets", reason="нет PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def test_window_polls_outputs_only_off_gui_thread(tmp_path, monkeypatch) -> None:
    from PySide6.QtWidgets import QApplication

    from neurowave.ui.app import _build_window

    monkeypatch.setenv("NEUROWAVE_HOME", str(tmp_path))
    app = QApplication.instance() or QApplication([])
    gui = threading.current_thread()
    seen: list[threading.Thread] = []
    player, model = _make()
    out = SimpleNamespace(id="auto", label=lambda: "Авто")

    def outputs():
        seen.append(threading.current_thread())
        return [out]

    player.outputs = outputs  # type: ignore[method-assign]
    window = _build_window(model)
    try:
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and window._player_bar.output.count() == 0:
            window._refresh()
            window._drain_pages()
            app.processEvents()
            time.sleep(0.02)
        assert window._player_bar.output.count() == 1
        assert seen and gui not in seen
    finally:
        window.close()
        model.close()
