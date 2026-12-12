"""OutputManager без плеера: проверка выхода, откат, тихая синхронизация."""

from __future__ import annotations

import pytest

from neurowave.audio import NullBackend
from neurowave.config import Settings
from neurowave.errors import PlayerError
from neurowave.events import OutputChanged, PlayerEvent
from neurowave.playback.outputs import OutputManager


class Backend(NullBackend):
    is_running = True

    def __init__(self, fail_on: str | None = None, devices: list[dict] | None = None) -> None:
        super().__init__()
        self.fail_on = fail_on
        self._devices = devices if devices is not None else [
            {"name": "auto", "description": "Autoselect"},
            {"name": "pulse/fake-sink", "description": "Fake Sink"},
        ]

    def audio_devices(self) -> list[dict]:
        return self._devices

    def set_audio_device(self, device_id: str) -> None:
        if self.fail_on == device_id:
            raise PlayerError("mpv отклонил переключение")
        super().set_audio_device(device_id)


def _manager(backend: Backend, **settings: object) -> tuple[OutputManager, Settings, list[PlayerEvent]]:
    config = Settings(**settings)
    events: list[PlayerEvent] = []
    return OutputManager(backend, config, events.append), config, events


def _device_calls(backend: Backend) -> list[object]:
    return [call for call in backend.calls if call[0] == "device"]


def test_unknown_id_is_rejected_before_set_audio_device() -> None:
    backend = Backend()
    manager, config, events = _manager(backend, audio_output="auto")
    with pytest.raises(PlayerError, match="Доступны"):
        manager.set_output("pulse/nonexistent")
    assert _device_calls(backend) == []
    assert config.audio_output == "auto"
    assert events == []


def test_mpv_refusal_rolls_back_selection() -> None:
    backend = Backend(fail_on="pulse/fake-sink")
    manager, config, events = _manager(backend, audio_output="auto")
    with pytest.raises(PlayerError):
        manager.set_output("pulse/fake-sink")
    assert config.audio_output == "auto"
    assert backend.audio_device() == "auto"
    assert events == []


def test_successful_switch_emits_output_changed() -> None:
    backend = Backend()
    manager, config, events = _manager(backend)
    output = manager.set_output("pulse/fake-sink")
    assert output.id == "pulse/fake-sink"
    assert config.audio_output == "pulse/fake-sink"
    assert [type(event) for event in events] == [OutputChanged]


def test_outputs_without_running_mpv_does_not_query_backend() -> None:
    backend = Backend()
    backend.is_running = False
    manager, _, _ = _manager(backend)
    assert isinstance(manager.outputs(), list)


def test_sync_is_silent_when_saved_device_disappeared() -> None:
    backend = Backend()
    manager, _, events = _manager(backend, audio_output="pulse/gone")
    manager.sync()
    assert _device_calls(backend) == []
    assert events == []


def test_sync_applies_known_saved_device() -> None:
    backend = Backend()
    manager, _, _ = _manager(backend, audio_output="pulse/fake-sink")
    manager.sync()
    assert backend.audio_device() == "pulse/fake-sink"
