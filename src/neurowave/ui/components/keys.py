"""Клавиши пульта с нативными сигналами, клавиатурой и фокусом Qt."""

from math import pi, sin
from PySide6.QtCore import QRectF, Qt, QSize
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QLinearGradient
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
            p.translate(self.width() / 2, self.height() / 2 + (2 if self.isDown() else 0))
            p.setPen(QColor(t.mint if lit else t.ivory))
            p.drawText(QRectF(-52, 9, 104, 22), Qt.AlignmentFlag.AlignCenter, self.text())
            p.translate(0, -12)
            p.setBrush(QColor(t.black))
            p.setPen(QPen(QColor(t.steel), 1))
            p.drawRoundedRect(QRectF(-46, -18, 92, 36), 4, 4)
            if self.section == "wave":
                g = QLinearGradient(-40, 0, 40, 0)
                for x, c in [(0, t.violet), (0.45, t.cyan), (1, t.mint)]:
                    g.setColorAt(x, QColor(c))
                for phase in (0, 0.7, 1.4):
                    path = QPainterPath()
                    path.moveTo(-40, 0)
                    for i in range(81):
                        path.lineTo(i - 40, 13 * sin(i * pi / 80) ** 2 * sin(i * pi / 12 + phase))
                    p.setPen(QPen(g, 1.6 if not phase else 0.7))
                    p.drawPath(path)
            elif self.section == "soundlab":
                for x, y in zip(range(-30, 31, 15), (6, 0, -6, 3, -3), strict=True):
                    p.fillRect(x - 1, -12, 3, 24, QColor(t.steel))
                    p.fillRect(x - 5, y - 4, 11, 9, gradient(y - 4, 9, t.rim, t.steel, t.black))
                    p.fillRect(x - 5, y, 11, 2, QColor(t.mint))
            else:
                from .badge import face_icon

                p.drawPixmap(-15, -15, 30, 30, face_icon().pixmap(32))
                for side in (-1, 1):
                    for i, h in enumerate((6, 11, 4, 8)):
                        p.fillRect(side * (23 + 5 * i) - 1, -h, 2, h * 2, QColor(t.violet if i % 2 else t.cyan))
