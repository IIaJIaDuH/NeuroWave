"""Optional Qt bridge. The player does not depend on the renderer, FFT or sound server."""

from __future__ import annotations

import ctypes
import struct
from collections import deque
from pathlib import Path
from time import monotonic
from typing import Any, Callable

from PySide6.QtCore import QProcess, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QHideEvent, QImage, QPaintEvent, QPainter, QPainterPath, QPen, QShowEvent
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from ..ui.components.meter import Meter
from ..ui.components.plate import Plate, counter, gradient, chassis, cached, lamp
from .capture import Capture
from .engine import AnalysisFrame, FrankyEngine, Pose

ROOT = Path(__file__).parent
RENDERER = ROOT / "native/franky-render"
SIZE = 384
FRAME_LENGTH = SIZE * SIZE * 3
# The texture goes through a pipe and takes seconds when the kernel has shrunk
# it (per-user pipe budget exhausted). A pose sent behind it would start the
# request watchdog before the renderer can answer.
STALL_TIMEOUT = 15.0
# 15 кадров в секунду: рендер кадра дорог, 30 кадров съедали заметную
# долю ядра при открытом разделе Франки (аудит 22.12.2026).
FRAME_INTERVAL_MS = 67
# Упавший рендерер, который уже рисовал, поднимается снова: через 1, 5 и 30 с.
# Пять минут без сбоев возвращают все три попытки.
RESTART_DELAYS_MS = (1000, 5000, 30000)
HEALTHY_AFTER = 300.0


def _release_memory() -> None:
    """Вернуть системе ~17 МБ временных копий портрета. Без glibc ничего не делает."""
    try:
        ctypes.CDLL(None).malloc_trim(0)
    except (AttributeError, OSError):
        pass


class Portrait(QWidget):
    """Fixed-depth render queue. Retains a static fallback on errors and hung children."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setObjectName("Transparent")
        self.setAccessibleName("DJ Franky 2.0")
        self._source = QImage()
        self._image = QImage()
        self._process: QProcess | None = None
        self._pending: tuple[float, int] | None = None
        self._last: tuple[float, ...] = ()
        self._buffer = bytearray()
        self._epoch = 0
        self._stalled: float = 0.0
        self._broken = not RENDERER.is_file()
        self._restarts = 0
        self._drawn_at: float | None = None  # первый кадр нынешнего процесса
        self._retry = QTimer(self)
        self._retry.setSingleShot(True)
        self._retry.timeout.connect(self.start)
        self.frames = 0

    def sizeHint(self) -> QSize:
        return QSize(self.maximumWidth(), self.maximumHeight())

    @property
    def fallback(self) -> bool:
        return self._broken

    @property
    def restarting(self) -> bool:
        return self._retry.isActive()

    def start(self) -> None:
        if self._source.isNull():
            self._source = QImage(str(ROOT / "art/Franky_v2.png")).convertToFormat(QImage.Format.Format_RGBA8888)
            if self._source.width() != 1254 or self._source.height() != 1254:
                self._broken = True
            self._image = self._source
        if self.fallback or self._process:
            return
        proc = self._process = QProcess(self)
        proc.setProgram(str(RENDERER))
        proc.setStandardErrorFile(QProcess.nullDevice())
        proc.started.connect(lambda: self._send_texture(proc))
        proc.errorOccurred.connect(lambda error: self._failure(proc))
        proc.finished.connect(lambda *_: self._failure(proc))
        proc.readyReadStandardOutput.connect(lambda: self._output(proc))
        proc.start()

    def _send_texture(self, proc: QProcess) -> None:
        if proc is self._process:
            if proc.write(bytes(self._source.constBits())) != self._source.sizeInBytes():
                self._failure(proc)

    def _failure(self, proc: QProcess) -> None:
        if proc is not self._process:
            return
        drawn_at = self._drawn_at
        self.stop()
        if drawn_at is not None and monotonic() - drawn_at > HEALTHY_AFTER:
            self._restarts = 0
        # Процесс, который не нарисовал ни кадра, не заработает и со второго раза.
        if drawn_at is None or self._restarts >= len(RESTART_DELAYS_MS):
            self._broken = True
        else:
            self._retry.start(RESTART_DELAYS_MS[self._restarts])
            self._restarts += 1
        self.update()

    def stop(self, *, closing: bool = False) -> None:
        self._retry.stop()
        self._drawn_at = None
        proc, self._process = self._process, None
        if proc is not None:
            if proc.state() != QProcess.ProcessState.NotRunning:
                proc.finished.connect(proc.deleteLater)
                proc.kill()
                if closing:
                    proc.waitForFinished(300)
            else:
                proc.deleteLater()
        self._pending = None
        self._stalled = 0.0
        self._last = ()
        self._image = self._source
        self._buffer.clear()

    def submit(self, pose: Pose, epoch: int, now: float) -> None:
        self._epoch = epoch
        proc = self._process
        if proc is None or proc.state() != QProcess.ProcessState.Running:
            return
        if proc.bytesToWrite():
            self._stalled = self._stalled or now
            if now - self._stalled > STALL_TIMEOUT:
                self._failure(proc)
            return
        self._stalled = 0.0
        if self._pending:
            if now - self._pending[0] > 2:
                self._failure(proc)
            return
        controls = pose.controls()
        if controls == self._last:
            return
        self._last = controls
        self._pending = now, epoch
        payload = struct.pack("<26f", *controls)
        if proc.write(payload) != len(payload):
            self._failure(proc)

    def _output(self, proc: QProcess) -> None:
        if proc is not self._process:
            return
        self._buffer.extend(proc.readAllStandardOutput().data())
        if len(self._buffer) < FRAME_LENGTH:
            return
        if self._pending is None or len(self._buffer) != FRAME_LENGTH:
            self._failure(proc)
            return
        if self._epoch == self._pending[1]:
            im = QImage(bytes(self._buffer), SIZE, SIZE, SIZE * 3, QImage.Format.Format_RGB888)
            self._image = im.copy()
            self.frames += 1
            if self._drawn_at is None:
                self._drawn_at = monotonic()
                _release_memory()
            self.update()
        else:
            self._last = ()
        self._buffer.clear()
        self._pending = None

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            n = min(self.width(), self.height())
            rect = QRectF((self.width() - n) / 2 + 1, (self.height() - n) / 2 + 1, n - 2, n - 2)
            radius = min(22.0, n * 0.07)
            path = QPainterPath()
            path.addRoundedRect(rect, radius, radius)
            painter.save()
            painter.setClipPath(path)
            painter.drawImage(rect, self._image)
            painter.restore()
            painter.setPen(QPen(QColor(160, 221, 224, 80), 1.0))
            painter.drawPath(path)
        finally:
            painter.end()


class _Booth(Plate):
    """Корпус с двумя перфорированными решётками по краям экрана."""

    def _background(self, p: QPainter) -> None:
        w, h = self.width(), self.height()
        chassis(p, QRectF(self.rect()))
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor("#645d51"), 2))
        p.setBrush(QColor("#05050d"))
        p.drawRoundedRect(QRectF(17, 17, w - 34, h - 34), 23, 23)
        rail = min(128, (w - min(640, h - 40)) // 2 - 28)
        if rail < 22:
            return
        for x, color in ((27, "#562484"), (w-27-rail, "#164d67")):
            for y in range(39, h-35, 8):
                p.fillRect(x,y,rail,4,QColor("#18181c"))
                p.fillRect(x,y+1,rail,2,QColor("#030305"))
            p.fillRect(x + rail//2 - 2, 39, 4, h-78, QColor(color))

    def paintEvent(self, event: QPaintEvent) -> None:
        with QPainter(self) as p:
            p.drawPixmap(0,0,cached(self, "booth", self._background))


class _Rocker(QCheckBox):
    """Большие клавиши с доступным названием и стандартным управлением Qt."""

    def sizeHint(self) -> QSize:
        return QSize(94, 134)

    def hitButton(self, pos: Any) -> bool:
        return self.rect().contains(pos)

    def paintEvent(self, event: QPaintEvent) -> None:
        with QPainter(self) as p:
            p.drawPixmap(0,0,cached(self, "plate", lambda layer: chassis(layer, QRectF(self.rect()))))
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            if not self.isEnabled():
                p.setOpacity(0.54)
            on = self.isChecked()
            if on:
                lamp(p,12,12,16)
            w, h = self.width(), self.height()
            p.translate(w / 2, (h - 28) / 2)
            p.setPen(QPen(QColor("#c3ff19" if self.hasFocus() or self.underMouse() else "#655c50"), 1.5))
            p.setBrush(QColor("#060607"))
            p.drawRoundedRect(QRectF(-21,-34,42,68),6,6)
            p.save()
            if not on:
                p.scale(1,-1)
            p.translate(0, 2 if self.isDown() else 0)
            p.setBrush(gradient(-29,58,"#bbb5a6","#413c35","#161512","#090a09","#393933","#756e61"))
            p.setPen(QPen(QColor("#020202"), 1.5))
            p.drawRoundedRect(QRectF(-16,-29,32,58),4,4)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#c6fa0c" if on else "#65605a"))
            p.drawRoundedRect(QRectF(-12,-22,24,8),2,2)
            if on:
                lamp(p, 0, -18, 19)
            p.restore()
            font = p.font()
            font.setPixelSize(11)
            p.setFont(font)
            p.setPen(QColor("#cdf82e" if on else "#e7e2d6"))
            p.drawText(QRectF(-w/2,h/2-38,w,32),Qt.AlignmentFlag.AlignCenter,self.text().replace("Меньше ","Меньше\n"))


class FrankyPanel(QWidget):
    """Read-only observer. All engine state is mutated on this widget's thread."""

    def __init__(self, vm: Any, likes: Any, prefs: Any, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("Transparent")
        self._vm = vm
        self._likes = likes
        self._prefs = prefs
        self._closed = False
        self._active = False
        self._global_reduce = False
        self._unsubscribe: list[Callable[[], None]] = []
        self._events: deque[tuple[str, str | None, float]] = deque(maxlen=128)
        self._pending_like: tuple[int, str] | None = None
        self._track: Any = None
        self._pid: int | None = None
        self.capture = Capture(hub=getattr(vm, "pcm", None))
        self.engine = FrankyEngine(monotonic(), automatic=prefs.franky_auto, reduced=prefs.franky_reduced)
        self.engine.configure(monotonic(), visible=False)
        self._timer = QTimer(self)
        self._timer.setInterval(FRAME_INTERVAL_MS)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self.advance)
        box = QHBoxLayout(self)
        box.setSpacing(10)
        box.setContentsMargins(0, 0, 0, 0)
        self.portrait = Portrait(self)
        self.set_side(640)
        self.frame = _Booth()
        mount=QVBoxLayout(self.frame)
        mount.setContentsMargins(18,18,18,18)
        mount.addWidget(self.portrait,1,Qt.AlignmentFlag.AlignHCenter)
        box.addWidget(self.frame,1)
        self._options_row = Plate(self)
        self._options_row.setObjectName("Transparent")
        row=QVBoxLayout(self._options_row)
        row.setContentsMargins(21,16,21,16)
        row.setSpacing(5)
        row.addWidget(counter("DJ FRANKY   /   ПУЛЬТ"))
        self.auto = _Rocker("Автоэмоции")
        self.audio = _Rocker("В ритм")
        self.reduce = _Rocker("Меньше движения")
        self.audio.setToolTip("Анализировать только поток mpv этого плеера. Звук не сохраняется.")
        bank = QHBoxLayout()
        bank.setSpacing(2)
        row.addLayout(bank, 1)
        for button, value in (
            (self.auto, prefs.franky_auto),
            (self.audio, prefs.franky_audio),
            (self.reduce, prefs.franky_reduced),
        ):
            button.setChecked(value)
            button.toggled.connect(self._options)
            button.setObjectName("FrankySwitch")
            button.setMinimumSize(89,120)
            button.setMaximumHeight(192)
            button.setAccessibleName(button.text())
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            bank.addWidget(button)
        box.addWidget(self._options_row)
        self.note = QLabel()
        self.note.setObjectName("Muted")
        self.note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.meter=Meter("ЭНЕРГИЯ  %")
        self.meter.setFixedSize(256,122)
        row.addWidget(self.meter,0,Qt.AlignmentFlag.AlignCenter)
        self.note.setWordWrap(True)
        self.note.setFixedWidth(276)
        row.addWidget(self.note)
        self._options()

    def show_controls(self, visible: bool) -> None:
        self._options_row.setVisible(visible)
        self.note.setVisible(visible)

    def set_side(self, side: int) -> None:
        n = max(112, min(640, side))
        self.portrait.setMinimumWidth(112)
        self.portrait.setMaximumWidth(n)
        self.portrait.setMaximumHeight(n)
        self.portrait.updateGeometry()

    def _options(self) -> None:
        p = self._prefs
        p.franky_auto, p.franky_audio, p.franky_reduced = (
            self.auto.isChecked(),
            self.audio.isChecked(),
            p.franky_reduced if self._global_reduce else self.reduce.isChecked(),
        )
        self._sync_motion()
        self.engine.configure(
            monotonic(),
            automatic=p.franky_auto,
            muted=not p.franky_audio or getattr(self, "_silent", False),
        )
        if self._active:
            self.advance()

    def _sync_motion(self) -> None:
        forced = bool(getattr(self._vm, "franky_reduced_motion", False))
        reduced = forced or self._prefs.franky_reduced
        if forced != self._global_reduce:
            self._global_reduce = forced
            blocked = self.reduce.blockSignals(True)
            self.reduce.setChecked(reduced)
            self.reduce.blockSignals(blocked)
            self.reduce.setEnabled(not forced)
            self.reduce.setToolTip("Включено в настройках плеера" if forced else "")
        self.audio.setEnabled(not reduced)
        self.auto.setEnabled(not reduced)
        self.engine.configure(monotonic(), reduced=reduced)

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        if self._closed or self._active:
            return
        self._active = True
        self._sync_motion()
        self.portrait.start()
        now = monotonic()
        self.engine.configure(now, visible=True)
        self._events = deque(maxlen=128)
        if self._vm:
            queue = self._events
            self._unsubscribe.append(self._vm.observe_franky(lambda name, key, at: queue.append((name, key, at))))
            snap = self._vm.snapshot()
            self._track = snap.track
            self._silent = snap.applied_volume == 0
            self.engine.configure(now, muted=self._silent or not self.audio.isChecked())
            if snap.is_playing:
                self.engine.transport("track", now, getattr(self._track, "key", None))
        if self._likes:
            self._unsubscribe.append(self._likes.on_change(self._like_changed))
        if self.engine.automatic and not self.engine.reduced and not self.engine.playing:
            self.engine.wake(now)
        self._timer.start()
        self.advance()

    def _like_changed(self) -> None:
        if not self._active or not self._track:
            return
        self._drain()
        key = self._track.key
        if key != self.engine.track:
            self._pending_like = None
            return
        view = self._likes.view(self._track)
        token = (self.engine.generation, key)
        if view.pending == "like":
            if self._pending_like is None:
                self._pending_like = token
        elif view.pending is None:
            if self._pending_like == token and view.liked and not view.retry:
                now = monotonic()
                self.engine.event("liked", now, token[0], now, key)
            self._pending_like = None

    def snapshot(self, snap: Any) -> None:
        if not self._active:
            return
        self._sync_motion()
        self._drain()
        self._track = snap.track
        self._silent = snap.applied_volume == 0
        self.engine.configure(monotonic(), muted=self._silent or not self.audio.isChecked())
        # На паузе оставляем один кадр. События и возобновление обрабатывает снимок окна.
        if snap.status=="paused" or self.engine.reduced:
            if self._timer.isActive():
                self._timer.stop()
                self.advance()
        elif not self._timer.isActive():
            self._timer.start()

    def _drain(self) -> None:
        for _ in range(128):
            try:
                name, key, at = self._events.popleft()
            except IndexError:
                return
            now = monotonic()
            if name == "next":
                self.engine.event(name, now, self.engine.generation, at, key)
            else:
                if name in {"track", "finished", "stopped", "failed"}:
                    self._pending_like = None
                self.engine.transport(name, now, key, captured_at=at)

    def feed_analysis(self, frame: AnalysisFrame) -> bool:
        return self.engine.feed(frame, monotonic())

    def advance(self) -> None:
        if not self._active:
            return
        if self._global_reduce != bool(getattr(self._vm, "franky_reduced_motion", False)):
            self._sync_motion()
        self._drain()
        engine = self.engine
        pid = self._vm.franky_audio_pid if self._vm and engine.accepts_audio and not self.portrait.fallback else None
        if pid != self._pid:
            if self._pid is not None and engine.accepts_audio:
                engine.transport("output", monotonic())
            self._pid = pid
        self.capture.select(engine.generation, pid)
        for frame in self.capture.drain():
            self.feed_analysis(frame)
        now = monotonic()
        self.pose = engine.step(now)
        self.meter.set_level(self.pose.power if engine.accepts_audio else 0, True)
        self.portrait.submit(self.pose, engine.generation, now)
        if self.portrait.fallback:
            text = "Статичный портрет · соберите модуль анимации"
        elif self.portrait.restarting:
            text = "Анимация перезапускается"
        elif engine.reduced:
            text = "Меньше движения"
        elif self._vm and engine.accepts_audio:
            text = self.capture.status if pid else "Нет отдельного потока mpv"
        elif not self._vm:
            text = "Демо · синтезированный звук"
        else:
            text = "Отдыхает" if not engine.playing else "Анализ музыки выключен"
        if self.note.text() != text:
            self.note.setText(text)

    def _detach(self) -> None:
        if not self._active:
            return
        self._active = False
        self._timer.stop()
        self._pending_like = None
        self.engine.configure(monotonic(), visible=False)
        self.engine.transport("stopped", monotonic())
        for cancel in self._unsubscribe:
            cancel()
        self._unsubscribe.clear()
        self._pid = None
        self.capture.select(self.engine.generation, None)
        self.portrait.stop(closing=self._closed)

    def hideEvent(self, event: QHideEvent) -> None:
        self._detach()
        super().hideEvent(event)

    def shutdown(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._detach()
        self.capture.close()
