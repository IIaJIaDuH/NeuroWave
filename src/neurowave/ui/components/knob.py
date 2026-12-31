"""Поворотный регулятор. Вертикальный ход и клавиатура используют одну шкалу."""

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import QSlider
from ..theme import DEEP_SPACE as t
from . import skin


class Knob(QSlider):
    def __init__(self, name: str, side: int = 76, *, reset: int | None = 0, wheel_needs_focus: bool = False, arc: bool = False):
        super().__init__(Qt.Orientation.Horizontal)
        self.setAccessibleName(name)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setFixedSize(side, side)
        self.setRange(0, 100)
        self.setCursor(Qt.CursorShape.SizeVerCursor)
        hint = "" if reset is None else " · двойной щелчок для сброса"
        self.setToolTip(name + " · колесо или вверх/вниз" + hint)
        self.arc = arc  # большой регулятор со светящейся дугой вместо шкалы
        self._reset = reset
        self._wheel_needs_focus = wheel_needs_focus
        self._wheel = 0
        self._origin = 0.0
        self._base = 0

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._origin = e.position().y() - e.position().x()
            self._base = self.value()
            self.setSliderDown(True)

    def mouseMoveEvent(self, e):
        if self.isSliderDown():
            delta = self._origin - e.position().y() + e.position().x()
            self.setValue(self._base + round(delta * (self.maximum() - self.minimum()) / 160))

    def mouseReleaseEvent(self, e):
        self.setSliderDown(False)

    def wheelEvent(self, e):
        if self._wheel_needs_focus and not self.hasFocus():
            e.ignore()  # колесо прокручивает страницу, а не меняет значение под курсором
            return
        delta = e.angleDelta().y()
        if delta:
            # Тачпад шлёт мелкие доли: копим до полного щелчка колеса (120).
            if delta * self._wheel < 0:
                self._wheel = 0
            self._wheel += delta
            steps = int(self._wheel / 120)
            self._wheel -= steps * 120
            self.setValue(self.value() + self.singleStep() * steps)
            e.accept()

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.setSliderDown(False)
            if self._reset is not None:
                self.setValue(self._reset)

    def paintEvent(self, e):
        side = min(self.width(), self.height())
        fraction = (self.value() - self.minimum()) / max(1, self.maximum() - self.minimum())
        on = self.isEnabled()
        accent = QColor(t.mint if on else t.disabled)
        with QPainter(self) as p:
            p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
            p.translate(self.width() / 2, self.height() / 2)
            p.scale(side / 100, side / 100)
            if not on:
                p.setOpacity(0.55)
            self._scale(p, fraction, accent)
            shadow = QRadialGradient(0, 5, 46)
            shadow.setColorAt(0.62, QColor(0, 0, 0, 235))
            shadow.setColorAt(1, QColor(0, 0, 0, 0))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(shadow)
            p.drawEllipse(QPointF(0, 5), 46, 46)
            cap = 34.0 if self.arc else 35.0
            skin.put(p, "dial" if self.arc else "knob", QRectF(-cap, -cap, 2 * cap, 2 * cap))
            if self.hasFocus():
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(QPen(QColor(t.ivory), 1.6))
                p.drawEllipse(QPointF(), cap - 1, cap - 1)
            p.rotate(-135 + fraction * 270)
            for width, color in ((6.5, QColor(196, 247, 53, 46 if on else 0)), (3, accent)):
                p.setPen(QPen(color, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
                p.drawLine(QPointF(0, -30.5), QPointF(0, -13))

    def _scale(self, p: QPainter, fraction: float, accent: QColor) -> None:
        if self.arc:
            ring = QRectF(-42.5, -42.5, 85, 85)
            span = round(-270 * 16 * fraction)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor("#272823"), 4.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
            p.drawArc(ring, 225 * 16, -270 * 16)
            if fraction > 0:
                glow = QColor(accent)
                glow.setAlpha(44)
                for color, width in ((glow, 10.0), (accent, 4.6)):
                    p.setPen(QPen(color, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
                    p.drawArc(ring, 225 * 16, span)
        p.save()
        p.rotate(-135)
        steps = 40
        for i in range(steps + 1):
            major = i % 5 == 0
            lit = not self.arc and i <= fraction * steps + 0.01
            p.setPen(QPen(accent if lit else QColor("#8f8c81" if major else "#55534c"), 1.5 if major else 1.0))
            outer = 49.3
            p.drawLine(QPointF(0, -outer), QPointF(0, -outer + (2.2 if self.arc else 5.4 if major else 3)))
            p.rotate(270 / steps)
        p.restore()
