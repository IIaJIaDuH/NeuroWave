"""Двухпозиционный переключатель с нативной семантикой Qt."""

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen

from ..theme import DEEP_SPACE as t


def draw_toggle(p: QPainter, rect: QRectF, on: bool, enabled: bool, focus: bool) -> None:
    """Капсула с круглым движком. Включённый светится."""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.translate(rect.topLeft())
    p.scale(rect.width() / 38, rect.height() / 20)
    lit = on and enabled
    p.setPen(QPen(QColor(t.ivory if focus else "#8bb021" if lit else "#55534c"), 1.4))
    p.setBrush(QColor("#26310a" if lit else "#0a0a0a"))
    p.drawRoundedRect(QRectF(2, 2, 34, 16), 8, 8)
    x = 27.0 if on else 11.0
    p.setPen(Qt.PenStyle.NoPen)
    if lit:
        p.setBrush(QColor(196, 247, 53, 60))
        p.drawEllipse(QPointF(x, 10), 9, 9)
    p.setBrush(QColor("#dcf97d" if lit else "#a7a49c" if enabled else "#5c5b57"))
    p.drawEllipse(QPointF(x, 10), 5.8, 5.8)
    p.restore()
