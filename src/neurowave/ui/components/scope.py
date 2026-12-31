"""Семь полос анализатора Франки. При отсутствии сигнала — явно подписанный эскиз."""

from math import sin, pi
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QPainter, QColor, QPen, QPainterPath, QLinearGradient
from PySide6.QtWidgets import QWidget
from ..theme import DEEP_SPACE as t
from . import skin
from .plate import cached, chassis, mono, screen
from .wave_motion import WaveSignal


class Scope(QWidget):
    def __init__(self, spectrum: bool = False):
        super().__init__()
        self.spectrum = spectrum
        self.setMinimumHeight(125)
        self._signal: WaveSignal | None = None
        self._timer = QTimer(self)
        self._timer.setInterval(50)
        self._timer.timeout.connect(self._advance)
        self._bands: tuple[float, ...] = ()
        self._phase = 0.0
        self._hint = "ОЖИДАНИЕ"
        self.setAccessibleName("Спектр потока плеера")

    def attach(self, vm, prefs):
        self._signal = WaveSignal(vm)
        self._prefs = prefs
        self.destroyed.connect(self._signal.stop)

    def snapshot(self, snap):
        if not self._signal:
            return
        active = self.isVisible() and not self.window().isMinimized() and not self.visibleRegion().isEmpty()
        reduced = self._prefs.franky_reduced or self._signal.vm.franky_reduced_motion
        if active and not reduced and snap.is_playing and self._prefs.franky_audio and snap.applied_volume:
            self._signal.listen(snap)
            if not self._timer.isActive():
                self._timer.start()
            return
        hint = "ПАУЗА" if snap.status == "paused" else "ОЖИДАНИЕ"
        if reduced:
            hint = "МЕНЬШЕ ДВИЖЕНИЯ"
        elif not self._prefs.franky_audio:
            hint = "АНАЛИЗ ВЫКЛЮЧЕН  ·  DJ FRANKY → В РИТМ"
        if self._timer.isActive() or self._hint != hint:
            self._hint = hint
            self._stop()

    def _stop(self):
        self._timer.stop()
        if self._signal:
            self._signal.stop()
        self._bands = ()
        self.update()

    def _advance(self):
        if self._signal:
            self._bands = self._signal.sample().bands
            if any(self._bands):
                self._phase += 0.19
            self.update()

    def showEvent(self, event):
        super().showEvent(event)
        if self._signal:
            self.snapshot(self._signal.vm.snapshot())

    def hideEvent(self, event):
        self._stop()
        super().hideEvent(event)

    def _case(self, p):
        w, h = self.width(), self.height()
        chassis(p, QRectF(self.rect()))
        glass = QRectF(15, 13, w - 30, h - 26)
        screen(p, glass, 7, "#040505")
        p.save()
        p.setClipRect(glass.adjusted(2, 2, -2, -2))
        for x in range(30, w, 28):
            p.fillRect(x, 0, 1, h, QColor(150, 190, 194, 17))
        for y in range(h // 2 % 24, h, 24):
            p.fillRect(0, y, w, 1, QColor(150, 190, 194, 17))
        p.restore()
        if self.spectrum:
            return
        # Уголки видоискателя
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        for width, alpha in ((4, 40), (1.6, 210)):
            p.setPen(QPen(QColor(196, 247, 53, alpha), width))
            for cx, dx in ((glass.left() + 9, 14), (glass.right() - 9, -14)):
                for cy, dy in ((glass.top() + 9, 14), (glass.bottom() - 9, -14)):
                    p.drawPolyline([QPointF(cx + dx, cy), QPointF(cx, cy), QPointF(cx, cy + dy)])

    def paintEvent(self, event):
        with QPainter(self) as p:
            w, h = self.width(), self.height()
            p.drawPixmap(0, 0, cached(self, "scope", self._case))
            p.setClipRect(17, 15, w - 34, h - 30)
            p.setFont(mono(13))
            live = any(self._bands)
            if self.spectrum:
                p.setPen(QColor(t.mint))
                p.drawText(34, 40, "●   СПЕКТР")
            p.setPen(QColor(t.muted))
            hint = "СИГНАЛ" if live else "НЕТ СИГНАЛА" if self._timer.isActive() else self._hint
            p.setFont(skin.face(13, spacing=0.7))
            side = Qt.AlignmentFlag.AlignRight if self.spectrum else Qt.AlignmentFlag.AlignLeft
            p.drawText(
                QRectF(36, 26 if self.spectrum else h - 42, w - 72, 18),
                side | Qt.AlignmentFlag.AlignVCenter,
                hint if live else f"ЭСКИЗ  •  {hint}",
            )
            bands = self._bands if live else (0.44, 0.81, 0.92, 0.38, 0.88, 0.62, 0.34)
            g = QLinearGradient(16, 0, w - 16, 0)
            for x, c in [(0, "#8a4bff"), (0.16, "#7a63ff"), (0.36, "#2fa4ff"), (0.58, "#35dbe0"), (0.76, "#8fe23c"), (1, t.mint)]:
                g.setColorAt(x, QColor(c))
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            if self.spectrum:
                for i, v in enumerate(bands):
                    size = (w - 64) / 7
                    for n in range(round(25 * v)):
                        step = (h - 79) / 25
                        # Низ нижнего сегмента на h-33, подписи частот начинаются с h-29 при любой высоте.
                        p.fillRect(QRectF(34 + i * size, h - 31 - (n + 1) * step, size - 7, step - 2), g)
                    p.drawText(
                        QRectF(32 + i * size, h - 29, size, 16),
                        Qt.AlignmentFlag.AlignCenter,
                        ("32", "85", "180", "400", "880", "1.9k", "4.7k")[i],
                    )
                return
            middle, room, span = h * 0.5, (h - 62) * 0.5, w - 36
            edges = [i / 240 for i in range(241)]
            for j in range(9):
                # Нити одного узла: у внешней полная амплитуда, у внутренних меньше.
                lane = 1 - j / 9
                for sign in (1, -1):
                    path = QPainterPath()
                    for i, u in enumerate(edges):
                        k = min(6, int(u * 7))
                        envelope = sin(pi * (7 * u - k)) ** 2 * bands[k]
                        ripple = 1 + 0.10 * sin(self._phase * 1.3 + j * 1.9 + u * 31)
                        y = middle + sign * room * envelope * lane * ripple * (0.92 + 0.08 * sin(self._phase + k * 2.1))
                        if i:
                            path.lineTo(18 + span * u, y)
                        else:
                            path.moveTo(18, y)
                    strands = [(9, 0.05), (1.3, 0.95)] if j == 0 else [(1.0, 0.62 * lane + 0.12)]
                    for width, opacity in strands:
                        p.setOpacity(opacity)
                        p.setPen(QPen(g, width))
                        p.drawPath(path)
            for width, opacity in ((14, 0.07), (6, 0.18), (1.6, 0.95)):
                p.setOpacity(opacity)
                p.setPen(QPen(g, width))
                p.drawLine(QPointF(18, middle), QPointF(w - 18, middle))
