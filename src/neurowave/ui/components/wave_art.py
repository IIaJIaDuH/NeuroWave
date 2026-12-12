"""The Wave poster shares one composition on Home and My Wave."""

from __future__ import annotations

from functools import lru_cache
from math import ceil, pi, sin, tau
from pathlib import Path
from random import Random

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import (
    QColor,
    QIcon,
    QImage,
    QLinearGradient,
    QPaintEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
    QResizeEvent,
)
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QSizePolicy, QSpacerItem, QVBoxLayout, QWidget

PORTRAIT = Path(__file__).resolve().parents[2] / "franky" / "art" / "Franky_v2.png"


@lru_cache(maxsize=1)
def _portrait() -> QImage:
    return QImage(str(PORTRAIT))


def _icon(play: bool) -> QPixmap:
    pixmap = QPixmap(40, 40)
    pixmap.setDevicePixelRatio(2)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    if play:
        painter.setBrush(QColor("#161b0f"))
        path = QPainterPath(QPointF(5.5, 3.8))
        path.lineTo(16, 10)
        path.lineTo(5.5, 16.2)
        path.closeSubpath()
        painter.drawPath(path)
    else:
        painter.setBrush(QColor("#c1ff52"))
        for x, height in [(1, 7), (4.7, 12), (8.4, 17), (12.1, 12), (15.8, 7)]:
            painter.drawRoundedRect(QRectF(x, 10 - height / 2, 2.1, height), 1, 1)
    painter.end()
    return pixmap


def _glow(painter: QPainter, center: QPointF, radius: float, color: str, alpha: int, rect: QRectF) -> None:
    gradient = QRadialGradient(center, radius)
    light = QColor(color)
    light.setAlpha(alpha)
    gradient.setColorAt(0, light)
    light.setAlpha(0)
    gradient.setColorAt(1, light)
    painter.fillRect(rect, gradient)


def _gradient(start: float, end: float, stops: list[tuple[float, str]]) -> QLinearGradient:
    gradient = QLinearGradient(start, 0, end, 0)
    for position, color in stops:
        gradient.setColorAt(position, QColor(color))
    return gradient


def _wave_lines(painter: QPainter, left: float, headphone: QPointF, height: int) -> None:
    """Phase-shifted paths meet at the rim of the left headphone."""
    painter.setBrush(Qt.BrushStyle.NoBrush)
    span = headphone.x() - left
    palette = ("#9870ff", "#ce7cff", "#78b6ff", "#58e4fd", "#599fff", "#e279ff", "#ff82c7")
    for lane in range(17):
        path = QPainterPath()
        for sample in range(101):
            t = sample / 100
            envelope = sin(t * pi) ** 1.1
            center = headphone.y() + height * (0.28 * (1 - t) + 0.095 * sin(t * tau * 0.8) * envelope)
            spread = envelope * height * (0.16 * sin(t * tau * 1.37 + lane * 0.43) + (lane - 8) * 0.012)
            x = left + t * span
            y = center + spread
            if sample == 0:
                path.moveTo(x, y)
            else:
                path.lineTo(x, y)
        for stroke, opacity in [(7, 18), (3.2, 39), (0.9, 170)]:
            color = QColor(palette[lane % len(palette)])
            color.setAlpha(opacity)
            ink = QLinearGradient(left, 0, headphone.x(), 0)
            ink.setColorAt(0, Qt.GlobalColor.transparent)
            ink.setColorAt(0.35, color)
            ink.setColorAt(0.91, color)
            ink.setColorAt(1, Qt.GlobalColor.transparent)
            pen = QPen()
            pen.setBrush(ink)
            pen.setWidthF(stroke)
            painter.setPen(pen)
            painter.drawPath(path)

    painter.setPen(Qt.PenStyle.NoPen)
    stars = Random(904)
    for _ in range(180):
        progress = stars.uniform(0.04, 1.13)
        x = left + span * progress
        y = height * (0.17 + 0.77 * stars.random())
        radius = stars.uniform(0.35, 1.45)
        color = QColor(stars.choice(palette))
        color.setAlpha(stars.randrange(23, 154))
        painter.setBrush(color)
        painter.drawEllipse(QPointF(x, y), radius, radius)


def _draw_portrait(painter: QPainter, origin: QPointF, side: float, scale: float) -> None:
    portrait = _portrait()
    if portrait.isNull():
        return
    square = QRectF(0, 0, side, side)
    pixel_side = ceil(side * scale)
    bust = QImage(pixel_side, pixel_side, QImage.Format.Format_ARGB32_Premultiplied)
    bust.setDevicePixelRatio(scale)
    bust.fill(Qt.GlobalColor.transparent)
    blend = QPainter(bust)
    blend.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    blend.drawImage(square, portrait)
    blend.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
    mask = _gradient(0, side, [(0.0, "#00000000"), (0.10, "#06000000"), (0.28, "#c2000000"), (0.43, "#ff000000")])
    blend.fillRect(square, mask)
    blend.end()
    painter.drawImage(origin, bust)


def _poster(width: int, height: int, scale: float) -> QImage:
    rect = QRectF(0, 0, width, height)
    poster = QImage(ceil(width * scale), ceil(height * scale), QImage.Format.Format_ARGB32_Premultiplied)
    poster.setDevicePixelRatio(scale)
    poster.fill(Qt.GlobalColor.transparent)
    painter = QPainter(poster)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    mask = QPainterPath()
    mask.addRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), 22, 22)
    painter.setClipPath(mask)
    painter.fillRect(rect, _gradient(0, width, [(0, "#12131b"), (0.48, "#161422"), (1, "#210d2c")]))
    _glow(painter, QPointF(width * 0.57, height * 0.61), width * 0.30, "#6829c4", 151, rect)
    _glow(painter, QPointF(width * 0.67, height * 0.93), height * 0.76, "#135a9c", 126, rect)
    _glow(painter, QPointF(width * 0.92, height * 0.28), height * 0.84, "#b41a98", 134, rect)
    side = min(width * 0.83, height * 1.55)
    origin = QPointF(width - side + height * 0.035, -height * 0.245)
    headphone = origin + QPointF(side * 0.205, side * 0.444)
    left = min(width * 0.29, headphone.x() - side * 0.18)
    _wave_lines(painter, left, headphone, height)
    _draw_portrait(painter, origin, side, scale)

    # The text keeps a dark backing when the available width moves the art behind it.
    fade = min(0.78, 345 / width)
    painter.fillRect(
        rect,
        _gradient(
            0,
            width,
            [(0, "#df12131b"), (fade * 0.63, "#a512131b"), (fade, "#4012131b"), (min(0.97, fade + 0.21), "#0012131b")],
        ),
    )
    painter.setClipping(False)
    painter.setPen(QPen(QColor("#353049"), 1))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPath(mask)
    painter.end()
    return poster


class WaveHero(QWidget):
    def __init__(self, description: str, *, height: int = 290) -> None:
        super().__init__()
        self.setObjectName("Hero")
        self.setFixedHeight(height)
        self._cache_key: tuple[int, int, float] | None = None
        self._cache = QImage()
        self._compact = False
        self._short = False
        self._art_height = height
        layout = self._layout = QVBoxLayout(self)
        layout.setContentsMargins(34, 24, 24, 25)
        layout.setSpacing(0)
        layout.addStretch(1)

        brand = QHBoxLayout()
        brand.setSpacing(8)
        waveform = QLabel()
        waveform.setPixmap(_icon(False))
        waveform.setFixedSize(20, 20)
        brand.addWidget(waveform)
        dj = QLabel("DJ FRANKY")
        dj.setStyleSheet("color: #c1ff52; font-size: 12px; font-weight: 750; letter-spacing: 2px;")
        brand.addWidget(dj)
        brand.addStretch(1)
        layout.addLayout(brand)
        layout.addSpacing(6)

        self.title = QLabel("Моя волна")
        self.title.setStyleSheet("color: #f7f7fa; font-size: 59px; font-weight: 800;")
        self.title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout.addWidget(self.title)
        layout.addSpacing(3)

        self.description = QLabel(description)
        self.description.setTextFormat(Qt.TextFormat.PlainText)
        self.description.setStyleSheet("color: #c3c3d2; font-size: 15px;")
        self.description.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.description.setWordWrap(True)
        self.description.setMaximumWidth(290)
        layout.addWidget(self.description)
        self._button_gap = QSpacerItem(0, 24)
        layout.addSpacerItem(self._button_gap)

        self.start_button = QPushButton("Запустить волну")
        self.start_button.setObjectName("PrimaryButton")
        self.start_button.setAccessibleName("Запустить волну")
        self.start_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.start_button.setIcon(QIcon(_icon(True)))
        self.start_button.setIconSize(QSize(19, 19))
        self.start_button.setMinimumHeight(47)
        self.start_button.setStyleSheet("""
            QPushButton { background: #c1ff52; color: #161b0f; border: 2px solid transparent;
                          border-radius: 15px; font-size: 15px; font-weight: 750; padding: 0px 17px; }
            QPushButton:hover { background: #d0ff80; }
            QPushButton:pressed { background: #a5e538; }
            QPushButton:focus { border-color: #f7f7fa; }
            QPushButton:disabled { background: #252a2c; color: #a6a6b5; }
        """)
        layout.addWidget(self.start_button, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addStretch(1)

    def follow_viewport(self, viewport: QWidget) -> None:
        viewport.installEventFilter(self)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if isinstance(event, QResizeEvent):
            short = event.size().height() < 540
            if short != self._short:
                self._short = short
                self._layout.setContentsMargins(34, 12 if short else 24, 24, 12 if short else 25)
                self._button_gap.changeSize(0, 12 if short else 24, QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
                self.start_button.setMinimumHeight(39 if short else 47)
                self._set_title_size()
                self._layout.invalidate()
                self.setFixedHeight(176 if short else self._art_height)
        return super().eventFilter(watched, event)

    def resizeEvent(self, event: QResizeEvent) -> None:
        compact = event.size().width() < 660
        if compact != self._compact:
            self._compact = compact
            self._set_title_size()
        super().resizeEvent(event)

    def _set_title_size(self) -> None:
        font_size = 42 if self._short else 45 if self._compact else 59
        self.title.setStyleSheet(f"color: #f7f7fa; font-size: {font_size}px; font-weight: 800;")

    def paintEvent(self, event: QPaintEvent) -> None:
        key = (self.width(), self.height(), self.devicePixelRatioF())
        if key != self._cache_key:
            self._cache = _poster(*key)
            self._cache_key = key
        painter = QPainter(self)
        painter.drawImage(0, 0, self._cache)
        painter.end()
