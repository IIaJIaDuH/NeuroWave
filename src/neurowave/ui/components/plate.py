"""Общие материалы приборов и гравировка."""

from collections.abc import Callable
from functools import lru_cache
from random import Random
from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QPixmapCache, QRadialGradient
from PySide6.QtWidgets import QWidget, QLabel
from ..theme import DEEP_SPACE as t
from . import skin


def mono(px: int) -> QFont:
    """Гравировка приборов."""
    return skin.face(px, bold=True, spacing=0.4)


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
    """Корпус прибора: шлифованный металл, потёртая кромка, винты по углам."""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    small = min(r.width(), r.height()) < 70 or not screws
    body = QPainterPath()
    if small:
        body.addRoundedRect(r.adjusted(1, 1, -1, -1), 4, 4)
    else:
        # Срезанные углы, как у рамы.
        w, h, cut = r.right() - 1.5, r.bottom() - 1.5, 8.0
        x, y = r.left() + 1.5, r.top() + 1.5
        body.moveTo(x + cut, y)
        for px, py in ((w - cut, y), (w, y + cut), (w, h - cut), (w - cut, h), (x + cut, h), (x, h - cut), (x, y + cut)):
            body.lineTo(px, py)
        body.closeSubpath()
    p.setClipPath(body, Qt.ClipOperation.IntersectClip)
    skin.metal(p, r)
    light = QLinearGradient(r.topLeft(), r.bottomLeft())
    for at, color in [(0, "#0cfff6e6"), (0.10, "#04ffffff"), (0.55, "#0c000000"), (1, "#4c000000")]:
        light.setColorAt(at, QColor(color))
    p.fillRect(r, light)
    p.restore()
    skin.nine(p, "tag" if small else "plate", r)


def screen(p: QPainter, r: QRectF, radius: float = 5, color: str = "#050605") -> None:
    """Утопленное тёмное окно: дисплей, шкала, поле ввода."""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QPen(QColor("#4b473f"), 1))
    p.setBrush(QColor(color))
    p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)
    p.setPen(Qt.PenStyle.NoPen)
    shade = QLinearGradient(r.topLeft(), r.topLeft() + QPointF(0, min(14.0, r.height() / 2)))
    shade.setColorAt(0, QColor(0, 0, 0, 210))
    shade.setColorAt(1, QColor(0, 0, 0, 0))
    p.setBrush(shade)
    p.drawRoundedRect(r.adjusted(1.5, 1.5, -1.5, -1.5), radius, radius)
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


class Tag(QLabel):
    """Маленькая табличка на винтах с одной или двумя строками."""

    def __init__(self, text: str = "", note: str = "", *, width: int = 0) -> None:
        super().__init__(text)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.note = note
        self.setObjectName("Nameplate")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setFont(skin.face(13, spacing=0.8))
        self.setFixedHeight(42 if note else 28)
        if width:
            self.setMinimumWidth(width)

    def set_note(self, note: str) -> None:
        if note != self.note:
            self.note = note
            self.updateGeometry()
            self.update()

    def sizeHint(self) -> QSize:
        wide = max(
            QFontMetrics(skin.face(13, spacing=0.8)).horizontalAdvance(self.text()),
            QFontMetrics(skin.face(12, spacing=0.8)).horizontalAdvance(self.note),
        )
        return QSize(max(self.minimumWidth(), wide + 36), self.height())

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.drawPixmap(0, 0, cached(self, "tag", lambda layer: chassis(layer, QRectF(self.rect()), False)))
            box = QRectF(self.rect()).adjusted(12, 0, -12, 0)
            p.setFont(skin.face(13, spacing=0.8))
            p.setPen(QColor(t.ivory))
            flags = Qt.AlignmentFlag.AlignCenter
            if not self.note:
                p.drawText(box, flags, p.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, int(box.width())))
                return
            p.drawText(box.adjusted(0, 5, 0, -self.height() / 2 + 2), flags, self.text())
            p.setFont(skin.face(12, spacing=0.8))
            p.setPen(QColor(t.mint))
            p.drawText(box.adjusted(0, self.height() / 2 - 2, 0, -5), flags, p.fontMetrics().elidedText(self.note, Qt.TextElideMode.ElideRight, int(box.width())))


def counter(text: str = "") -> QLabel:
    label = QLabel(text)
    label.setObjectName("Counter")
    label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    return label
