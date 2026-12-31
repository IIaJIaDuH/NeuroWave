"""Стрелочный индикатор нормированного значения. Инерция без таймера простоя."""

from PySide6.QtCore import QAbstractAnimation, QRectF, Qt, QPointF, QVariantAnimation, QEasingCurve
from PySide6.QtGui import QPainter, QColor, QPen
from PySide6.QtWidgets import QWidget
from ..theme import DEEP_SPACE as t
from .plate import cached, gradient, mono


class Meter(QWidget):
    def __init__(self, caption: str, *, decibels: bool = False):
        super().__init__()
        self.decibels = decibels
        self.has_signal = not decibels
        self.setAccessibleName(caption)
        self.setFixedSize(188, 90)
        self.value = 0.0
        self._target = 0.0
        self._sweep = QVariantAnimation(self)
        self._sweep.setDuration(145)
        self._sweep.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._sweep.valueChanged.connect(self._render)

    def _render(self, value: float) -> None:
        self.value = value
        self.update()

    def set_level(self, value: float, reduced: bool = False) -> None:
        value = round(max(0.0, min(1.0, value)), 2)
        if value == self._target and not (reduced and self._sweep.state() == QAbstractAnimation.State.Running):
            return
        self._target = value
        self._sweep.stop()
        self.setAccessibleDescription(f"{value:.0%}")
        if not self.isVisible() or reduced:
            self._render(value)
            return
        self._sweep.setStartValue(self.value)
        self._sweep.setEndValue(value)
        self._sweep.start()

    def set_rms(self, level: float | None, reduced: bool) -> None:
        """Диапазон −60…0 dBFS. При потере потока стрелка исчезает."""
        if self.has_signal != (level is not None):
            self.has_signal = level is not None
            self.update()
        if level is None:
            self._sweep.stop()
            self.value = self._target = 0.0
            self.setAccessibleDescription("Нет сигнала")
            return
        self.set_level((level + 60) / 60, reduced)
        self.setAccessibleDescription(f"{level:.1f} dBFS")

    def _face(self, p: QPainter) -> None:
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.scale(self.width() / 200, self.height() / 96)
        p.setPen(QPen(QColor(t.black), 5))
        p.setBrush(gradient(0, 94, "#786140", t.lamp, "#F5E4BB", "#B18E56"))
        p.drawRoundedRect(QRectF(3, 3, 194, 90), 8, 8)
        p.setClipRect(6, 6, 188, 84)
        p.translate(100, 94)
        p.setFont(mono(10))
        p.save()
        p.rotate(-58)
        for i in range(41):
            p.setPen(QPen(QColor("#A12A17" if i >= (36 if self.decibels else 34) else t.panel), 2 if i % 5 == 0 else 1))
            p.drawLine(0, -70, 0, -58 if i % 5 == 0 else -65)
            if i % 10 == 0:
                p.drawText(
                    QRectF(-12, -84, 24, 13),
                    Qt.AlignmentFlag.AlignCenter,
                    str(-60 + i * 3 // 2 if self.decibels else i * 5 // 2),
                )
            p.rotate(2.9)
        p.restore()
        p.setPen(QColor(t.panel))
        p.drawText(QRectF(-90, -43, 180, 16), Qt.AlignmentFlag.AlignCenter, self.accessibleName())

    def paintEvent(self, e):
        with QPainter(self) as p:
            p.drawPixmap(0, 0, cached(self, f"meter:{self.accessibleName()}", self._face))
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.scale(self.width() / 200, self.height() / 96)
            p.setClipRect(6, 6, 188, 84)
            p.translate(100, 94)
            if not self.has_signal:
                return
            p.rotate(-58 + 116 * self.value)
            p.setPen(QPen(QColor(t.black), 2))
            p.drawLine(0, 0, 0, -72)
            p.setBrush(QColor(t.steel))
            p.drawEllipse(QPointF(), 10, 10)
