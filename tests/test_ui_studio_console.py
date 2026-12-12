"""Regression coverage for the radio console's custom Qt controls."""

from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets", reason="нет PySide6")

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QStyle, QStyleOptionSlider  # noqa: E402

from neurowave.ui.components.cover import placeholder_pixmap  # noqa: E402
from neurowave.ui.components.sidebar import Sidebar  # noqa: E402
from neurowave.ui.components.topbar import Topbar  # noqa: E402
from neurowave.ui.components.transport import ConsoleSlider, IconButton  # noqa: E402
from neurowave.ui.theme import build_stylesheet  # noqa: E402
from neurowave.ui.viewmodel import UiState  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.mark.parametrize("volume", [False, True])
def test_console_slider_keeps_native_keyboard_and_drag(app, volume):
    slider = ConsoleSlider(volume=volume)
    slider.setRange(0, 100)
    slider.setValue(25)
    slider.resize(300, 20)
    slider.show()
    try:
        app.processEvents()
        QTest.keyClick(slider, Qt.Key.Key_Right)
        assert slider.value() == 26
        option = QStyleOptionSlider()
        slider.initStyleOption(option)
        handle = slider.style().subControlRect(
            QStyle.ComplexControl.CC_Slider, option, QStyle.SubControl.SC_SliderHandle, slider
        )
        QTest.mousePress(slider, Qt.MouseButton.LeftButton, pos=handle.center())
        assert slider.isSliderDown()
        target = QPoint(225, handle.center().y())
        QTest.mouseMove(slider, target)
        QTest.mouseRelease(slider, Qt.MouseButton.LeftButton, pos=target)
        assert 70 <= slider.value() <= 80
        assert not slider.isSliderDown()
        slider.setEnabled(False)
        before = slider.value()
        QTest.keyClick(slider, Qt.Key.Key_Left)
        assert slider.value() == before
        assert not slider.grab().isNull()
    finally:
        slider.close()


def test_deck_play_key_does_not_look_active_when_disabled(app):
    play = IconButton("play", "Воспроизвести", 46, primary=True)
    assert play.width() > play.height()
    lit = play.grab().toImage()
    play.setDisabled(True)
    dark = play.grab().toImage()
    assert lit.pixelColor(lit.width() // 5, lit.height() // 2).lightness() > dark.pixelColor(
        dark.width() // 5, dark.height() // 2
    ).lightness()
    assert play.accessibleName() == "Воспроизвести"


def test_sidebar_collapsing_does_not_change_selection(app):
    calls = []
    side = Sidebar(calls.append)
    side.setStyleSheet(build_stylesheet())
    side.resize(side.width(), 720)
    side.show()
    try:
        side.select("library")
        for shrink in (True, False, True):
            side.set_collapsed(shrink)
            app.processEvents()
            assert side.buttons["library"].isChecked()
            assert side.buttons["library"].accessibleName() == "Медиатека"
            assert bool(side.buttons["library"].text()) is not shrink
        assert calls == ["library"]
    finally:
        side.close()


def test_quality_uses_snapshot_and_never_claims_pure_when_unknown(app):
    top = Topbar(lambda: None)
    top.resize(1280, top.height())
    top.update_state(UiState(quality="FLAC", dsp_unknown=True, profile_mode="pure"))
    assert top._mode.text() != "PURE"
    assert top._quality.text() == "FLAC"
    assert not top._quality.isHidden()
    top.resize(900, top.height())
    top.update_state(UiState(quality="MP3 320 kbps"))
    assert top._quality.isHidden()
    assert top._mode.text() == "PURE"
    top.resize(1280, top.height())
    top.update_state(UiState())
    assert top._quality.isHidden()


def test_sleeves_are_stable_across_cache_hits_and_distinct_per_track(app):
    first = placeholder_pixmap(40, 2, "local:01")
    assert first.cacheKey() == placeholder_pixmap(40, 2, "local:01").cacheKey()
    assert first.toImage() != placeholder_pixmap(40, 2, "local:02").toImage()
