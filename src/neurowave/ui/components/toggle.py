"""Двухпозиционный переключатель с нативной семантикой Qt."""

from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QPen, QPainter
from ..theme import DEEP_SPACE as t
from .plate import gradient


def draw_toggle(p: QPainter, rect: QRectF, on: bool, enabled: bool, focus: bool) -> None:
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.translate(rect.topLeft())
    p.scale(rect.width() / 38, rect.height() / 20)
    p.setPen(QPen(QColor(t.mint if focus else t.rim if enabled else t.steel), 1))
    p.setBrush(QColor(t.black))
    p.drawRoundedRect(QRectF(1, 1, 36, 18), 4, 4)
    p.setBrush(QColor(t.mint if on and enabled else t.steel))
    if on and enabled and rect.height() >= 30:
        p.drawRoundedRect(QRectF(4, 3, 9, 14), 2, 2)
    else:
        p.drawRoundedRect(QRectF(5 if on else 26, 6, 7, 8), 1, 1)
    p.setBrush(gradient(2, 16, t.rim, t.steel, t.panel, t.steel))
    p.setPen(QPen(QColor(t.black), 1))
    x = 16 if on else 3
    p.drawRoundedRect(QRectF(x, 2, 19, 16), 3, 3)
    for i in (6, 9, 12):
        p.drawLine(x + i, 6, x + i, 14)
    p.restore()
