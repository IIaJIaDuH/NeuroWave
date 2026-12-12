"""ViewModel для Sound Lab (UI-03, B2): id команд, command_done, поля DSP."""

from __future__ import annotations

from dataclasses import replace

import pytest

from neurowave.audio import NullBackend
from neurowave.audio.dsp_controller import DspStatus
from neurowave.audio.dsp_profiles import BUILTIN_PROFILES, AudioProfile, DspMode, EqBand
from neurowave.config import Settings
from neurowave.dispatcher import CommandDispatcher
from neurowave.errors import PlayerError
from neurowave.player import PlayerService
from neurowave.ui.viewmodel import PlayerViewModel
from tests.conftest import FakeAdapter


def _draft(profile_id: str = "lab-x") -> AudioProfile:
    return AudioProfile(
        id=profile_id, name="Лаб", bands=(EqBand(kind="peaking", frequency_hz=1000.0, gain_db=2.0, q=1.0),)
    )


@pytest.fixture
def vm():
    backend = NullBackend()
    backend.is_running = True
    player = PlayerService(adapter=FakeAdapter(), backend=backend, settings=Settings(), prefetch=False)
    model = PlayerViewModel(player, dispatcher=CommandDispatcher())
    yield model, player, backend
    model.close()


def _events(model: PlayerViewModel, name: str) -> list:
    return [event for event in model.drain() if event.name == name]


def test_commands_return_command_ids_and_done_arrives(vm) -> None:
    model, player, _ = vm
    player.save_profile(_draft("lab-saved"))
    submitted = {
        "apply-profile": model.apply_profile(_draft("lab-saved")),
        "preview-profile": model.preview_profile(_draft()),
        "save-profile": model.save_profile(_draft("lab-new")),
        "profile": model.set_profile("hifi"),
        "mode": model.set_mode("pure"),
        "delete-profile": model.delete_profile("lab-new"),
    }
    assert all(isinstance(value, int) and value > 0 for value in submitted.values())
    assert len(set(submitted.values())) == len(submitted)
    assert model.dispatcher.wait_idle(3)
    done = {event.payload["command"]: event.payload["command_id"] for event in _events(model, "command_done")}
    assert done == submitted


def test_command_done_is_sent_even_without_pending_error(vm) -> None:
    model, _, _ = vm
    assert model.last_error is None
    command_id = model.preview_profile(_draft())
    assert model.dispatcher.wait_idle(3)
    names = [event.name for event in model.drain()]
    assert "command_done" in names and "command_ok" not in names
    assert command_id > 0


def test_failed_command_gives_error_with_same_id_and_no_done(vm) -> None:
    model, player, _ = vm

    def boom(_profile: AudioProfile) -> None:
        raise PlayerError("профиль занят")

    player.save_profile = boom  # type: ignore[method-assign]
    command_id = model.save_profile(_draft())
    assert model.dispatcher.wait_idle(3)
    events = model.drain()
    errors = [event for event in events if event.name == "command_error"]
    assert [event.payload["command_id"] for event in errors] == [command_id]
    assert "command_done" not in [event.name for event in events]


def test_unknown_error_text_is_not_leaked(vm) -> None:
    model, player, _ = vm

    def boom(_profile: AudioProfile) -> None:
        raise ValueError("token=SECRET123")

    player.save_profile = boom  # type: ignore[method-assign]
    model.save_profile(_draft())
    assert model.dispatcher.wait_idle(3)
    message = _events(model, "command_error")[0].payload["message"]
    assert "SECRET123" not in message and message.startswith("не удалось сохранить")


def test_untracked_commands_do_not_emit_command_done(vm) -> None:
    model, _, _ = vm
    model.set_volume(50)
    assert model.dispatcher.wait_idle(3)
    assert "command_done" not in [event.name for event in model.drain()]


def test_done_payload_reports_fallback_of_dsp_result(vm) -> None:
    model, _, backend = vm

    def refuse(_graph: str) -> None:
        raise PlayerError("mpv отказал")

    backend.set_audio_filter = refuse  # type: ignore[method-assign]
    model.preview_profile(_draft())
    assert model.dispatcher.wait_idle(3)
    done = _events(model, "command_done")[0].payload
    assert done["fallback"] is True


def test_preview_error_title_is_known() -> None:
    from neurowave.ui.viewmodel import _COMMAND_ERROR_TITLES

    assert "preview-profile" in _COMMAND_ERROR_TITLES


def test_snapshot_exposes_fallback_state(vm) -> None:
    model, player, _ = vm
    state = model.snapshot()
    assert (state.dsp_fallback, state.dsp_requested, state.dsp_unknown) == (False, "", False)
    hifi = BUILTIN_PROFILES["hifi"]
    player.dsp.status = DspStatus(profile=hifi, mode=DspMode.ENHANCED, confirmed=True, fallback=True, requested="lab-x")
    state = model.snapshot()
    assert (state.dsp_fallback, state.dsp_requested, state.dsp_unknown) == (True, "lab-x", False)
    player.dsp.status = DspStatus(profile=None, confirmed=False, fallback=True, requested="lab-x", reason="сбой")
    state = model.snapshot()
    assert (state.dsp_fallback, state.dsp_unknown) == (True, True)


def test_to_dict_appends_new_keys_only_at_the_end(vm) -> None:
    model, _, _ = vm
    keys = list(model.snapshot().to_dict())
    assert keys[:17] == [
        "status", "is_playing", "title", "subtitle", "position_ms", "duration_ms", "duration_known",
        "volume", "applied_volume", "volume_limited", "profile_id", "profile_name", "profile_mode",
        "output_id", "output_name", "quality", "last_event",
    ]
    assert keys[17:] == ["dsp_fallback", "dsp_requested", "dsp_unknown"]


def test_baseline_profile_follows_confirmed_then_settings(vm) -> None:
    model, player, _ = vm
    assert model.baseline_profile().id == "flat"
    player.settings.dsp_profile = "hifi"
    assert model.baseline_profile().id == "hifi"
    player.preview_dsp_profile(_draft())  # предпросмотр подтверждён, но это не база
    assert model.baseline_profile().id == "hifi"
    player.dsp.apply("night", persist=True)
    assert model.baseline_profile().id == "night"
    assert replace(model.baseline_profile(), name="x").name == "x"
