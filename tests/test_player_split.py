"""WO-16: DspController.preselect и границы модулей после разгрузки плеера."""

from __future__ import annotations

from pathlib import Path

from neurowave.audio import NullBackend
from neurowave.audio.dsp_controller import DspController, DspStatus
from neurowave.audio.dsp_profiles import DspMode, get_profile
from neurowave.config import Settings
from neurowave.player import PlayerService
from tests.conftest import FakeAdapter

SRC = Path(__file__).resolve().parents[1] / "src" / "neurowave"


def test_preselect_touches_neither_backend_nor_listener() -> None:
    backend = NullBackend()
    events: list[tuple[str, dict]] = []
    controller = DspController(backend, settings=Settings(), listener=lambda n, p: events.append((n, p)))
    profile = get_profile("hifi")

    status = controller.preselect(profile)

    assert backend.calls == []
    assert events == []
    assert controller.status is status
    assert status == DspStatus(profile=profile, mode=profile.mode, graph=None, confirmed=False)


def test_preselect_explicit_mode_and_internal_state_untouched() -> None:
    controller = DspController(NullBackend(), settings=Settings())
    profile = get_profile("hifi")
    before = (controller._verified, controller._graph, controller._last_attempt)

    status = controller.preselect(profile, DspMode.PURE)

    assert status.mode is DspMode.PURE
    assert (controller._verified, controller._graph, controller._last_attempt) == before
    assert controller.settings is not None and controller.settings.dsp_profile != "hifi"


def test_set_dsp_profile_without_mpv_keeps_previous_status_shape() -> None:
    backend = NullBackend()
    backend.is_running = False  # type: ignore[attr-defined]
    player = PlayerService(adapter=FakeAdapter(), backend=backend, settings=Settings(), prefetch=False)
    try:
        status = player.set_dsp_profile("hifi")
        profile = get_profile("hifi")
        assert status == DspStatus(profile=profile, mode=profile.mode, graph=None, confirmed=False)
        assert player.dsp.status is status
        assert player.settings.dsp_profile == "hifi"
        assert not [c for c in backend.calls if c[0] == "af"]
    finally:
        player.close()


def test_set_dsp_mode_without_mpv_keeps_previous_status_shape() -> None:
    backend = NullBackend()
    backend.is_running = False  # type: ignore[attr-defined]
    player = PlayerService(adapter=FakeAdapter(), backend=backend, settings=Settings(), prefetch=False)
    try:
        status = player.set_dsp_mode("pure")
        assert status.mode is DspMode.PURE
        assert status.graph is None and status.confirmed is False
        assert status.profile is not None and status.profile.id == "flat"
        assert player.dsp.status is status
    finally:
        player.close()


def test_dsp_status_is_assigned_only_by_dsp_controller() -> None:
    offenders = []
    for path in SRC.rglob("*.py"):
        if path.name == "dsp_controller.py" and path.parent.name == "audio":
            continue
        text = path.read_text(encoding="utf-8")
        if "dsp.status =" in text:
            offenders.append(str(path.relative_to(SRC)))
    assert offenders == []
