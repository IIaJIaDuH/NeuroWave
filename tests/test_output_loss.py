"""Пауза при отключении выхода: логика с двойником, без звукового сервера."""

from __future__ import annotations

import threading

import pytest

from neurowave.audio.backend import NullBackend
from neurowave.config import Settings
from neurowave.playback import output_loss
from neurowave.playback.output_loss import (
    BoundSink,
    OutputWatcher,
    parse_clients,
    parse_short_sinks,
    parse_stream_sink,
)
from neurowave.integrations.mpris import PlayerTarget
from neurowave.player import PlayerService
from neurowave.state import PlayerStatus

from .test_player import make_track

INPUTS = """Sink Input #7
\tDriver: protocol-native.c
\tSink: 3
\tProperties:
\t\tapplication.process.id = "100"
Sink Input #8
\tSink: 4
\tProperties:
\t\tapplication.process.id = "1000"
"""


class Backend(NullBackend):
    is_running = True

    def __init__(self) -> None:
        super().__init__()
        self.devices = ["auto", "pulse/phones", "pulse/speakers"]

    def audio_devices(self) -> list[dict]:
        return [{"name": name} for name in self.devices]


def _player(adapter, **settings):
    backend = Backend()
    events: list[str] = []
    player = PlayerService(
        adapter=adapter,
        backend=backend,
        settings=Settings(**settings),
        listener=lambda name, _payload: events.append(name),
        prefetch=False,
    )
    return player, backend, events


def test_native_pipewire_stream_is_found_by_client() -> None:
    inputs = "Sink Input #47\n\tClient: 46\n\tSink: 31\n\tProperties:\n"
    clients = 'Client #4\n\t\tapplication.process.id = "5"\nClient #46\n\t\tapplication.process.id = "100"\n'
    assert parse_stream_sink(inputs, 100) is None
    assert parse_stream_sink(inputs, 100, parse_clients(clients, 100)) == "31"


def test_parsers_pick_own_stream_only() -> None:
    assert parse_stream_sink(INPUTS, 100) == "3"
    assert parse_stream_sink(INPUTS, 1000) == "4"
    assert parse_stream_sink(INPUTS, 10) is None
    assert parse_short_sinks("3\tphones\tmodule\n4\tspeakers\tmodule\n") == {"3": "phones", "4": "speakers"}


@pytest.mark.parametrize(
    ("steps", "lost"),
    [
        # sink исчез, сервер уже перенёс поток
        ([("phones", {"phones", "speakers"}), ("speakers", {"speakers"})], [False, True]),
        # исчез вместе с потоком
        ([("phones", {"phones"}), (None, set())], [False, True]),
        # пользователь сменил выход, старый жив
        ([("phones", {"phones", "speakers"}), ("speakers", {"phones", "speakers"})], [False, False]),
        # появился новый выход; смена трека без потока
        ([("speakers", {"speakers"}), (None, {"speakers", "phones"})], [False, False]),
        # заглушка без устройств уходит, когда выход появился
        ([("auto_null", {"auto_null"}), ("phones", {"phones"})], [False, False]),
        # о потере сообщается один раз
        ([("phones", {"phones"}), (None, {"speakers"}), ("speakers", {"speakers"})], [False, True, False]),
    ],
)
def test_bound_sink(steps, lost) -> None:
    bound = BoundSink()
    assert [bound.observe(stream, sinks) for stream, sinks in steps] == lost


def test_watcher_does_nothing_without_pactl(monkeypatch) -> None:
    monkeypatch.setattr(output_loss.shutil, "which", lambda _name: None)
    watcher = OutputWatcher(lambda: 1, lambda: pytest.fail("нет сервера, нет потери"))
    watcher.start()
    assert watcher._thread is None
    watcher.close()


def test_failed_pactl_is_not_a_loss(monkeypatch) -> None:
    calls = []
    watcher = OutputWatcher(lambda: 100, lambda: calls.append(1))
    answers = {"sink-inputs": INPUTS, "short": "3\tphones\n"}
    monkeypatch.setattr(output_loss, "_pactl", lambda *args: answers.get(args[1]))
    watcher.check()
    answers.clear()  # сервер не отвечает
    watcher.check()
    assert calls == []


def test_loss_pauses_and_play_resumes(adapter) -> None:
    player, backend, events = _player(adapter)
    player.play_tracks([make_track(1)])
    player._on_output_lost()
    assert player.state.status is PlayerStatus.PAUSED
    assert not backend.is_playing()
    assert events[-2:] == ["paused", "output_lost"]
    player.toggle_pause()
    assert player.state.status is PlayerStatus.PLAYING and backend.is_playing()
    player.close()


def test_loss_drops_missing_explicit_output_to_auto(adapter) -> None:
    player, backend, _ = _player(adapter, audio_output="pulse/phones")
    player.play_tracks([make_track(1)])
    assert backend.audio_device() == "pulse/phones"
    backend.devices.remove("pulse/phones")
    player._on_output_lost()
    assert backend.audio_device() == "auto"
    assert player.settings.audio_output == "pulse/phones"  # выбор не забыт
    backend.devices.append("pulse/phones")
    assert not backend.is_playing()  # возвращение само ничего не запускает
    player.toggle_pause()
    assert backend.audio_device() == "pulse/phones"
    player.close()


def test_output_gone_while_paused_is_replaced_on_play(adapter) -> None:
    player, backend, events = _player(adapter, audio_output="pulse/phones")
    player.play_tracks([make_track(1)])
    player.toggle_pause()
    backend.devices.remove("pulse/phones")
    player._on_output_lost()
    assert "output_lost" not in events
    player.toggle_pause()
    assert backend.audio_device() == "auto" and backend.is_playing()
    player.close()


def test_setting_off_keeps_playing(adapter) -> None:
    player, backend, events = _player(adapter)
    player.play_tracks([make_track(1)])
    player.update_settings({"pause_on_output_loss": False})
    player._on_output_lost()
    assert player.state.status is PlayerStatus.PLAYING and backend.is_playing()
    assert "output_lost" not in events
    player.close()


def test_silence_does_not_wait_for_busy_player(adapter) -> None:
    player, backend, _ = _player(adapter)
    player.play_tracks([make_track(1)])
    with player._lock:  # под замком идёт долгий запрос следующего трека
        thread = threading.Thread(target=player._on_output_lost)
        thread.start()
        for _ in range(200):
            if not backend.is_playing():
                break
            thread.join(0.01)
        assert not backend.is_playing()
    thread.join(2)
    assert player.state.status is PlayerStatus.PAUSED
    player.close()


def test_panel_pause_does_not_undo_the_pause_after_loss(adapter) -> None:
    """Пауза с гарнитуры ждёт замок, пока слежение само ставит паузу."""
    player, backend, _ = _player(adapter)
    player.play_tracks([make_track(1)])
    with player._lock:
        thread = threading.Thread(target=PlayerTarget(player).pause)
        thread.start()
        thread.join(0.05)  # команда уже пришла и ждёт замок
        player._on_output_lost()
    thread.join(2)
    assert player.state.status is PlayerStatus.PAUSED and not backend.is_playing()
    player.close()
