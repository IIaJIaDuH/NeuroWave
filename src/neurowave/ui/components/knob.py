"""Поворотный регулятор. Вертикальный ход и клавиатура используют одну шкалу."""

from PySide6.QtCore import Qt, QPointF
from PySide6.QtGui import QPainter, QPen, QColor, QConicalGradient
from PySide6.QtWidgets import QSlider
from ..theme import DEEP_SPACE as t
from .plate import gradient


class Knob(QSlider):
    def __init__(self, name: str, side: int = 76, *, reset: int | None = 0, wheel_needs_focus: bool = False):
        super().__init__(Qt.Orientation.Horizontal)
        self.setAccessibleName(name)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setFixedSize(side, side)
        self.setRange(0, 100)
        self.setCursor(Qt.CursorShape.SizeVerCursor)
        hint = "" if reset is None else " · двойной щелчок для сброса"
        self.setToolTip(name + " · колесо или вверх/вниз" + hint)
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
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.scale(self.width() / 100, self.height() / 100)
            p.translate(50, 50)
            fraction = (self.value() - self.minimum()) / max(1, self.maximum() - self.minimum())
            accent = QColor(t.mint if self.isEnabled() else t.disabled)
            p.save()
            p.rotate(-135)
            for i in range(31):
                p.setPen(QPen(accent if i <= fraction * 30 else QColor(t.rim), 2.4 if i % 5 == 0 else 1.3))
                p.drawLine(0, -48, 0, -40 if i % 5 == 0 else -44)
                p.rotate(9)
            p.restore()
            p.setPen(QPen(QColor(t.ivory if self.hasFocus() else t.black), 3))
            p.setBrush(gradient(-38, 76, t.rim, t.steel, t.black, t.black))
            p.drawEllipse(QPointF(), 38, 38)
            p.save()
            for _ in range(48):
                p.setPen(QPen(QColor("#15130f"),1.6))
                p.drawLine(0,-37,0,-33)
                p.rotate(7.5)
            p.restore()
            metal = QConicalGradient(0, 0, 37)
            for i, c in enumerate([t.panel, "#706f69", t.panel, t.black, t.panel, "#585651", t.panel, t.black, t.panel]):
                metal.setColorAt(i / 8, QColor(c))
            p.setBrush(metal)
            p.setPen(QPen(QColor(t.black), 2))
            p.drawEllipse(QPointF(), 31, 31)
            p.rotate(-135 + fraction * 270)
            p.setPen(QPen(accent, 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(0, -31, 0, -9)
