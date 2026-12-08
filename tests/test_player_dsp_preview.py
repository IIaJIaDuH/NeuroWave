"""Предпросмотр профиля звука (UI-03, B1): без записи в настройки.

Гейт 2 плана: несохранённый черновик, применённый на слух, не должен
попасть в `settings.dsp_profile`. Иначе после перезапуска `sync()` не найдёт
такой профиль и молча поставит другой.
"""

from __future__ import annotations

from dataclasses import replace

from neurowave.audio import NullBackend
from neurowave.audio.dsp_controller import DspController
from neurowave.audio.dsp_profiles import BUILTIN_PROFILES, AudioProfile, EqBand
from neurowave.config import Settings
from neurowave.errors import PlayerError
from neurowave.player import PlayerService
from tests.conftest import FakeAdapter


class RefusingBackend(NullBackend):
    """mpv, который отказывается принимать фильтры с усилением."""

    def set_audio_filter(self, graph: str) -> None:
        if "g=7" in graph:
            raise PlayerError("mpv отказал")
        super().set_audio_filter(graph)


def _draft(gain: float = 3.0, profile_id: str = "draft-x") -> AudioProfile:
    return AudioProfile(
        id=profile_id,
        name="Черновик",
        bands=(EqBand(kind="peaking", frequency_hz=1000.0, gain_db=gain, q=1.0),),
    )


def _player(running: bool, backend: NullBackend | None = None, dsp_profile: str = "flat") -> PlayerService:
    backend = backend or NullBackend()
    backend.is_running = running
    return PlayerService(
        adapter=FakeAdapter(), backend=backend, settings=Settings(dsp_profile=dsp_profile), prefetch=False
    )


def test_preview_with_running_mpv_applies_without_persisting() -> None:
    player = _player(True, dsp_profile="hifi")
    draft = _draft()
    status = player.preview_dsp_profile(draft)
    assert status.confirmed is True and status.profile == draft
    assert "g=3" in (player.backend.audio_filter_value or "")  # type: ignore[attr-defined]
    assert player.settings.dsp_profile == "hifi"


def test_preview_without_mpv_preselects_without_persisting() -> None:
    player = _player(False, dsp_profile="hifi")
    draft = _draft()
    status = player.preview_dsp_profile(draft)
    assert status.profile == draft and status.confirmed is False
    assert player.dsp.status.profile == draft
    assert player.settings.dsp_profile == "hifi"


def test_set_dsp_profile_with_unsaved_draft_does_not_touch_settings() -> None:
    for running in (True, False):
        player = _player(running, dsp_profile="hifi")
        player.set_dsp_profile(_draft())
        assert player.settings.dsp_profile == "hifi", running
        assert player.dsp.status.profile is not None and player.dsp.status.profile.id == "draft-x"


def test_set_dsp_profile_with_saved_profile_persists() -> None:
    player = _player(True)
    saved = player.save_profile(_draft())
    player.set_dsp_profile(saved)
    assert player.settings.dsp_profile == "draft-x"


def test_set_dsp_profile_by_id_still_persists() -> None:
    player = _player(False)
    player.set_dsp_profile("night")
    assert player.settings.dsp_profile == "night"


def test_edited_copy_of_saved_profile_is_a_draft() -> None:
    player = _player(True, dsp_profile="hifi")
    saved = player.save_profile(_draft())
    player.set_dsp_profile(replace(saved, preamp_db=-2.0))
    assert player.settings.dsp_profile == "hifi"


def test_edited_builtin_is_a_draft() -> None:
    player = _player(True, dsp_profile="flat")
    edited = replace(BUILTIN_PROFILES["hifi"], preamp_db=-3.0)
    player.set_dsp_profile(edited)
    assert player.settings.dsp_profile == "flat"


def test_builtin_object_persists() -> None:
    player = _player(False, dsp_profile="flat")
    player.set_dsp_profile(BUILTIN_PROFILES["hifi"])
    assert player.settings.dsp_profile == "hifi"


def test_restart_after_preview_restores_saved_profile() -> None:
    """Гейт 2: «перезапуск» (sync на новом контроллере) возвращает прежний."""
    player = _player(True, dsp_profile="hifi")
    player.preview_dsp_profile(_draft())
    player.set_dsp_profile(_draft(gain=4.0))
    backend = NullBackend()
    backend.is_running = True
    fresh = DspController(backend, settings=player.settings)
    status = fresh.sync()
    assert status.profile is not None and status.profile.id == "hifi"
    assert status.fallback is False


def test_failed_preview_keeps_previous_and_settings() -> None:
    backend = RefusingBackend()
    player = _player(True, backend=backend, dsp_profile="hifi")
    player.dsp.apply("hifi", persist=False)
    status = player.preview_dsp_profile(_draft(gain=7.0))
    assert status.fallback is True and status.requested == "draft-x"
    assert status.profile is not None and status.profile.id == "hifi"
    assert player.settings.dsp_profile == "hifi"
