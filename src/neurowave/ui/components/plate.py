"""Общие материалы приборов и гравировка."""

from collections.abc import Callable
from functools import lru_cache
from random import Random
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QLinearGradient, QPixmap, QPixmapCache, QFont
from PySide6.QtWidgets import QWidget, QLabel
from ..theme import DEEP_SPACE as t


def mono(px: int) -> QFont:
    font = QFont(t.mono)
    font.setPixelSize(px)
    font.setBold(True)
    return font


def gradient(y: float, h: float, *colors: str) -> QLinearGradient:
    g = QLinearGradient(0, y, 0, y + h)
    for i, c in enumerate(colors):
        g.setColorAt(i / (len(colors) - 1), QColor(c))
    return g


@lru_cache(maxsize=1)
def grain() -> QPixmap:
    tile = QPixmap(190, 100)
    tile.fill(Qt.GlobalColor.transparent)
    p = QPainter(tile)
    rng = Random(42)
    for _ in range(580):
        c = 255 if rng.random() < 0.5 else 0
        p.fillRect(
            rng.randrange(190), rng.randrange(100), rng.randrange(3, 65), 1, QColor(c, c, c, rng.randrange(1, 6))
        )
    p.end()
    return tile


def chassis(p: QPainter, r: QRectF, screws: bool = True) -> None:
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    box = r.adjusted(1, 1, -1, -1)
    p.setPen(QPen(QColor(t.black), 2))
    p.setBrush(gradient(r.top(), r.height(), t.steel, t.panel, t.black))
    p.drawRoundedRect(box, 7, 7)
    box.adjust(2, 2, -2, -2)
    p.setPen(QPen(QColor(t.steel), 1))
    p.setBrush(gradient(r.top(), r.height(), "#2A2B2E", "#1C1D20", "#161719"))
    p.drawRoundedRect(box, 5, 5)
    p.drawTiledPixmap(box.adjusted(2, 2, -2, -2).toRect(), grain())
    if screws:
        for i, x in enumerate([box.left() + 8, box.right() - 8]):
            for j, y in enumerate([box.top() + 8, box.bottom() - 8]):
                p.save()
                p.translate(x, y)
                p.rotate(28 if i == j else -41)
                p.setBrush(gradient(-4, 8, t.rim, t.steel, t.black))
                p.setPen(QPen(QColor(t.black), 1.4))
                p.drawEllipse(QRectF(-4, -4, 8, 8))
                p.drawLine(-2, 0, 2, 0)
                p.drawLine(0, -2, 0, 2)
                p.restore()
    p.restore()


def cached(widget: QWidget, name: str, draw: Callable[[QPainter], None]) -> QPixmap:
    """Неподвижный слой виджета. Рисуется один раз на размер, хранится в общем кеше Qt с потолком.

    Плашка лежит под анимацией, и без кеша перерисовывалась бы на каждый кадр.
    """
    dpr = widget.devicePixelRatioF()
    size = widget.size() * dpr
    key = f"nw:{name}:{size.width()}x{size.height()}@{dpr}"
    pix = QPixmap()
    if not QPixmapCache.find(key, pix):
        pix = QPixmap(size)
        pix.setDevicePixelRatio(dpr)
        pix.fill(Qt.GlobalColor.transparent)
        with QPainter(pix) as p:
            draw(p)
        QPixmapCache.insert(key, pix)
    return pix


class Plate(QWidget):
    def paintEvent(self, event):
        with QPainter(self) as p:
            p.drawPixmap(0, 0, cached(self, "plate", lambda layer: chassis(layer, QRectF(self.rect()))))


def counter(text: str = "") -> QLabel:
    label = QLabel(text)
    label.setObjectName("Counter")
    label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    return label
