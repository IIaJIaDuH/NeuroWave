"""Home, My Wave and DJ Franky share opt-in audio and reduced-motion preferences."""

from __future__ import annotations

import os
from dataclasses import replace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtWidgets import QApplication  # noqa: E402

from neurowave.audio import NullBackend  # noqa: E402
from neurowave.franky.engine import AnalysisFrame, Pose  # noqa: E402
from neurowave.player import PlayerService  # noqa: E402
from neurowave.ui.app import _build_window  # noqa: E402
from neurowave.ui.components import wave_motion  # noqa: E402
from neurowave.ui.components.wave_art import WaveHero  # noqa: E402
from neurowave.ui.viewmodel import PlayerViewModel, UiState  # noqa: E402
from tests.conftest import FakeAdapter, make_track  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(app, tmp_path, monkeypatch):
    monkeypatch.setenv("NEUROWAVE_HOME", str(tmp_path))
    player = PlayerService(adapter=FakeAdapter(), backend=NullBackend(), prefetch=False)
    vm = PlayerViewModel(player)
    win = _build_window(vm)
    try:
        win.show()
        app.processEvents()
        yield win
    finally:
        win.close()
        vm.close()
        app.processEvents()


def test_navigation_and_actual_franky_controls(window, app):
    win = window
    assert not win._music_pages["home"].hero._timer.isActive()
    win._viewmodel.player.play_tracks([make_track(1)])
    win._refresh()
    home = win._music_pages["home"].hero
    wave = win._music_pages["wave"].hero
    assert home._timer.isActive() and not wave._timer.isActive()
    assert not win._prefs.franky_audio and home._signal._detach is None
    assert home._signal.capture._thread is None
    win._sidebar.select("franky")
    app.processEvents()
    panel = win._nowplaying.franky
    panel.audio.click()
    assert win._prefs.franky_audio
    win._sidebar.select("home")
    app.processEvents()
    assert not panel._timer.isActive() and home._signal._detach is not None
    win._sidebar.select("wave")
    app.processEvents()
    assert not home._timer.isActive() and home._signal._detach is None
    assert wave._timer.isActive() and wave._signal._detach is not None
    win._sidebar.select("franky")
    panel.reduce.click()
    win._sidebar.select("home")
    app.processEvents()
    assert not home._timer.isActive() and not wave._timer.isActive()
    assert home._signal._detach is None
    win._sidebar.select("franky")
    panel.reduce.click()
    panel.audio.click()
    win._sidebar.select("home")
    app.processEvents()
    assert home._timer.isActive() and home._signal._detach is None
    win._viewmodel.player.settings.reduced_motion = True
    win._refresh()
    assert not home._timer.isActive()
    win._viewmodel.player.settings.reduced_motion = False
    win._refresh()
    assert home._timer.isActive()
    win.hide()
    assert not home._timer.isActive() and not wave._timer.isActive()


def test_only_current_mpv_signal_drives_hero(window, monkeypatch):
    now = 10.0
    monkeypatch.setattr(wave_motion, "monotonic", lambda: now)
    vm = window._viewmodel
    pid = 456
    monkeypatch.setattr(type(vm), "franky_audio_pid", property(lambda self: pid))
    signal = wave_motion.WaveSignal(vm)
    requests = []
    frames = []
    monkeypatch.setattr(signal.capture, "select", lambda generation, p: requests.append((generation, p)))
    monkeypatch.setattr(signal.capture, "drain", lambda: [frames.pop()] if frames else [])
    playing = UiState(is_playing=True, track=make_track(1))
    try:
        signal.listen(playing)
        assert not any(signal.sample().bands)
        generation, target = requests[-1]
        assert target == pid
        now += 0.1
        frame = AnalysisFrame(generation, now, 0.8, 0.7, True, (0.0, 0.95, 0.0, 0.0, 0.0, 0.0, 0.0))
        frames.append(frame)
        pose = signal.sample()
        assert pose.bands[1] > 0.8 and not any(pose.bands[2:])
        assert pose.nod == 0
        now += 0.04
        attack = signal.sample()
        now += 0.06
        peak = signal.sample()
        assert 0 < attack.nod < peak.nod and peak.kick > 0.0
        pid += 1
        now += 0.01
        frames.append(replace(frame, captured_at=now))
        assert not any(signal.sample().bands)
        assert requests[-1][0] != generation and requests[-1][1] == pid
        signal.listen(replace(playing, applied_volume=0))
        assert not any(signal.sample().bands) and requests[-1][1] is None
        signal.listen(playing)
        signal.sample()
        assert requests[-1][1] == pid
        signal.listen(replace(playing, is_playing=False))
        signal.sample()
        assert requests[-1][1] is None
    finally:
        signal.stop()


@pytest.mark.parametrize(("width", "height"), [(900, 600), (1100, 800), (1440, 938), (1920, 1080)])
def test_responsive_sleeve_and_stable_copy(window, app, width, height):
    window.resize(width, height)
    app.processEvents()
    hero = window._music_pages["home"].hero
    assert isinstance(hero, WaveHero)
    assert hero.title.geometry().bottom() < hero.description.geometry().top()
    assert hero.description.geometry().bottom() < hero.start_button.geometry().top()
    assert hero.rect().contains(hero.start_button.geometry())
    hero._time = 0
    a = hero.grab().toImage()
    sleeve = hero._sleeve
    assert sleeve.left > hero.start_button.geometry().right()
    hero._time = 1.4
    b = hero.grab().toImage()
    assert a != b and hero._sleeve is sleeve
    assert a.copy(0, 0, 240, a.height()) == b.copy(0, 0, 240, b.height())
    hero._pose = Pose("drive", "neutral")
    dark = hero.grab().toImage()
    hero._pose = replace(hero._pose, bands=(1.0,) * 7)
    lit = hero.grab().toImage()
    # Same clock, same pose. Only changes to the lenses should alter this frame.
    assert dark != lit
    mid = round(sleeve.jack.x() * a.devicePixelRatio())
    assert dark.copy(0, 0, mid, dark.height()) == lit.copy(0, 0, mid, lit.height())
