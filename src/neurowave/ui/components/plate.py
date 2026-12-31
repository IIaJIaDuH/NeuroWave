"""Общие материалы приборов и гравировка."""

from collections.abc import Callable
from functools import lru_cache
from random import Random
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QImage, QRadialGradient, QColor, QPainter, QPen, QLinearGradient, QPixmap, QPixmapCache, QFont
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
    # Полупрозрачная зернистость и направленные риски шлифовки.
    rng = Random(42)
    pixels = bytearray()
    for _ in range(256 * 128):
        value = 255 if rng.random() < 0.35 else 0
        pixels.extend((value, value, value, rng.randrange(1, 10)))
    tile = QPixmap.fromImage(QImage(pixels, 256, 128, QImage.Format.Format_RGBA8888))
    with QPainter(tile) as p:
        for _ in range(520):
            c = 255 if rng.random() < 0.4 else 0
            p.fillRect(
                rng.randrange(-60, 256),
                rng.randrange(128),
                rng.randrange(4, 100),
                1,
                QColor(c, c, c, rng.randrange(1, 6)),
            )
    return tile


def bolt(p: QPainter, x: float, y: float, angle: float) -> None:
    p.save()
    p.translate(x, y)
    p.setPen(QPen(QColor("#675f56"), 0.8))
    p.setBrush(QColor("#050506"))
    p.drawEllipse(QRectF(-6, -5.6, 12, 12))
    spec = QRadialGradient(-1.6, -2.7, 7)
    for stop, color in [(0, "#c9beb0"), (0.36, "#72675d"), (0.65, "#302b28"), (0.87, "#131313"), (1, "#544c43")]:
        spec.setColorAt(stop, QColor(color))
    p.setBrush(spec)
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(QRectF(-5, -5, 10, 10))
    p.rotate(angle)
    for offset, color in [(0.6, "#7c7166"), (0, "#080707")]:
        p.setPen(QPen(QColor(color), 1.65))
        p.drawLine(QPointF(-3, offset), QPointF(3, offset))
        p.drawLine(0, -3, 0, 3)
    p.restore()


def lamp(p: QPainter, x: float, y: float, radius: float = 13) -> None:
    light = QRadialGradient(x, y, radius)
    for at, color in [(0, "#fcffc8"), (0.18, "#c9ff16"), (0.32, "#749fc807"), (1, "#009fc807")]:
        light.setColorAt(at, QColor(color))
    p.fillRect(QRectF(x - radius, y - radius, 2 * radius, 2 * radius), light)


def chassis(p: QPainter, r: QRectF, screws: bool = True) -> None:
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    for inset, radius, colors in [
        (0, 8, ("#030303", "#050505")),
        (1.5, 7, ("#958e81", "#47443f", "#26231f", "#62594e", "#191818")),
        (2.5, 6, ("#383530", "#121212", "#090909")),
        (4, 5, ("#4f4b46", "#212021", "#413d38")),
        (5, 4, ("#242322", "#161617", "#111113")),
    ]:
        box = r.adjusted(inset, inset, -inset, -inset)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(gradient(box.top(), box.height(), *colors))
        p.drawRoundedRect(box, radius, radius)
    light = QLinearGradient(r.topLeft(), r.bottomRight())
    for at, color in [(0, "#26000000"), (0.24, "#08fff6ef"), (0.68, "#17000000"), (1, "#46000000")]:
        light.setColorAt(at, QColor(color))
    p.fillRect(r.adjusted(6, 6, -6, -6), light)
    p.drawTiledPixmap(r.adjusted(2, 2, -2, -2).toRect(), grain())
    if screws:
        for i, x in enumerate((r.left() + 12, r.right() - 12)):
            for j, y in enumerate((r.top() + 12, r.bottom() - 12)):
                bolt(p, x, y, 28 if i == j else -41)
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
