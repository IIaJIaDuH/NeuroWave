"""Детали интерфейса из макетов владельца: спрайты, рамы из девяти частей, шрифты.

Картинки лежат в ``ui/skin`` с двойной плотностью, собирает их ``tools/build_skin.py``.
"""

from __future__ import annotations

import logging
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QFontMetricsF, QImage, QPainter, QPainterPath, QPixmap

ROOT = Path(__file__).resolve().parents[1]
DENSITY = 2
#: Ширина угла рамы в логических пикселях.
CORNERS = {"plate": 32, "tag": 13, "frame": 28, "bezel": 66}
TEXT = "Sofia Sans Semi Condensed"
DISPLAY = "Sofia Sans Extra Condensed"
log = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def install_fonts() -> bool:
    """Подключить шрифты из пакета. Без них Qt возьмёт системный."""
    loaded = [QFontDatabase.addApplicationFont(str(path)) for path in sorted((ROOT / "fonts").glob("*.ttf"))]
    if not loaded or -1 in loaded:
        log.warning("шрифты интерфейса не загрузились, окно возьмёт системный")
        return False
    return True


def face(px: float, *, bold: bool = False, spacing: float = 0.0, display: bool = False) -> QFont:
    font = QFont([DISPLAY if display else TEXT, "DejaVu Sans"])
    font.setPixelSize(max(1, round(px)))
    font.setWeight(QFont.Weight.Black if display else QFont.Weight.Bold if bold else QFont.Weight.Normal)
    if spacing:
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, spacing)
    return font


def scene(name: str) -> QPixmap:
    """Большой фон: рисуется один раз в готовый слой, поэтому в памяти не держится."""
    return sprite.__wrapped__(name)


@lru_cache(maxsize=48)
def sprite(name: str) -> QPixmap:
    pix = QPixmap(str(ROOT / "skin" / f"{name}.webp"))
    if pix.isNull():
        log.warning("нет детали интерфейса: %s", name)
    pix.setDevicePixelRatio(DENSITY)
    return pix


def put(p: QPainter, name: str, target: QRectF) -> None:
    pix = sprite(name)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    p.drawPixmap(target, pix, QRectF(pix.rect()))


def nine(p: QPainter, name: str, r: QRectF, scale: float = 1.0) -> None:
    """Рама: углы без искажений, стороны повторяются."""
    pix = sprite(name)
    if pix.isNull():
        return
    p.save()
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    c = CORNERS[name]
    k = scale * min(1.0, r.width() / (2 * c * scale), r.height() / (2 * c * scale))
    p.translate(r.topLeft())
    p.scale(k, k)
    w, h = r.width() / k, r.height() / k
    W, H, C = pix.width(), pix.height(), c * DENSITY
    for right in (False, True):
        for bottom in (False, True):
            p.drawPixmap(
                QRectF(w - c if right else 0, h - c if bottom else 0, c, c),
                pix,
                QRectF(W - C if right else 0, H - C if bottom else 0, C, C),
            )
    run, rise = (W - 2 * C) / DENSITY, (H - 2 * C) / DENSITY
    x = float(c)
    while x < w - c - 0.01:
        part = min(run, w - c - x)
        for y, sy in ((0.0, 0), (h - c, H - C)):
            p.drawPixmap(QRectF(x, y, part, c), pix, QRectF(C, sy, part * DENSITY, C))
        x += part
    y = float(c)
    while y < h - c - 0.01:
        part = min(rise, h - c - y)
        for x, sx in ((0.0, 0), (w - c, W - C)):
            p.drawPixmap(QRectF(x, y, c, part), pix, QRectF(sx, C, C, part * DENSITY))
        y += part
    p.restore()


def metal(p: QPainter, r: QRectF) -> None:
    """Шлифованный металл. Плитка в плотности спрайта, без растяжения."""
    p.drawTiledPixmap(r, sprite("metal"))


def worn_text(p: QPainter, x: float, baseline: float, text: str, font: QFont, colors: list[tuple[str, str]]) -> float:
    """Трафаретная надпись с потёртостями. ``colors``: пары (часть текста, цвет). Возвращает ширину."""
    dpr = DENSITY
    path = QPainterPath()
    path.addText(0, 0, font, text)
    box = path.boundingRect().adjusted(-2, -2, 2, 2)
    layer = QImage((box.size() * dpr).toSize(), QImage.Format.Format_ARGB32_Premultiplied)
    layer.setDevicePixelRatio(dpr)
    layer.fill(Qt.GlobalColor.transparent)
    with QPainter(layer) as q:
        q.setRenderHint(QPainter.RenderHint.Antialiasing)
        q.translate(-box.topLeft())
        offset = 0.0
        for part, color in colors:
            piece = QPainterPath()
            piece.addText(offset, 0, font, part)
            q.fillPath(piece, QColor(color))
            offset += QFontMetricsF(font).horizontalAdvance(part)
        q.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationOut)
        q.drawTiledPixmap(box, sprite("wear"))
    p.drawImage(QRectF(x + box.left(), baseline + box.top(), box.width(), box.height()), layer)
    return offset
