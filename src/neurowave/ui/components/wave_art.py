"""Home and My Wave: a cut-edge radio sleeve, with a moving signal into Franky's headphones."""

from __future__ import annotations

from functools import lru_cache
from math import ceil, pi, sin, tau
from pathlib import Path
from time import monotonic

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (
    QColor,
    QHideEvent,
    QImage,
    QLinearGradient,
    QPaintEvent,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
    QResizeEvent,
    QShowEvent,
)
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QSizePolicy, QSpacerItem, QVBoxLayout, QWidget

from neurowave.franky.engine import Pose

from ..state import UiPreferences
from ..viewmodel import PlayerViewModel, UiState
from . import skin
from .icons import icon
from .keys import lit_frame, power_plate
from .plate import cached, chassis, gradient
from .wave_motion import WaveSignal

PORTRAIT = Path(__file__).resolve().parents[2] / "franky" / "art" / "Franky_v2.png"
# All registration marks are in the original artwork's 1254 × 1254 coordinates.
SIDE = 1254
JACK = QPointF(250, 553)
IVORY = "#f5f1e7"
SIGNAL = "#c1ff52"


@lru_cache(maxsize=1)
def _portrait() -> QImage:
    return QImage(str(PORTRAIT))


def _shape(*points: tuple[float, float]) -> QPainterPath:
    path = QPainterPath(QPointF(*points[0]))
    for x, y in points[1:]:
        path.lineTo(x, y)
    path.closeSubpath()
    return path


def _glow(painter: QPainter, center: QPointF, radius: float, color: str, alpha: int) -> None:
    gradient = QRadialGradient(center, radius)
    light = QColor(color)
    light.setAlpha(alpha)
    gradient.setColorAt(0, light)
    light.setAlpha(0)
    gradient.setColorAt(1, light)
    painter.fillRect(QRectF(center.x() - radius, center.y() - radius, radius * 2, radius * 2), gradient)


def _image(width: float, height: float, scale: float) -> QImage:
    image = QImage(ceil(width * scale), ceil(height * scale), QImage.Format.Format_ARGB32_Premultiplied)
    image.setDevicePixelRatio(scale)
    image.fill(Qt.GlobalColor.transparent)
    return image


def _bust(side: float, scale: float) -> QImage:
    """Портрет без изменений; ровный фон рисунка прозрачен, за ним видна лаборатория."""
    square = QRectF(0, 0, side, side)
    bust = _image(side, side, scale)
    painter = QPainter(bust)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    painter.drawImage(square, _portrait())
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
    skin.put(painter, "matte", square)
    painter.end()
    return bust


# Gentle decorative drift when no audio is available. Peaks and true bar heights
# are NEVER fabricated: only an opt-in, PID-isolated Franky pose supplies those.
_SAMPLES = tuple((i / 42, sin(pi * i / 42)) for i in range(43))


def _wire(p: QPainter, left: float, jack: QPointF, height: int, t: float, pose: Pose | None) -> None:
    span = jack.x() - left
    if span < 10:
        return
    energy = pose.power if pose else 0.0
    hit = pose.kick if pose else 0.0
    phase = t * 0.88
    size = min(span * 0.8, height) * (0.17 + 0.05 * energy + 0.04 * hit)
    p.setBrush(Qt.BrushStyle.NoBrush)
    for lane in range(13):
        k = lane / 12
        ribbon = QPainterPath()
        ribbon.moveTo(left, jack.y() + height * 0.225)
        for u, window in _SAMPLES[1:]:
            y = jack.y() + height * 0.225 * (1 - u)
            y += window * size * (sin(tau * 1.27 * u - phase + 3.8 * k) + 0.72 * (k - 0.5))
            ribbon.lineTo(left + u * span, y)
        trace = QLinearGradient(left, 0, jack.x(), 0)
        trace.setColorAt(0, Qt.GlobalColor.transparent)
        trace.setColorAt(0.31, QColor.fromHsvF(0.88 - 0.26 * k, 0.69, 1, 0.76))
        trace.setColorAt(0.83, QColor.fromHsvF(0.66 - 0.17 * k, 0.79, 1, 0.90))
        trace.setColorAt(1, QColor("#acffff"))
        if lane in (1, 6, 11):
            p.setOpacity(0.11)
            p.setPen(QPen(trace, 6))
            p.drawPath(ribbon)
            p.setOpacity(1.0)
        p.setPen(QPen(trace, 1.35 if lane % 4 == 0 else 0.85))
        p.drawPath(ribbon)
        if lane in (1, 6, 11):
            spot = ribbon.pointAtPercent((t * 0.25 + k) % 1)
            _glow(p, spot, 5 + 4 * energy, "#9cffff", 130)
            p.setPen(QPen(QColor("#e4ffff"), 2.8))
            p.drawPoint(spot)


_LEFT = _shape((532, 481), (761, 532), (704, 609), (650, 600), (546, 570), (529, 524))
_RIGHT = _shape((827, 545), (993, 552), (978, 592), (957, 625), (916, 632), (851, 632))
_BOLT = _shape((256, 502), (230, 568), (248, 560), (241, 606), (272, 535), (249, 546))


def _glass(p: QPainter, t: float, pose: Pose | None) -> None:
    """The printed spectrum stays intact at rest; glints are independent of signal levels."""
    p.setPen(Qt.PenStyle.NoPen)
    for left, lens in ((True, _LEFT), (False, _RIGHT)):
        p.save()
        p.setClipPath(lens, Qt.ClipOperation.IntersectClip)
        if pose is None:
            p.fillPath(lens, QColor(42, 9, 82, 64))
        else:
            shade = QLinearGradient(550, 480, 697, 546) if left else QLinearGradient(985, 585, 850, 555)
            shade.setColorAt(0, QColor("#341464" if left else "#460c45"))
            shade.setColorAt(0.60, QColor("#c0361367" if left else "#cf2d0a45"))
            shade.setColorAt(1, Qt.GlobalColor.transparent)
            p.fillPath(lens, shade)
            for i, level in enumerate(pose.bands if left else reversed(pose.bands)):
                x = 547 + 17 * i if left else 955 - 15 * i
                y = 571 + 0.31 * (x - 545) if left else 631 - 0.001 * (x - 895) ** 2
                h = (74 + i if left else 66) * level
                dx, w = (0.16 if left else 0.33) * h, 11 if left else 10
                if h > 0.5:
                    bar = _shape((x - w / 2, y), (x + w / 2, y), (x + dx + w / 2, y - h), (x + dx - w / 2, y - h))
                    p.fillPath(bar, QColor("#22edff" if left else "#ff2b9c"))
                    p.fillRect(QRectF(x + dx - w / 2, y - h, w, 3), QColor("#ecffff"))
        # A passing reflection follows the angle of both lenses, not an FFT simulation.
        sweep = 410 + (t % 5.5) * 340
        if sweep < 1110:
            shine = QLinearGradient(sweep - 52, 510, sweep + 32, 551)
            for f, a in [(0.0, 0), (0.5, 74), (0.68, 0), (0.8, 165), (0.86, 0), (1, 0)]:
                shine.setColorAt(f, QColor(214, 255, 255, a))
            p.fillPath(lens, shine)
        p.restore()


class _Sleeve:
    """Cache the heavy static layers at the actual DPR. Only vectors move."""

    def __init__(self, width: int, height: int, scale: float) -> None:
        self.side = max(height * 1.18, min(width * 0.5, height * 1.36))
        self.origin = QPointF(width - self.side - min(height * 0.30, width * 0.06), -(self.side - height) * 0.36)
        self.jack = self.origin + JACK * (self.side / SIDE)
        self.left = min(max(300, min(470, width * 0.42)), self.jack.x() - 48)
        self.height = height
        self.bust = _bust(self.side, scale)
        self.background = _image(width, height, scale)
        p = QPainter(self.background)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        rect = QRectF(0, 0, width, height)
        skin.metal(p, rect)
        p.fillRect(rect, QColor(0, 0, 0, 120))
        # Лаборатория за Франки. К левому краю растворяется в металле.
        scene = _image(width, height, scale)
        q = QPainter(scene)
        q.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        lab = skin.scene("lab")
        wide = max(self.side * 1.75, height * 1.5)
        middle = self.origin.x() + self.side * 0.5
        q.drawPixmap(QRectF(middle - wide / 2, -height * 0.12, wide, wide * 0.66), lab, QRectF(lab.rect()))
        storm = skin.scene("storm")
        span = self.side * 1.5
        q.drawPixmap(QRectF(middle - span / 2, 0, span, height), storm, QRectF(storm.rect()))
        q.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
        fade = QLinearGradient(middle - wide * 0.5, 0, middle - wide * 0.24, 0)
        fade.setColorAt(0, QColor(0, 0, 0, 0))
        fade.setColorAt(1, QColor(0, 0, 0, 255))
        q.fillRect(rect, fade)
        q.end()
        p.drawImage(0, 0, scene)
        _glow(p, self.jack, height * 0.6, "#0da3bf", 46)
        # Приборные окружности вокруг гнезда наушников.
        p.setBrush(Qt.BrushStyle.NoBrush)
        for k, alpha in ((0.42, 60), (0.60, 34), (0.86, 22)):
            p.setPen(QPen(QColor(150, 190, 210, alpha), 1))
            p.drawEllipse(self.jack, height * k, height * k)
        p.save()
        p.translate(self.jack)
        for i in range(120):
            p.rotate(3)
            p.setPen(QPen(QColor(150, 200, 214, 80 if i % 5 == 0 else 34), 1.2))
            p.drawLine(0, -int(height * 0.48), 0, -int(height * (0.43 if i % 5 == 0 else 0.46)))
        p.restore()
        floor = QLinearGradient(0, height * 0.7, 0, height)
        floor.setColorAt(0, QColor(0, 0, 0, 0))
        floor.setColorAt(1, QColor(0, 0, 0, 150))
        p.fillRect(rect, floor)
        p.end()
        # Рама и табличка лежат поверх портрета.
        self.front = _image(width, height, scale)
        p = QPainter(self.front)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        skin.nine(p, "plate", rect)
        plate = QRectF(width - 212, height - 60, 188, 42)
        if width >= 900 and height >= 200:
            chassis(p, plate, False)
            p.setFont(skin.face(15, spacing=0.8))
            p.setPen(QColor(IVORY))
            p.drawText(plate.adjusted(50, 5, 0, -19), Qt.AlignmentFlag.AlignVCenter, "DJ FRANKY  //")
            p.setFont(skin.face(12, spacing=0.8))
            p.setPen(QColor("#a9a8a0"))
            p.drawText(plate.adjusted(50, 22, 0, -5), Qt.AlignmentFlag.AlignVCenter, "В ЛАБОРАТОРИИ")
            icon("wave", SIGNAL, 26).paint(p, plate.toRect().adjusted(14, 8, -148, -8))
        p.end()

    def paint(self, p: QPainter, t: float, pose: Pose | None) -> None:
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.drawImage(0, 0, self.background)
        hit = pose.kick if pose else 0.0
        p.save()
        p.translate(self.jack)
        nod = pose.nod if pose else 0.0
        p.rotate(0.38 * sin(t * 1.24) + 0.78 * nod)
        p.translate(-self.jack)
        p.drawImage(self.origin, self.bust)
        p.translate(self.origin)
        p.scale(self.side / SIDE, self.side / SIDE)
        _glass(p, t, pose)
        p.restore()
        _wire(p, self.left, self.jack, self.height, t, pose)
        p.save()
        p.translate(self.origin)
        p.scale(self.side / SIDE, self.side / SIDE)
        _glow(p, JACK, 88 + 46 * hit, "#09eaff", round(92 + 25 * sin(t * 2.2) + hit * 90))
        p.fillPath(_BOLT, QColor("#bcffff"))
        p.restore()
        p.drawImage(0, 0, self.front)


class _WaveTitle(QLabel):
    """Трафаретная надпись с потёртостями и лаймовой рамкой вокруг второго слова."""

    def paintEvent(self, event: QPaintEvent) -> None:
        with QPainter(self) as p:
            p.drawPixmap(0, 0, cached(self, "wave-title", self._draw))

    def _draw(self, p: QPainter) -> None:
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        first, _, second = self.text().upper().partition(" ")
        size = min(self.height() * 1.18, self.width() * 0.135)
        font = skin.face(size, display=True, spacing=size * 0.012)
        base = self.height() / 2 + size * 0.335
        gap = skin.worn_text(p, 0, base, first, font, [(first, "#d5d2c8")]) + size * 0.20
        wide = skin.worn_text(p, gap, base, second, font, [(second, "#bdf01f")])
        box = QRectF(gap - 5, base - size * 0.72, wide + 9, size * 0.79)
        for width, alpha in ((5, 22), (1.2, 150)):
            p.setPen(QPen(QColor(196, 247, 53, alpha), width))
            p.drawLine(box.bottomLeft(), box.bottomRight() + QPointF(4, 0))
            p.drawLine(box.topRight() + QPointF(0, 5), box.bottomRight() + QPointF(0, 3))
        p.setPen(QPen(QColor(196, 247, 53, 60), 1))
        p.drawLine(box.topLeft() + QPointF(size, 0), box.topRight())


class _WaveKey(QPushButton):
    """Кнопка и рубильник: одна зона нажатия с одним действием."""

    PLATE = 106

    def paintEvent(self, event: QPaintEvent) -> None:
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            w, h = self.width(), self.height()
            enabled = self.isEnabled()
            tall = min(89.0, float(h))
            plate = self.PLATE * tall / 89
            key = QRectF(5, h / 2 - 22 + (1 if self.isDown() else 0), w - plate - 17, 44)
            if enabled:
                lit_frame(p, key, 7, 1.0)
            p.setPen(QPen(QColor(IVORY if self.hasFocus() else "#e2ff8a" if enabled else "#3a3a36"), 1.4))
            p.setBrush(gradient(key.top(), key.height(), "#d0f646" if self.underMouse() else "#bfe92c", "#a5d01a", "#86ab10") if enabled else QColor("#20211d"))
            p.drawRoundedRect(key, 7, 7)
            p.setPen(QColor("#10140a" if enabled else "#85847c"))
            p.setFont(skin.face(18))
            p.drawText(key.adjusted(20, 0, -40, 0), Qt.AlignmentFlag.AlignVCenter, self.text())
            x, y = key.right() - 24, key.center().y()
            p.fillPath(_shape((x - 6, y - 8), (x + 7, y), (x - 6, y + 8)), QColor("#10140a" if enabled else "#85847c"))
            power_plate(p, QRectF(w - plate, (h - tall) / 2, plate, tall), bool(self.property("live")))


class WaveHero(QWidget):
    def __init__(self, description: str, *, height: int = 290) -> None:
        super().__init__()
        self.setObjectName("Hero")
        self.setFixedHeight(height)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self._cache_key: tuple[int, int, float] | None = None
        self._sleeve: _Sleeve | None = None
        self._short = False
        self._art_height = height
        self._signal: WaveSignal | None = None
        self._prefs = UiPreferences()
        self._shown = False
        self._pose: Pose | None = None
        self._time = 0.0
        self._last = monotonic()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._advance)
        layout = self._layout = QVBoxLayout(self)
        layout.setContentsMargins(34, 14, 16, 8)
        layout.setSpacing(0)
        layout.addStretch(1)

        brand = QHBoxLayout()
        dj = QLabel("—— NEUROWAVE  //  ГЛАВНАЯ ——")
        dj.setStyleSheet(f"color: {SIGNAL}; font-size: 14px; letter-spacing: 1.4px;")
        brand.addWidget(dj)
        brand.addStretch(1)
        layout.addLayout(brand)
        layout.addSpacing(4)

        self.title = _WaveTitle("Моя волна")
        self.title.setFixedHeight(74)
        self.title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        layout.addWidget(self.title)
        layout.addSpacing(6)

        self.description = QLabel(description)
        self.description.setTextFormat(Qt.TextFormat.PlainText)
        self.description.setStyleSheet("color: #d6d4ca; font-size: 16px;")
        self.description.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.description.setWordWrap(True)
        self.description.setMaximumWidth(430)
        layout.addWidget(self.description)
        self.note = QLabel()
        self.note.setTextFormat(Qt.TextFormat.PlainText)
        self.note.setStyleSheet("color: #a9a8a0; font-size: 14px; letter-spacing: 0.6px;")
        layout.addWidget(self.note)
        self._button_gap = QSpacerItem(0, 2)
        layout.addSpacerItem(self._button_gap)

        self.start_button = _WaveKey("Запустить волну")
        self.start_button.setObjectName("PrimaryButton")
        self.start_button.setAccessibleName(self.start_button.text())
        self.start_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.start_button.setFixedHeight(82)
        self.start_button.setMinimumWidth(306)
        self.start_button.setStyleSheet("border: 0; padding: 0;")
        layout.addWidget(self.start_button, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addStretch(1)

    def attach(self, vm: PlayerViewModel, prefs: UiPreferences) -> None:
        self._prefs = prefs
        self._signal = WaveSignal(vm)
        self.destroyed.connect(self._signal.stop)

    def snapshot(self, snap: UiState) -> None:
        if not self._shown:
            return
        signal = self._signal
        reduced = self._prefs.franky_reduced or bool(signal and getattr(signal.vm, "franky_reduced_motion", False))
        if reduced or not snap.is_playing or self.window().isMinimized() or self.visibleRegion().isEmpty():
            self._stop()
            return
        if self._prefs.franky_audio and signal is not None:
            signal.listen(snap)
        elif signal is not None:
            signal.stop()
            self._pose = None
        interval = 40 if self._prefs.franky_audio and snap.is_playing and snap.applied_volume else 67
        if not self._timer.isActive() or self._timer.interval() != interval:
            self._timer.start(interval)
            self._advance()

    def _advance(self) -> None:
        if self._signal and self._prefs.franky_audio:
            self._pose = self._signal.sample()
        now = monotonic()
        self._time += min(0.10, now - self._last) * (1 + (self._pose.power if self._pose else 0))
        self._last = now
        if self._sleeve is not None:
            left = int(min(self._sleeve.left, self._sleeve.origin.x())) - 12
            self.update(left, 0, self.width() - left, self.height())

    def _stop(self) -> None:
        if self._signal:
            self._signal.stop()
        if self._timer.isActive():
            self._timer.stop()
            self._pose = None
            self._time = 0
            self.update()

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self._shown = True
        self.snapshot(self._signal.vm.snapshot() if self._signal else UiState())

    def hideEvent(self, event: QHideEvent) -> None:
        self._shown = False
        self._stop()
        super().hideEvent(event)

    def follow_viewport(self, viewport: QWidget) -> None:
        viewport.installEventFilter(self)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if isinstance(event, QResizeEvent):
            short = event.size().height() < 540
            if short != self._short:
                self._short = short
                self._layout.setContentsMargins(34, 8 if short else 14, 16, 4 if short else 8)
                self._button_gap.changeSize(0, 0 if short else 2, QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
                self.start_button.setFixedHeight(56 if short else 82)
                self.note.setVisible(not short)
                self.title.setFixedHeight(46 if short else 74)
                self._layout.invalidate()
            if not short:
                self.title.setFixedHeight(min(104, max(72, event.size().height() // 8)))
            height = min(334, max(self._art_height, round(event.size().height()*0.38)))
            self.setFixedHeight(176 if short else height)
        return super().eventFilter(watched, event)

    def paintEvent(self, event: QPaintEvent) -> None:
        key = (self.width(), self.height(), self.devicePixelRatioF())
        if key != self._cache_key or self._sleeve is None:
            self._sleeve = _Sleeve(*key)
            self._cache_key = key
        p = QPainter(self)
        try:
            p.save()
            self._sleeve.paint(p, self._time, self._pose)
            p.restore()
            if self.underMouse() and not self._prefs.franky_reduced and not (self._signal and self._signal.vm.franky_reduced_motion):
                jack=self._sleeve.jack
                arc=QPainterPath(jack)
                for i in range(1,32):
                    x=i/32
                    arc.lineTo(jack.x()+x*self._sleeve.side*.61, jack.y()-sin(x*3.14159)*self.height()*.44+sin(i*7.3+self._time*7)*5)
                for width,color in [(6,QColor(149,80,255,75)),(1.6,QColor("#bcffff"))]:
                    p.setPen(QPen(color,width))
                    p.drawPath(arc)
        finally:
            p.end()
