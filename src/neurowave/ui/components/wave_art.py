"""Home and My Wave: a cut-edge radio sleeve, with a moving signal into Franky's headphones."""

from __future__ import annotations

from functools import lru_cache
from math import ceil, pi, sin, tau
from pathlib import Path
from time import monotonic

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (
    QColor,
    QFont,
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
from .wave_motion import WaveSignal

PORTRAIT = Path(__file__).resolve().parents[2] / "franky" / "art" / "Franky_v2.png"
# All registration marks are in the original artwork's 1254 × 1254 coordinates.
SIDE = 1254
JACK = QPointF(250, 553)
INK = "#101213"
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
    square = QRectF(0, 0, side, side)
    bust = _image(side, side, scale)
    painter = QPainter(bust)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    painter.drawImage(square, _portrait())
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
    mask = QLinearGradient(0, 0, side, 0)
    for stop, color in [(0.0, "#00000000"), (0.09, "#27000000"), (0.21, "#ed000000"), (0.32, "#ff000000"), (0.93, "#ff000000"), (1, "#00000000")]:
        mask.setColorAt(stop, QColor(color))
    painter.fillRect(square, mask)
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
        self.side = max(height * 1.05, min(width * 0.48, height * 1.255))
        self.origin = QPointF(width - self.side - min(height * 0.43, width * 0.084), -(self.side - height) * 0.43)
        self.jack = self.origin + JACK * (self.side / SIDE)
        self.left = min(max(265, min(436, width * 0.36 + 32)), self.jack.x() - 48)
        self.height = height
        self.bust = _bust(self.side, scale)
        self.background = _image(width, height, scale)
        self.corner = _shape((width - 24, 0), (width, 0), (width, 24))
        p = QPainter(self.background)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(0, 0, width, height)
        wash = QLinearGradient(0, 0, width, 0)
        for stop, color in [(0, INK), (0.25, "#090909"), (0.55, "#09091a"), (1, "#080915")]:
            wash.setColorAt(stop, QColor(color))
        p.fillRect(rect, wash)
        from .plate import grain
        p.drawTiledPixmap(rect.toRect(),grain())
        _glow(p, self.jack - QPointF(height * 0.6, -height * 0.15), height * 1.12, "#3732a6", 115)
        _glow(p, self.jack, height * 0.69, "#0da3bf", 70)
        # Engraved vinyl grooves under the moving filaments.
        p.setBrush(Qt.BrushStyle.NoBrush)
        for i in range(34):
            r = height * (0.27 + i * 0.028)
            p.setPen(QPen(QColor(118, 188, 208, 34 if i % 8 == 0 else 13), 0.85))
            p.drawEllipse(self.jack, r, r)
        # Шкала вокруг гнезда наушников, под портретом и живой волной.
        p.translate(self.jack)
        for i in range(120):
            p.rotate(3)
            p.setPen(QPen(QColor(110,185,214,75 if i%5 == 0 else 34),1.2))
            p.drawLine(0, -int(height*.48), 0, -int(height*(.43 if i%5==0 else .46)))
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
        p.fillPath(self.corner, QColor(INK))
        p.translate(self.origin)
        p.scale(self.side / SIDE, self.side / SIDE)
        _glow(p, JACK, 88 + 46 * hit, "#09eaff", round(92 + 25 * sin(t * 2.2) + hit * 90))
        p.fillPath(_BOLT, QColor("#bcffff"))


class _WaveTitle(QLabel):
    """Condensed oblique sleeve lettering instead of a stock heading."""

    def paintEvent(self, event: QPaintEvent) -> None:
        if event.rect().left() > self.width() * 0.38:
            return
        font = QFont("DejaVu Sans")
        font.setWeight(QFont.Weight.Black)
        font.setPixelSize(100)
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, -4)
        letters = QPainterPath()
        letters.addText(0, 0, font, self.text().upper())
        bounds = letters.boundingRect()
        h = min(self.height() * 0.83, self.width() * 0.075)
        w = min(self.width() * 0.385, h * 6.25)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.translate(0, (self.height() + h) / 2)

        p.scale(w / bounds.width(), h / bounds.height())
        p.translate(-bounds.left(), -bounds.bottom())
        ink=QLinearGradient(bounds.left(),0,bounds.right(),0)
        ink.setColorAt(0.408,QColor(IVORY))
        ink.setColorAt(0.41,QColor(SIGNAL))
        p.fillPath(letters,ink)
        p.end()


class _WaveKey(QPushButton):
    def paintEvent(self, event: QPaintEvent) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        p.translate(0, 2 if self.isDown() else 0)
        from .plate import gradient, lamp
        enabled = self.isEnabled()
        ink = QColor(INK if enabled else "#abb0ac")
        face = "#d3ff65" if self.underMouse() else SIGNAL
        # Кнопка и её рычаг — одна зона нажатия с одним действием.
        p.setPen(QPen(QColor(IVORY if self.hasFocus() else "#526108" if enabled else "#292a28"),2))
        p.setBrush(gradient(0,h,"#daff44",face,"#9abe10") if enabled else QColor("#303534"))
        p.drawRoundedRect(QRectF(2,3,w-60,h-7),7,7)
        p.setPen(ink)
        p.drawText(QRectF(6,0,w-104,h-2),Qt.AlignmentFlag.AlignCenter,self.text())
        p.fillPath(_shape((w-90,h/2-8),(w-78,h/2-1),(w-90,h/2+7)),ink)
        p.setBrush(gradient(0,h,"#756d60","#201f1d","#484643"))
        p.setPen(QPen(QColor("#060606"),1.5))
        p.drawRoundedRect(QRectF(w-47,1,43,h-2),4,4)
        p.setBrush(QColor("#040404"))
        p.drawRoundedRect(QRectF(w-40,5,29,h-10),3,3)
        p.setBrush(gradient(9,h-20,"#a09a87","#35322c","#141414","#040405","#30312e"))
        p.drawRoundedRect(QRectF(w-37,8,23,h-16),3,3)
        if enabled:
            lamp(p,w-25,h/2+4,13)
            p.fillRect(w-28,h//2-1,5,h//2-11,QColor(SIGNAL))
        p.end()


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
        layout.setContentsMargins(26, 22, 16, 22)
        layout.setSpacing(0)
        layout.addStretch(1)

        brand = QHBoxLayout()
        dj = QLabel("NEUROWAVE   /   DJ FRANKY")
        dj.setStyleSheet(f"color: {SIGNAL}; font-size: 12px; font-weight: 750; letter-spacing: 2px;")
        brand.addWidget(dj)
        brand.addStretch(1)
        layout.addLayout(brand)
        layout.addSpacing(4)

        self.title = _WaveTitle("Моя волна")
        self.title.setFixedHeight(76)
        self.title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        layout.addWidget(self.title)
        layout.addSpacing(6)

        self.description = QLabel(description)
        self.description.setTextFormat(Qt.TextFormat.PlainText)
        self.description.setStyleSheet("color: #c3c9c5; font-size: 15px;")
        self.description.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.description.setWordWrap(True)
        self.description.setMaximumWidth(290)
        layout.addWidget(self.description)
        self._button_gap = QSpacerItem(0, 12)
        layout.addSpacerItem(self._button_gap)

        self.start_button = _WaveKey("Запустить волну")
        self.start_button.setObjectName("PrimaryButton")
        self.start_button.setAccessibleName(self.start_button.text())
        self.start_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.start_button.setFixedHeight(51)
        self.start_button.setStyleSheet("font-size: 15px; font-weight: 750; padding: 0 65px; border: 0;")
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
                self._layout.setContentsMargins(26, 10 if short else 22, 16, 10 if short else 22)
                self._button_gap.changeSize(0, 10 if short else 12, QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
                self.start_button.setFixedHeight(43 if short else 51)
                self.title.setFixedHeight(49 if short else 76)
                self._layout.invalidate()
            if not short:
                self.title.setFixedHeight(min(108, max(76, event.size().height() // 8)))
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
            from .plate import bolt
            p.setPen(QPen(QColor("#534f47"),1))
            p.drawRoundedRect(self.rect().adjusted(1,1,-2,-2),6,6)
            for edge_x in (12,self.width()-12):
                for y in (12,self.height()-12):
                    bolt(p,edge_x,y,32)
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
