"""Прямой привод. Статичный блик и бороздки кешируются, вращается этикетка."""

from time import monotonic
from PySide6.QtCore import Qt, QPointF, QRectF, QTimer, QVariantAnimation, QEasingCurve
from PySide6.QtGui import QPainter, QConicalGradient, QColor, QPen, QPixmap, QPainterPath
from ..theme import DEEP_SPACE as t
from .cover import CoverView, placeholder_pixmap
from .plate import gradient, lamp, bolt


def platter(side: int, dpr: float) -> QPixmap:
    size = round(side * dpr)
    pix = QPixmap(size, size)
    pix.setDevicePixelRatio(dpr)
    pix.fill(Qt.GlobalColor.transparent)
    with QPainter(pix) as p:
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.translate(side / 2, side / 2)
        p.scale(side / 400, side / 400)
        p.setPen(QPen(QColor(t.black), 3))
        p.setBrush(gradient(-200, 400, t.rim, t.black, t.steel))
        p.drawEllipse(QPointF(), 198, 198)
        p.setPen(QPen(QColor(t.black), 9))
        p.setBrush(QColor(t.panel))
        p.drawEllipse(QPointF(), 191, 191)
        p.setPen(QPen(QColor(t.rim), 3, Qt.PenStyle.DotLine))
        p.drawEllipse(QPointF(), 192, 192)
        g = QConicalGradient(0, 0, 15)
        for i, c in enumerate(
            ["#0d0e12", "#14151a", "#989692", "#1d1e24", "#0a0b0d", "#15161a", "#545666", "#07080a"] * 2 + ["#0d0e12"]
        ):
            g.setColorAt(i / 16, QColor(c))
        p.setBrush(g)
        p.setPen(QPen(QColor(t.black), 2))
        p.drawEllipse(QPointF(), 186, 186)
        p.setBrush(Qt.BrushStyle.NoBrush)
        for i in range(76, 186, 2):
            p.setPen(QPen(QColor(0, 0, 0, 180 if i % 26 == 0 else 80), 1.4 if i % 26 == 0 else 0.7))
            p.drawEllipse(QPointF(), i, i)
        p.setPen(QPen(QColor(t.mint), 1.4))
        p.drawEllipse(QPointF(), 73, 73)
        for start, color in ((125, t.mint), (298, t.violet), (323, t.cyan)):
            for width, alpha in ((19,0.04),(9,0.09),(2,0.38)):
                p.setOpacity(alpha)
                p.setPen(QPen(QColor(color),width))
                p.drawArc(QRectF(-187,-187,374,374), start*16, 22*16)
        p.setOpacity(1)
    return pix


class Vinyl(CoverView):
    def __init__(self, *args, arm: bool = False, **kwargs):
        super().__init__(*args, **kwargs)
        self.arm = arm
        self.setObjectName("Transparent")
        self._angle = 0.0
        self._down = False
        self._arm_angle = -2.0
        self._drop = QVariantAnimation(self)
        self._drop.setDuration(290)
        self._drop.setEasingCurve(QEasingCurve.Type.InOutSine)
        self._drop.valueChanged.connect(self._pose_arm)
        self._spinning = False
        self._last = 0.0
        self._deck: QPixmap | None = None
        self._motor = QTimer(self)
        self._motor.setInterval(40)
        self._motor.timeout.connect(self._turn)

    def _turn(self):
        now = monotonic()
        self._angle = (self._angle + min(0.1, now - self._last) * 200) % 360
        self._last = now
        self.update()

    def _pose_arm(self, angle):
        self._arm_angle = angle
        self.update()

    def drive(self, playing: bool, reduced: bool):
        if self.arm and (self._down != playing or (reduced and self._drop.state() == QVariantAnimation.State.Running)):
            self._down = playing
            self._drop.stop()
            target = 21.0 if playing else -2.0
            if reduced or not self.isVisible():
                self._pose_arm(target)
            else:
                self._drop.setStartValue(self._arm_angle)
                self._drop.setEndValue(target)
                self._drop.start()
        self._spinning = playing and not reduced
        self._sync()

    def _sync(self):
        if not self._spinning or not self.isVisible() or self.window().isMinimized():
            self._motor.stop()
        elif not self._motor.isActive():
            self._last = monotonic()
            self._motor.start()

    def showEvent(self, event):
        super().showEvent(event)
        self._sync()

    def hideEvent(self, event):
        self._motor.stop()
        self._drop.stop()
        self._arm_angle = 21.0 if self._down else -2.0
        super().hideEvent(event)

    def paintEvent(self, event):
        side = self.width()
        if not self._deck or self._deck.width() != round(side * self.devicePixelRatioF()):
            self._deck = platter(side, self.devicePixelRatioF())
        with QPainter(self) as p:
            p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
            p.drawPixmap(0, 0, self._deck)
            p.scale(side / 400, side / 400)
            p.translate(200, 200)
            p.save()
            p.rotate(self._angle)
            circle = QPainterPath()
            circle.addEllipse(QPointF(), 72, 72)
            p.setClipPath(circle)
            pix = self.pixmap() if self._source is not None else placeholder_pixmap(150, 0, self._track_key)
            p.drawPixmap(-72, -72, 144, 144, pix)
            p.restore()
            if self.arm:
                p.setBrush(QColor(t.black))
                p.setPen(QPen(QColor(t.rim), 3))
                p.drawEllipse(QPointF(), 5, 5)
                p.translate(174, -166)
                p.setBrush(gradient(-20, 40, t.rim, t.steel, t.black))
                p.drawEllipse(QPointF(), 21, 21)
                p.setPen(QPen(QColor("#171514"), 1))
                p.setBrush(gradient(-17,34,t.steel,t.black,t.steel))
                p.drawEllipse(QPointF(),17,17)
                p.rotate(self._arm_angle)
                arm = QPainterPath(QPointF())
                arm.cubicTo(-21, 52, 28, 90, 0, 145)
                arm.quadTo(0, 165, -12, 177)
                arm.lineTo(-26, 195)
                for x, w, c in [(4, 19, t.black), (1, 14, "#676565"), (1,10,"#272527"), (-2, 5, "#a4a09c"), (-3,2,t.ivory)]:
                    p.setPen(QPen(QColor(c), w))
                    p.drawPath(arm.translated(x, 0))
                p.setBrush(gradient(-16,32,"#959186","#151416","#444243"))
                p.setPen(QPen(QColor(t.black),2))
                p.drawRoundedRect(QRectF(-12,-15,24,34),4,4)
                bolt(p,0,-4,30)
                p.translate(-26, 195)
                p.rotate(39)
                p.setPen(QPen(QColor(t.rim), 2))
                p.drawRoundedRect(QRectF(-11, -9, 22, 42), 3, 3)
                for y in (-3, 3, 9):
                    p.fillRect(-6, y, 12, 3, QColor(t.black))
                p.fillRect(-7, 17, 14, 4, QColor(t.mint))
                if self._down:
                    lamp(p,0,33,17)
