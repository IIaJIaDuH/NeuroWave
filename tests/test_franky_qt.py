from __future__ import annotations

import os
from dataclasses import replace
from time import monotonic

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")

from PySide6.QtCore import QObject, QRectF, Qt, Signal  # noqa: E402
from PySide6.QtGui import QColor, QImage, QPainter  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from neurowave.ui.franky.motion import Pose  # noqa: E402
from neurowave.ui.franky.reactions import ReactionEvent, ReactionKind  # noqa: E402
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


def test_widget_applies_a_queued_reaction_when_enabled(app) -> None:
    class Producer(QObject):
        event = Signal(object)

    producer = Producer()
    widget = FrankyWidget()
    try:
        producer.event.connect(widget.react, Qt.ConnectionType.QueuedConnection)
        widget.show()
        widget.set_generation(4)
        widget.set_playing(True)
        producer.event.emit(ReactionEvent(ReactionKind.LIKED, 4, monotonic()))
        app.processEvents()
        assert widget.pose.eyes == "neutral"
        widget.set_automatic_reactions(True)
        producer.event.emit(ReactionEvent(ReactionKind.LIKED, 4, monotonic()))
        app.processEvents()
        assert widget.pose.eyes == "wink-left"
        widget.set_generation(5)
        producer.event.emit(ReactionEvent(ReactionKind.PLAYBACK_FAILED, 4, monotonic()))
        app.processEvents()
        assert widget.pose.eyes == "neutral"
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


@pytest.mark.parametrize(("angle", "drop"), [(0, 0), (-4, 0), (4, 0), (-4, 9), (4, 9)])
def test_neck_reaches_inside_shirt_opening(app, angle: float, drop: float) -> None:
    rig = _load_rig()
    collar = next(sprite for sprite in rig.sprites if sprite.id == "collar-front")
    assert not collar.on_head
    pose = Pose("neutral", "smile", angle, drop, 0.32)

    def render(include_collar: bool) -> QImage:
        scene = rig if include_collar else replace(rig, sprites=tuple(sprite for sprite in rig.sprites if sprite is not collar))
        image = QImage(rig.stage.size().toSize(), QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        scene.paint(painter, QRectF(image.rect()), pose)
        painter.end()
        return image

    def skin(image: QImage, x: int, y: int) -> bool:
        pixel = image.pixelColor(x, y)
        return pixel.green() > max(pixel.red(), pixel.blue()) + 25

    visible, behind_collar = render(True), render(False)
    bounds = collar.rect.toAlignedRect()
    center = int(rig.pivot.x())
    for x in range(center - 75, center + 76, 25):
        edge = next(y for y in range(collar.image.height()) if collar.image.pixelColor(x - bounds.x(), y).alpha() > 245)
        rim_y = bounds.top() + edge
        assert skin(visible, x, rim_y - 4)
        assert skin(behind_collar, x, rim_y + 8)
        assert not skin(visible, x, rim_y + 8)
