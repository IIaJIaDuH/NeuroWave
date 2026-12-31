"""Клавиши пульта с нативными сигналами, клавиатурой и фокусом Qt."""

from PySide6.QtCore import QRectF, Qt, QSize
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QPushButton, QSizePolicy

from ..theme import DEEP_SPACE as t
from .plate import cached, chassis, gradient


class Lever(QPushButton):
    """Моментная клавиша. Ход рычага заканчивается при отпускании кнопки."""

    def __init__(self, title: str):
        super().__init__(title)
        self.setAccessibleName(title)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(40)

    def sizeHint(self):
        return QSize(self.fontMetrics().horizontalAdvance(self.text()) + 72, 42)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            w, h = self.width(), self.height()
            on = self.isEnabled()
            body = QRectF(1, 1, w - 2, h - 2)
            p.setPen(QPen(QColor(t.ivory if self.hasFocus() else t.steel), 2))
            p.setBrush(QColor(t.black))
            p.drawRoundedRect(body, 5, 5)
            ink = QColor(t.midnight if on else t.muted)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(
                gradient(4, h - 8, "#ecffae" if self.underMouse() else "#deff67", t.mint, "#92b918")
                if on
                else QColor(t.hover)
            )
            p.drawRoundedRect(body.adjusted(12, 4, -4, -4), 3, 3)
            p.setPen(ink)
            p.drawText(QRectF(43, 1, w - 50, h - 2), Qt.AlignmentFlag.AlignCenter, self.text())
            p.setPen(QPen(QColor(t.black), 2))
            p.setBrush(gradient(6, h - 12, t.steel, t.black))
            p.drawRoundedRect(QRectF(5, 6, 29, h - 12), 3, 3)
            p.translate(10 if self.isDown() else 0, 0)
            p.setBrush(gradient(h / 2 - 10, 20, t.steel, t.ivory, t.rim, t.panel, t.steel))
            p.drawRoundedRect(QRectF(8, h / 2 - 10, 29, 20), 3, 3)
            p.setPen(QPen(QColor(t.panel), 1))
            for x in (14, 17, 20):
                p.drawLine(x, h // 2 - 5, x, h // 2 + 5)


class InstrumentKey(QPushButton):
    """Быстрый переход. Миниатюра обозначает раздел и не имитирует показания."""

    def __init__(self, title: str, section: str):
        super().__init__(title)
        self.section = section
        self.setMinimumSize(115, 86)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(title)

    def sizeHint(self):
        return QSize(154, 92)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.drawPixmap(0, 0, cached(self, "plate", lambda layer: chassis(layer, QRectF(self.rect()))))
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            lit = self.underMouse() or self.hasFocus()
            if lit:
                p.setPen(QPen(QColor(t.mint), 1.6))
                p.drawRoundedRect(QRectF(3, 3, self.width() - 6, self.height() - 6), 6, 6)
            w, h = self.width(), self.height()
            index = ("wave", "soundlab", "franky").index(self.section)
            accent = (t.mint, t.cyan, t.violet)[index]
            p.translate(w / 2, 2 if self.isDown() else 0)
            p.setPen(QColor(t.mint if lit else t.ivory))
            p.drawText(QRectF(-54, 10, 108, 20), Qt.AlignmentFlag.AlignCenter, self.text())
            # Миниатюра шкалы без показаний. Стрелка реагирует на наведение.
            p.translate(0, h - 14)
            radius = min(124.0, h - 48.0, w * 0.38)
            p.scale(radius / 60, radius / 60)
            p.setPen(QPen(QColor("#58534b"), 2))
            p.setBrush(gradient(-61, 65, "#060606", "#111312", "#050506"))
            p.drawChord(QRectF(-63, -63, 126, 126), 0, 180 * 16)
            p.setBrush(Qt.BrushStyle.NoBrush)
            for width, alpha in [(10, 0.08), (5, 0.17), (2, 0.88)]:
                p.setOpacity(alpha)
                p.setPen(QPen(QColor(accent), width))
                p.drawArc(QRectF(-53, -53, 106, 106), 8 * 16, 164 * 16)
            p.setOpacity(1)
            p.save()
            p.rotate(-81)
            for i in range(31):
                p.setPen(QPen(QColor(t.ivory if i % 5 == 0 else t.rim), 1.3))
                p.drawLine(0, -52, 0, -43 if i % 5 == 0 else -48)
                p.rotate(5.4)
            p.restore()
            p.save()
            p.rotate(44 if lit else (25, -14, 6)[index])
            p.setPen(QPen(QColor(accent), 2))
            p.drawLine(0, 0, 0, -48)
            p.restore()
            p.setBrush(gradient(-9, 15, t.rim, t.steel, t.black))
            p.setPen(QPen(QColor(t.black), 2))
            p.drawEllipse(QRectF(-8, -9, 16, 16))
