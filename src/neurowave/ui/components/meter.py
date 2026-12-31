"""Стрелочный индикатор нормированного значения. Инерция без таймера простоя."""

from PySide6.QtCore import QAbstractAnimation, QEasingCurve, QPointF, QRectF, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from ..theme import DEEP_SPACE as t
from . import skin
from .plate import cached, gradient, lamp

INK = "#1b1814"
RED = "#a5261a"


class Meter(QWidget):
    """Прибор в раме макета. ``wide``: широкая рама с дугообразным окном."""

    def __init__(self, caption: str, *, decibels: bool = False, wide: bool = False):
        super().__init__()
        self.decibels = decibels
        self.wide = wide
        self.has_signal = not decibels
        self.setAccessibleName(caption)
        self.setFixedSize(278 if wide else 188, 107 if wide else 134)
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

    # --- геометрия: ось стрелки, радиус дуги, половина угла -----------------
    def _dial(self) -> tuple[QPointF, float, float]:
        if self.wide:
            k = self.width() / 278
            return QPointF(139 * k, 97 * k), 78 * k, 62.0
        w, h = self.width(), self.height()
        return QPointF(w / 2, h - 30), min((w - 40) * 0.44, h - 64), 54.0

    def _glass(self) -> QRectF:
        if self.wide:
            k = self.width() / 278
            return QRectF(12 * k, 10 * k, 254 * k, 92 * k)
        return QRectF(14, 13, self.width() - 28, self.height() - 39)

    def _face(self, p: QPainter) -> None:
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        glass = self._glass()
        axis, radius, half = self._dial()
        skin.put(p, "paper", glass)
        shade = QLinearGradient(glass.topLeft(), glass.bottomLeft())
        for at, alpha in ((0, 190), (0.13, 60), (0.28, 0), (0.86, 0), (1, 90)):
            shade.setColorAt(at, QColor(20, 14, 4, alpha))
        p.fillRect(glass, shade)
        k = radius / 78
        p.save()
        p.translate(axis)
        p.setPen(QPen(QColor(INK), 1.5 * k))
        arc = QRectF(-radius, -radius, 2 * radius, 2 * radius)
        p.drawArc(arc, round((90 - half) * 16), round(2 * half * 16))
        p.setPen(QPen(QColor(RED), 5 * k, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
        p.drawArc(arc, round((90 - half) * 16), round(0.18 * 2 * half * 16))
        p.setFont(skin.face(max(10, 13 * k), bold=False))
        p.rotate(-half)
        for i in range(41):
            hot = i >= 33
            p.setPen(QPen(QColor(RED if hot else INK), (2 if i % 10 == 0 else 1.2) * k))
            p.drawLine(QPointF(0, -radius - (8 if i % 5 == 0 else 4) * k), QPointF(0, -radius))
            if i % 10 == 0:
                text = str(-60 + i * 3 // 2 if self.decibels else i * 5 // 2).replace("-", "−")
                p.drawText(QRectF(-20, -radius - 23 * k, 40, 14 * k), Qt.AlignmentFlag.AlignCenter, text)
            p.rotate(half / 20)
        p.restore()
        p.setPen(QColor(INK))
        p.setFont(skin.face(max(10, (13 if self.wide else 14) * k)))
        if self.wide:
            p.drawText(glass.adjusted(12 * k, 0, 0, -9 * k), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom, self.accessibleName())
            return
        p.drawText(QRectF(glass.left(), axis.y() - radius * 0.72, glass.width(), 18), Qt.AlignmentFlag.AlignCenter, self.accessibleName())

    def _case(self, p: QPainter) -> None:
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        if self.wide:
            skin.put(p, "gauge", QRectF(self.rect()))
        else:
            skin.nine(p, "frame", QRectF(self.rect()))
            lamp(p, self.width() / 2, self.height() - 12, 9)

    def _needle(self, p: QPainter) -> None:
        axis, radius, half = self._dial()
        k = radius / 78
        p.save()
        p.setClipRect(self._glass())
        p.translate(axis)
        if self.has_signal:
            p.save()
            p.rotate(-half + 2 * half * self.value)
            p.setPen(QPen(QColor(40, 28, 8, 70), 3 * k))
            p.drawLine(QPointF(3 * k, 0), QPointF(3 * k, -radius + 2))
            shaft = QPainterPath(QPointF(-3.2 * k, 0))
            shaft.lineTo(-0.7 * k, -radius - 2 * k)
            shaft.lineTo(0.7 * k, -radius - 2 * k)
            shaft.lineTo(3.2 * k, 0)
            shaft.closeSubpath()
            p.fillPath(shaft, QColor("#14110e"))
            if self.wide:
                lamp(p, 0, -radius, 11 * k)
            p.restore()
        p.setPen(QPen(QColor("#6d6558"), 1.4))
        p.setBrush(gradient(-22 * k, 34 * k, "#3a3630", "#1a1816", "#0b0a09"))
        p.drawEllipse(QPointF(), 20 * k, 20 * k)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(gradient(-5 * k, 10 * k, "#8b7a6a", "#40352c"))
        p.drawEllipse(QPointF(), 4.5 * k, 4.5 * k)
        p.restore()

    def paintEvent(self, e):
        with QPainter(self) as p:
            kind = f"{self.accessibleName()}:{self.decibels}:{self.wide}"
            p.drawPixmap(0, 0, cached(self, f"meter:{kind}", self._face))
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            self._needle(p)
            p.drawPixmap(0, 0, cached(self, f"case:{self.wide}", self._case))


class DarkMeter(QWidget):
    """Тёмный дисплей: две светящиеся стрелки, L и R, RMS в dBFS."""

    def __init__(self) -> None:
        super().__init__()
        self.setAccessibleName("Уровень сигнала, dBFS")
        self.setMinimumSize(200, 118)
        self.levels: tuple[float, float] | None = None
        self.hint = "АНАЛИЗ ВЫКЛЮЧЕН"

    def show_levels(self, levels: tuple[float, float] | None, hint: str = "") -> None:
        if levels is not None:
            levels = (round(max(-60.0, min(0.0, levels[0])), 1), round(max(-60.0, min(0.0, levels[1])), 1))
        if (levels, hint) != (self.levels, self.hint):
            self.levels, self.hint = levels, hint
            self.update()

    def _dial(self) -> tuple[QPointF, float, float]:
        w, h = self.width(), self.height()
        radius = max(h * 1.05, w * 0.62)
        return QPointF(w / 2, 40 + radius), radius, 24.0

    def _back(self, p: QPainter) -> None:
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        p.fillRect(QRectF(12, 11, w - 24, h - 37), QColor("#070807"))
        glow = QLinearGradient(0, 0, w, 0)
        for at, color in ((0, "#26c4f735"), (0.5, "#0a57deef"), (1, "#22a26aff")):
            glow.setColorAt(at, QColor(color))
        p.fillRect(QRectF(12, 11, w - 24, h - 37), glow)
        axis, radius, half = self._dial()
        p.save()
        p.translate(axis)
        p.setFont(skin.face(12))
        p.rotate(-half)
        for i in range(31):
            hot = i >= 26
            ink = QColor("#e0402c" if hot else "#c8d8a0")
            p.setPen(QPen(ink, 2 if i % 5 == 0 else 1.2))
            p.drawLine(QPointF(0, -radius), QPointF(0, -radius + (9 if i % 5 == 0 else 5)))
            if i % 5 == 0:
                p.drawText(QRectF(-20, -radius - 17, 40, 15), Qt.AlignmentFlag.AlignCenter, str(-60 + 2 * i).replace("-", "−"))
            p.rotate(half / 15)
        p.restore()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.drawPixmap(0, 0, cached(self, "dark-meter", self._back))
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            w, h = self.width(), self.height()
            axis, radius, half = self._dial()
            p.save()
            p.setClipRect(QRectF(12, 11, w - 24, h - 39))
            if self.levels is not None:
                for level, tint in zip(self.levels, (t.cyan, t.mint), strict=True):
                    p.save()
                    p.translate(axis)
                    p.rotate(-half + 2 * half * (level + 60) / 60)
                    glow = QColor(tint)
                    glow.setAlpha(50)
                    for shade, width in ((glow, 6), (QColor(tint), 1.8)):
                        p.setPen(QPen(shade, width))
                        p.drawLine(QPointF(0, -radius + 2), QPointF(0, -radius + h - 62))
                    p.restore()
            p.restore()
            p.setFont(skin.face(12, spacing=1))
            p.setPen(QColor(t.muted))
            p.drawText(QRectF(14, h - 47, w - 28, 16), Qt.AlignmentFlag.AlignCenter, self.hint or "L  •  R   RMS, dBFS")
            p.drawPixmap(0, 0, cached(self, "dark-case", lambda layer: skin.nine(layer, "frame", QRectF(self.rect()))))
            tube = QLinearGradient(24, 0, w - 24, 0)
            for at, color in ((0, t.mint), (0.55, "#eef0ff"), (1, t.violet)):
                tube.setColorAt(at, QColor(color))
            p.setOpacity(1.0 if self.levels is not None else 0.45)
            for width, alpha in ((7, 0.2), (2.4, 1.0)):
                p.setOpacity(alpha * (1.0 if self.levels is not None else 0.45))
                p.setPen(QPen(tube, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                p.drawLine(QPointF(28, h - 13), QPointF(w - 28, h - 13))
