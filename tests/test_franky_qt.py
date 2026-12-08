from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")

from PySide6.QtCore import QObject, QRectF, Qt, Signal  # noqa: E402
from PySide6.QtGui import QColor, QImage, QPainter  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from neurowave.ui.franky.motion import Pose  # noqa: E402
from neurowave.ui.franky.widget import FrankyWidget, _load_rig  # noqa: E402


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


def test_widget_accepts_a_queued_frame_and_stops_when_hidden(app) -> None:
    class Analyzer(QObject):
        frame = Signal(float, float, bool)

    widget = FrankyWidget()
    try:
        widget.resize(350, 340)
        widget.show()
        widget.set_playing(True)
        analyzer = Analyzer()
        analyzer.frame.connect(widget.feed_audio, Qt.ConnectionType.QueuedConnection)
        analyzer.frame.emit(0.9, 0.7, True)
        QTest.qWait(125)
        assert widget.pose.drop > 0
        widget.express("wink-left")
        assert widget.pose.eyes == "wink-left"
        widget.set_reduced_motion(True)
        assert widget.pose.angle == widget.pose.drop == 0
        assert widget.grab().size() == widget.size()
        widget.hide()
        assert not widget._timer.isActive()
    finally:
        widget.close()


def test_visor_and_equalizer_change_brightness_when_lit(app) -> None:
    rig = _load_rig()
    assert len(rig.eyes) == 6
    assert len(rig.mouths) == 8

    def render(light: float) -> QImage:
        image = QImage(530, 500, QImage.Format.Format_RGB32)
        image.fill(QColor("#101119"))
        painter = QPainter(image)
        rig.paint(painter, QRectF(image.rect()), Pose("neutral", "smile", 0, 0, light))
        painter.end()
        return image

    dim, bright = render(0.32), render(1.0)
    scale = 500 / rig.stage.height()
    for sprite in rig.sprites:
        if sprite.id in rig.lights:
            bounds = sprite.rect.toAlignedRect()
            changed = 0
            for y in range(int(bounds.top() * scale), int(bounds.bottom() * scale)):
                for x in range(int(bounds.left() * scale), int(bounds.right() * scale)):
                    low = dim.pixelColor(x, y)
                    high = bright.pixelColor(x, y)
                    changed += high.lightness() - low.lightness() > 8
            assert changed >= 12, sprite.id
