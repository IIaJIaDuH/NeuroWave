"""Приборы консоли на настоящих виджетах без рабочего стола."""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from neurowave.ui.components.badge import SIZES, face_icon  # noqa: E402
from neurowave.ui.components.knob import Knob  # noqa: E402
from neurowave.ui.components.vinyl import ARM_UP, Vinyl  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def test_face_sizes_and_state(app):
    assert [size.width() for size in face_icon().availableSizes()] == list(SIZES)
    icons = [face_icon(mode).pixmap(16).toImage() for mode in ("playing", "paused", "stopped")]
    assert icons[0] != icons[1] != icons[2]


def test_knob_keyboard_drag_and_reset(app):
    knob = Knob("Уровень")
    knob.show()
    try:
        knob.setValue(50)
        QTest.keyClick(knob, Qt.Key.Key_Up)
        assert knob.value() == 51
        QTest.mousePress(knob, Qt.MouseButton.LeftButton, pos=QPoint(30, 53))
        QTest.mouseMove(knob, QPoint(30, 21))
        QTest.mouseRelease(knob, Qt.MouseButton.LeftButton, pos=QPoint(30, 21))
        assert knob.value() == 71
        QTest.mouseDClick(knob, Qt.MouseButton.LeftButton)
        assert knob.value() == 0
    finally:
        knob.close()


def test_vinyl_has_no_background_timer(app):
    disc = Vinyl(150, arm=True)
    disc.drive(True, False)
    assert not disc._motor.isActive()
    disc.show()
    try:
        assert disc._motor.isActive()
        disc.drive(False, False)
        assert not disc._motor.isActive()
        disc.drive(True, True)
        assert not disc._motor.isActive()
        disc.drive(True, False)
        disc.hide()
        assert not disc._motor.isActive()
    finally:
        disc.close()


def test_tonearm_stops_on_hide_and_obeys_reduced_motion(app):
    disc = Vinyl(190, arm=True)
    disc.show()
    try:
        disc.drive(True, False)
        assert disc._drop.state() == disc._drop.State.Running
        disc.hide()
        assert disc._drop.state() == disc._drop.State.Stopped
        disc.show()
        disc.drive(False, True)
        assert disc._arm_angle == ARM_UP and not disc._motor.isActive()
    finally:
        disc.close()


def test_switch_does_not_keep_snapshot_or_animate_reduced_mode(app):
    from PySide6.QtWidgets import QStackedWidget, QWidget
    from neurowave.ui.components.transition import PageTransition

    pages = QStackedWidget()
    pages.addWidget(QWidget())
    pages.addWidget(QWidget())
    effect = PageTransition(pages)
    pages.show()
    try:
        effect.switch(1, False)
        assert pages.currentIndex() == 1 and effect.isVisible()
        effect.fade.setCurrentTime(effect.fade.duration())
        assert effect.isHidden() and effect.frame.isNull()
        effect.switch(0, True)
        assert pages.currentIndex() == 0 and effect.isHidden() and effect.frame.isNull()
    finally:
        pages.close()
