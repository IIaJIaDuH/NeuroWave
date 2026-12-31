"""Спектр и уровни в Sound Lab, Qt offscreen: подписка, честные состояния, жизненный цикл."""

from __future__ import annotations

import math
import os
import sys
import time
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets", reason="нет PySide6")
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from neurowave.audio import NullBackend  # noqa: E402
from neurowave.franky.capture import LIVE, NO_AUDIO, NO_NUMPY  # noqa: E402
from neurowave.franky.levels import BANDS, LevelFrame  # noqa: E402
from neurowave.player import PlayerService  # noqa: E402
from neurowave.ui.app import _build_window  # noqa: E402
from neurowave.ui.components import spectrum as module  # noqa: E402
from neurowave.ui.components.spectrum import IDLE, OFF, STATUS, SignalDeck, db_text, fall  # noqa: E402
from neurowave.ui.state import UiPreferences  # noqa: E402
from neurowave.ui.viewmodel import PlayerViewModel, UiState  # noqa: E402
from tests.conftest import FakeAdapter  # noqa: E402

SILENCE = -math.inf
TONE = """
import math, struct, sys, time
n = 0
while True:
    sys.stdout.buffer.write(b"".join(struct.pack("<hh", v, v // 2) for v in (
        int(16384 * math.sin(2 * math.pi * 1000 * (n + i) / 48000)) for i in range(960))))
    sys.stdout.flush()
    n += 960
    time.sleep(0.02)
"""


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def lab(app, tmp_path, monkeypatch):
    """Окно на разделе Sound Lab; состояние плеера и PID задаёт тест."""
    monkeypatch.setenv("NEUROWAVE_HOME", str(tmp_path))
    player = PlayerService(adapter=FakeAdapter(), backend=NullBackend(), prefetch=False)
    vm = PlayerViewModel(player)
    state = SimpleNamespace(playing=True, pid=500)
    monkeypatch.setattr(vm, "snapshot", lambda: UiState(is_playing=state.playing))
    monkeypatch.setattr(type(vm), "franky_audio_pid", property(lambda self: state.pid))
    vm.pcm._lookup = lambda pid: None
    window = _build_window(vm, UiPreferences(section="soundlab"))
    window.show()
    app.processEvents()
    item = SimpleNamespace(window=window, vm=vm, player=player, state=state, prefs=window._prefs, app=app)
    item.card = window._soundlab.analyzer
    try:
        yield item
    finally:
        window.close()
        vm.close()
        app.processEvents()
    assert vm.pcm._thread is None and vm.pcm.consumers == 0


def _wait(app, test, timeout=5.0):
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        app.processEvents()
        if test():
            return
        time.sleep(0.005)
    raise AssertionError("не дождались состояния окна")


@pytest.fixture
def scripted(lab, monkeypatch):
    """Кадры и статус подставляются: проверяется только экран."""
    frames: list[LevelFrame] = []
    requests: list[tuple[int, int | None]] = []
    status = [LIVE]

    def drain():
        out, frames[:] = tuple(frames), []
        return out

    monkeypatch.setattr(lab.card.capture, "select", lambda generation, pid: requests.append((generation, pid)))
    monkeypatch.setattr(lab.card.capture, "drain", drain)
    monkeypatch.setattr(type(lab.card.capture), "status", property(lambda self: status[0]))
    clock = [100.0]
    monkeypatch.setattr(module, "monotonic", lambda: clock[0])
    lab.card.toggle.setChecked(True)
    lab.card._timer.setInterval(10_000_000)  # кадры двигает тест

    def feed(level=-20.0, peak=(-6.0, -12.0), rms=(-9.0, -15.0), generation=None, age=0.0):
        g = lab.card._generation if generation is None else generation
        frames.append(LevelFrame(g, clock[0] - age, (level,) * BANDS, peak, rms))

    return SimpleNamespace(feed=feed, clock=clock, requests=requests, status=status, step=lab.card._advance)


def _numbers(card):
    return [card.numbers[name, column].text() for name in ("Пик", "RMS") for column in (0, 1)]


def test_off_by_default_and_does_not_touch_capture(lab):
    assert not lab.prefs.soundlab_analyzer and not lab.card.toggle.isChecked()
    assert lab.card.body.isHidden() and lab.card.status.text() == OFF
    lab.window._refresh()
    assert lab.vm.pcm._thread is None and lab.card._detach is None


def test_real_recorder_to_numbers_on_screen(lab):
    pytest.importorskip("numpy")
    lab.vm.pcm._lookup = lambda pid: [sys.executable, "-c", TONE]
    lab.card.toggle.click()
    assert lab.prefs.soundlab_analyzer
    _wait(lab.app, lambda: lab.card.numbers["RMS", 0].text() == "−9.0")
    assert _numbers(lab.card)[:3] == ["−6.0", "−12.0", "−9.0"]
    assert lab.card.status.text() == STATUS[LIVE]
    bands = lab.card.spectrum.bands
    assert len(bands) == 32
    assert abs((bands.index(max(bands)) + 0.5) / 32 - lab.card.spectrum.position(1000)) < 1 / 32
    lab.card.toggle.click()
    assert lab.card.spectrum.bands == () and _numbers(lab.card) == ["—"] * 4
    _wait(lab.app, lambda: lab.vm.pcm._thread is None)


def test_every_way_of_hiding_releases_the_consumer(lab):
    card, vm = lab.card, lab.vm
    card.toggle.setChecked(True)
    running = lambda: card._detach is not None and card._timer.isActive() and vm.pcm.consumers == 1  # noqa: E731
    stopped = lambda: card._detach is None and not card._timer.isActive() and vm.pcm.consumers == 0  # noqa: E731
    assert running()
    lab.window._sidebar.select("queue")
    lab.app.processEvents()
    assert stopped()
    lab.window._sidebar.select("soundlab")
    lab.app.processEvents()
    assert running()
    lab.window.hide()
    assert stopped()
    lab.window.show()
    lab.app.processEvents()
    assert running()
    lab.window.setWindowState(Qt.WindowState.WindowMinimized)
    lab.window._refresh()
    assert stopped()
    lab.window.setWindowState(Qt.WindowState.WindowNoState)
    lab.app.processEvents()
    lab.window._refresh()
    assert running()
    lab.window.resize(900, 600)
    lab.app.processEvents()
    bar = lab.window._soundlab.widget.verticalScrollBar()
    bar.setValue(bar.maximum())
    lab.app.processEvents()
    lab.window._refresh()
    assert stopped()
    bar.setValue(0)
    lab.app.processEvents()
    lab.window._refresh()
    assert running()
    lab.state.playing = False
    lab.window._refresh()
    assert stopped() and card.status.text() == IDLE
    lab.state.playing = True
    lab.window._refresh()
    assert running()
    card.toggle.setChecked(False)
    assert stopped() and card.status.text() == OFF


def test_no_listener_is_left_behind(lab):
    def listeners():
        return len(lab.player._listeners), len(lab.vm.dispatcher._completion_listeners)

    before = listeners()
    for _ in range(5):
        lab.card.toggle.click()
    assert listeners() == (before[0] + 1, before[1] + 1)
    lab.card.toggle.click()
    assert listeners() == before


def test_restarted_mpv_does_not_continue_old_levels(lab, scripted):
    scripted.feed(-10.0, peak=(-1.0, -1.0))
    scripted.step()
    old = lab.card._generation
    lab.state.pid = 777  # события об этом может не быть
    scripted.step()
    assert scripted.requests[-1] == (old + 1, 777)
    assert lab.card.spectrum.bands == () and _numbers(lab.card) == ["—"] * 4
    scripted.feed(-57.0, peak=(-50.0, -50.0))
    scripted.step()
    assert _numbers(lab.card)[0] == "−50.0" and max(lab.card.spectrum.bands) < -50


def test_peak_survives_a_slow_gui(lab, scripted):
    scripted.feed(peak=(-1.0, -1.0), rms=(-2.0, -2.0), age=0.4)
    scripted.feed(peak=(-40.0, -40.0), rms=(-45.0, -45.0))
    scripted.step()
    assert _numbers(lab.card) == ["−1.0", "−1.0", "−45.0", "−45.0"]


def test_bars_glide_down_at_the_documented_rate(lab, scripted):
    lab.card.band_buttons[64].click()
    scripted.feed(-10.0)
    scripted.step()
    scripted.clock[0] += 0.1
    scripted.feed(-80.0)
    scripted.step()
    assert lab.card.spectrum.bands == pytest.approx((-14.5,) * 64)


def test_screen_reader_gets_the_value(lab, scripted):
    from PySide6.QtGui import QAccessible

    scripted.feed(peak=(-6.0, -12.0))
    scripted.step()
    text = QAccessible.queryAccessibleInterface(lab.card.numbers["Пик", 0])
    assert text.text(QAccessible.Text.Name) == "−6.0"
    assert text.text(QAccessible.Text.Description) == "Пик L, dBFS"
    status = QAccessible.queryAccessibleInterface(lab.card.status)
    assert status.text(QAccessible.Text.Name) == STATUS[LIVE]


def _pixel(image, x, y):
    ratio = image.devicePixelRatio()
    return image.pixelColor(int(x * ratio), int(y * ratio)).name().upper()


def test_drawn_heights_match_the_scale(app):
    view = module.SpectrumView()
    view.resize(400, 200)
    view.show_bands((-45.0,) * 32, 32)
    image = view.grab().toImage()
    # График занимает y от 8 до 178; −45 dBFS из −90 это ровно середина.
    column = 38 + 354 / 32 / 2
    # Столбики раскрашены по частоте, поэтому сверяется яркость, а не точный цвет.
    lit = [image.pixelColor(round(column), y).lightness() for y in (90, 97)]
    assert lit[0] < 40 < 120 < lit[1]
    bars = module.LevelBars()
    bars.resize(82, 216)
    bars.show_levels(((-6.0, -60.0), (-30.0, -60.0)))
    image = bars.grab().toImage()
    # Шкала 200 точек на 60 дБ: RMS −30 дБ это y=108, пик −6 дБ это y=28. Второй канал пуст.
    assert _pixel(image, 40, 104) == module.DEEP_SPACE.midnight and _pixel(image, 40, 112) == module.DEEP_SPACE.cyan
    assert _pixel(image, 40, 28) == module.DEEP_SPACE.ivory
    assert _pixel(image, 66, 112) == module.DEEP_SPACE.midnight


@pytest.mark.parametrize("count", [32, 64])
def test_frequency_labels_sit_on_real_band_edges(app, count):
    from neurowave.franky.levels import band_edges_hz

    view = module.SpectrumView()
    view.show_bands((), count)
    for i, edge in enumerate(band_edges_hz(count)[:-1]):
        assert view.position(edge) == pytest.approx(i / count)
    assert view.position(1) == 0.0 and view.position(30_000) == 1.0


def test_noise_below_the_scale_does_not_repaint(lab, scripted, monkeypatch):
    painted = []
    for widget in (lab.card.spectrum, lab.card.bars):
        monkeypatch.setattr(widget, "update", lambda: painted.append(1))
    for level in (-97.0, -96.0, -98.0):
        scripted.feed(level - 10, (level, level), (level, level))
        scripted.step()
        scripted.clock[0] += 0.05
    assert len(painted) == 2


def test_pause_event_does_not_wait_for_the_next_window_refresh(lab, scripted):
    scripted.feed()
    scripted.step()
    assert _numbers(lab.card)[0] == "−6.0"
    lab.card._events.append("paused")
    scripted.step()
    assert lab.card._detach is None and lab.card.spectrum.bands == () and _numbers(lab.card) == ["—"] * 4
    assert scripted.requests[-1][1] is None


@pytest.mark.parametrize("name", ["track", "seek", "output", "resumed"])
def test_context_change_drops_levels_and_old_generation(lab, scripted, name):
    scripted.feed()
    scripted.step()
    old = lab.card._generation
    lab.card._events.append(name)
    scripted.feed(peak=(0.0, 0.0), generation=old)
    scripted.step()
    assert lab.card._generation == old + 1 and scripted.requests[-1] == (old + 1, 500)
    assert lab.card.spectrum.bands == () and _numbers(lab.card) == ["—"] * 4
    scripted.feed(peak=(-1.0, -2.0))
    scripted.step()
    assert _numbers(lab.card)[:2] == ["−1.0", "−2.0"]


def test_lost_stream_shows_unavailable_not_the_last_level(lab, scripted):
    scripted.feed()
    scripted.step()
    assert lab.card.bars.levels is not None
    scripted.clock[0] += 0.3
    scripted.status[0] = module.NO_AUDIO
    scripted.feed(age=0.4)  # опоздавший кадр
    scripted.step()
    assert lab.card.spectrum.bands == () and lab.card.bars.levels is None
    assert _numbers(lab.card) == ["—"] * 4 and "Недоступно" in lab.card.status.text()
    lab.state.pid = None
    scripted.status[0] = module.WAIT
    scripted.step()
    assert "Недоступно" in lab.card.status.text() and scripted.requests[-1][1] is None


def test_silence_is_a_measurement_not_absence(lab, scripted):
    scripted.feed(SILENCE, (SILENCE, SILENCE), (SILENCE, SILENCE))
    scripted.step()
    assert _numbers(lab.card) == ["−∞"] * 4 and len(lab.card.spectrum.bands) == 32
    assert lab.card.status.text() == STATUS[LIVE]


def test_peak_between_repaints_is_kept_and_then_released(lab, scripted):
    scripted.feed(peak=(-0.5, -20.0))
    scripted.feed(peak=(-30.0, -10.0))
    scripted.step()
    assert _numbers(lab.card)[:2] == ["−0.5", "−10.0"]
    scripted.clock[0] += 0.5
    scripted.feed(peak=(-30.0, -30.0))
    scripted.step()
    assert _numbers(lab.card)[:2] == ["−0.5", "−10.0"]
    scripted.clock[0] += 0.6
    scripted.feed(peak=(-30.0, -30.0))
    scripted.step()
    assert _numbers(lab.card)[:2] == ["−30.0", "−30.0"]


def test_band_choice_is_instant_and_remembered(lab, scripted):
    scripted.feed(-20.0)
    scripted.step()
    assert len(lab.card.spectrum.bands) == 32
    assert lab.card.spectrum.bands[0] == pytest.approx(-16.99, abs=0.01)
    generation, requests = lab.card._generation, len(scripted.requests)
    lab.card.band_buttons[64].click()
    assert lab.prefs.soundlab_bands == 64 and len(scripted.requests) == requests
    scripted.feed(-20.0)
    scripted.step()
    assert lab.card.spectrum.bands == pytest.approx((-20.0,) * 64)
    assert lab.card._generation == generation  # запись не перезапускалась


@pytest.mark.parametrize("place", ["настройки", "кабина Франки"])
def test_reduced_motion_slows_updates_and_removes_glide(lab, scripted, place):
    if place == "настройки":
        lab.player.settings.reduced_motion = True
    else:
        lab.card._prefs.franky_reduced = True
    lab.window._refresh()
    assert lab.card._timer.interval() == module.REDUCED_INTERVAL_MS
    scripted.feed(-10.0)
    scripted.step()
    scripted.clock[0] += 0.25
    scripted.feed(-80.0)
    scripted.step()
    assert max(lab.card.spectrum.bands) < -70


def test_without_numpy_the_page_opens_and_explains(lab, monkeypatch):
    monkeypatch.setitem(sys.modules, "numpy", None)
    lab.card.toggle.setChecked(True)
    _wait(lab.app, lambda: lab.card.status.text() == NO_NUMPY)
    assert lab.card.spectrum.bands == () and _numbers(lab.card) == ["—"] * 4


@pytest.mark.parametrize("width", [900, 1100, 1440, 1920])
def test_layout_fits(lab, scripted, width):
    lab.window.resize(width, 800)
    scripted.feed()
    scripted.step()
    lab.app.processEvents()
    card = lab.card
    viewport = lab.window._soundlab.widget.viewport()
    assert card.width() <= viewport.width()
    for child in (card.spectrum, card.bars, *card.band_buttons.values(), *card.numbers.values()):
        corner = child.mapTo(card, child.rect().bottomRight())
        assert card.rect().contains(corner)
    # Переключатель и стрелки стоят на первом экране, в приборной панели пульта.
    outputs = lab.window._soundlab.rack.outputs
    for child in (card.toggle, *card.needles):
        assert outputs.rect().contains(child.mapTo(outputs, child.rect().bottomRight()))
    before = card.spectrum.grab().toImage()
    card.spectrum.show_bands((), 32)
    assert card.spectrum.grab().toImage() != before


def test_saved_choice_restores(app, tmp_path, monkeypatch):
    monkeypatch.setenv("NEUROWAVE_HOME", str(tmp_path))
    vm = PlayerViewModel(PlayerService(adapter=FakeAdapter(), backend=NullBackend(), prefetch=False))
    window = _build_window(vm, UiPreferences(soundlab_analyzer=True, soundlab_bands=64))
    try:
        card = window._soundlab.analyzer
        assert card.toggle.isChecked() and card.band_buttons[64].isChecked() and not card.body.isHidden()
        assert vm.pcm.consumers == 0  # раздел закрыт: включённый переключатель сам захват не начинает
    finally:
        window.close()
        vm.close()


def test_text_and_ballistics():
    assert [db_text(v) for v in (None, SILENCE, -0.0004, 0.0, -10.0, -23.456)] == ["—", "−∞", "0.0", "0.0", "−10.0", "−23.5"]
    assert fall(-20.0, -10.0, 0.05) == -10.0
    assert fall(-20.0, -80.0, 0.1) == pytest.approx(-24.5)
    assert fall(-89.0, SILENCE, 5.0) == module.FLOOR_DB


def test_stage_is_independent_and_releases_the_shared_capture(lab):
    window = lab.window
    window._sidebar.select("nowplaying")
    window._nowplaying.mode_buttons["spectrum"].click()
    stage = window._nowplaying.scope
    lab.app.processEvents()
    assert not stage.toggle.isChecked() and lab.vm.pcm.consumers == 0
    stage.toggle.click()
    _wait(lab.app, lambda: lab.vm.pcm.consumers == 1)
    stage.band_buttons[64].click()
    assert lab.prefs.stage_analyzer and not lab.prefs.soundlab_analyzer
    window._sidebar.select("soundlab")
    _wait(lab.app, lambda: lab.vm.pcm.consumers == 0)
    assert not lab.card.toggle.isChecked()
    lab.card.toggle.click()
    assert lab.card.band_buttons[64].isChecked()
    window._sidebar.select("nowplaying")
    _wait(lab.app, lambda: lab.vm.pcm.consumers == 1)
    assert lab.card._detach is None and stage._detach is not None


def test_analog_readout_is_rms_and_blanks_on_loss(lab, scripted):
    scripted.feed(rms=(-30.0, -15.0))
    scripted.step()
    left, right = lab.card.needles
    assert (left._target, right._target) == (0.5, 0.75)
    lab.card.toggle.click()
    assert not any(dial.has_signal for dial in lab.card.needles)


def test_deck_and_spectrum_share_one_switch(lab):
    """Переключили у пластинки — на «Спектре» та же галка, и захват не остаётся тайно включённым."""
    window = lab.window
    window.resize(1440, 900)
    window._sidebar.select("nowplaying")
    page = window._nowplaying
    deck, stage = window.findChild(SignalDeck), page.scope
    assert deck is not None

    def show(mode):
        page.mode_buttons[mode].click()
        lab.app.processEvents()

    show("spectrum")
    stage.toggle.click()
    show("minimal")
    assert deck.isVisible() and deck.toggle.isChecked()
    deck.toggle.click()
    show("spectrum")
    assert not stage.toggle.isChecked() and not lab.prefs.stage_analyzer
    _wait(lab.app, lambda: lab.vm.pcm.consumers == 0)


def test_reason_is_visible_next_to_the_needles(lab):
    lab.window.resize(1280, 800)
    lab.app.processEvents()
    lab.state.pid = None
    lab.card.toggle.click()
    lab.app.processEvents()
    assert lab.card.mirror.text() == lab.card.status.text() == STATUS[NO_AUDIO]
    assert not lab.card.mirror.visibleRegion().isEmpty()


def test_deck_hint_keeps_its_meaning(lab):
    """Прибор узкий: обрезанное «Недоступно» читалось как «Доступно»."""
    deck = lab.window.findChild(SignalDeck)
    deck.toggle.setChecked(True)
    deck._say(STATUS[NO_AUDIO])
    assert deck._hint() == "НЕТ ПОТОКА MPV"
