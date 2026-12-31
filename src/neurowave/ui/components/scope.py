"""Семь полос анализатора Франки. При отсутствии сигнала — явно подписанный эскиз."""

from math import sin, pi
from PySide6.QtCore import Qt, QRectF, QTimer
from PySide6.QtGui import QPainter, QColor, QPen, QPainterPath, QLinearGradient
from PySide6.QtWidgets import QWidget
from ..theme import DEEP_SPACE as t
from .plate import cached, chassis, mono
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

    def paintEvent(self, event):
        with QPainter(self) as p:
            w, h = self.width(), self.height()
            p.drawPixmap(0, 0, cached(self, "plate", lambda layer: chassis(layer, QRectF(self.rect()))))
            p.setClipRect(16, 9, w - 32, h - 18)
            p.fillRect(self.rect(), QColor(t.black))
            for grid_x in range(16, w, 26):
                p.fillRect(grid_x, 0, 1, h, QColor(155, 190, 194, 23))
            for grid_y in range(h // 2 % 22, h, 22):
                p.fillRect(0, grid_y, w, 1, QColor(155, 190, 194, 23))
            p.setFont(mono(11))
            live = any(self._bands)
            p.setPen(QColor(t.mint))
            p.drawText(28, 29, "●   СПЕКТР" if self.spectrum else "●   ГЕНЕРАТОР ВОЛНЫ")
            p.setPen(QColor(t.muted))
            hint = "СИГНАЛ" if live else "НЕТ СИГНАЛА" if self._timer.isActive() else self._hint
            p.drawText(
                QRectF(0, 14, w - 28, 20),
                Qt.AlignmentFlag.AlignRight,
                "  ".join([hint] if live else ["ЭСКИЗ  /", hint]),
            )
            bands = self._bands if live else (0.44, 0.81, 0.35, 0.59, 0.85, 0.28, 0.45)
            g = QLinearGradient(16, 0, w - 16, 0)
            for x, c in [(0, t.violet), (0.46, t.cyan), (1, t.mint)]:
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
            else:
                for j in range(14):
                    path = QPainterPath()
                    for i in range(401):
                        u = i / 400
                        k = min(6, int(u * 7))
                        a = sin(pi * (7 * u - k)) ** 2 * bands[k]
                        phase = self._phase + j * 0.48 + u * 7 * pi
                        y = h * 0.54 + (h - 54) * 0.55 * a * sin(phase) * (0.78 + 0.22*sin(j*2.2+u*36))
                        if i:
                            path.lineTo(16 + (w - 32) * u, y)
                        else:
                            path.moveTo(16, y)
                    for width, opacity in [(16, 0.042), (5, 0.1), (1.35, 0.94 if j == 0 else 0.4)]:
                        p.setOpacity(opacity)
                        p.setPen(QPen(g, width))
                        p.drawPath(path)
