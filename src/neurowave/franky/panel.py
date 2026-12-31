"""Optional Qt bridge. The player does not depend on the renderer, FFT or sound server."""

from __future__ import annotations

import ctypes
import struct
from collections import deque
from pathlib import Path
from time import monotonic
from typing import Any, Callable

from PySide6.QtCore import QPointF, QProcess, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QHideEvent, QImage, QLinearGradient, QPainter, QPainterPath, QPaintEvent, QPen, QResizeEvent, QShowEvent
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from ..ui.components import skin
from ..ui.components.keys import Rocker
from ..ui.components.meter import Meter
from ..ui.components.plate import Plate, Tag, cached, lamp, screen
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
        self._cut = QImage()
        self._cut_from = 0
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
        """Кадр рендерера как есть. Ровный фон рисунка прозрачен: за Франки видна лаборатория."""
        painter = QPainter(self)
        try:
            n = min(self.width(), self.height())
            rect = QRectF((self.width() - n) / 2, self.height() - n, n, n)
            if self._cut.isNull() or self._cut_from != self._image.cacheKey():
                self._cut_from = self._image.cacheKey()
                side = min(self._image.width(), 768)
                self._cut = self._image.scaledToWidth(side, Qt.TransformationMode.SmoothTransformation).convertToFormat(
                    QImage.Format.Format_ARGB32_Premultiplied
                )
                with QPainter(self._cut) as p:
                    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
                    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
                    skin.put(p, "matte", QRectF(0, 0, side, side))
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            painter.drawImage(rect, self._cut)
        finally:
            painter.end()


class _Booth(QWidget):
    """Кабина: рама экрана, лаборатория позади Франки и таблички поверх."""

    PAD = (31, 27, 30, 28)  # окно рамы: слева, сверху, справа, снизу

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("Transparent")
        self.front = _BoothFront(self)

    def glass(self) -> QRectF:
        left, top, right, bottom = self.PAD
        return QRectF(left, top, self.width() - left - right, self.height() - top - bottom)

    def _background(self, p: QPainter) -> None:
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        glass = self.glass()
        path = QPainterPath()
        path.addRoundedRect(glass.adjusted(-3, -3, 3, 3), 38, 38)
        p.setClipPath(path)
        p.fillRect(self.rect(), QColor("#050409"))
        lab = skin.scene("lab")
        k = max(glass.width() / 770, glass.height() / 509)
        size = QRectF(0, 0, 770 * k, 509 * k)
        size.moveCenter(glass.center())
        size.moveTop(glass.top())
        p.drawPixmap(size, lab, QRectF(lab.rect()))
        storm = skin.scene("storm")
        p.setOpacity(0.85)
        p.drawPixmap(QRectF(glass.left() + glass.width() * 0.10, glass.top(), glass.width() * 0.80, glass.height() * 0.62), storm, QRectF(storm.rect()))

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self.front.setGeometry(self.rect())
        self.front.raise_()

    def paintEvent(self, event: QPaintEvent) -> None:
        with QPainter(self) as p:
            p.drawPixmap(0, 0, cached(self, "booth", self._background))


class _BoothFront(QWidget):
    """Рама и подписи. Мышь проходит насквозь."""

    def __init__(self, booth: _Booth) -> None:
        super().__init__(booth)
        self._booth = booth
        self._state = ("", False)
        self.setObjectName("Transparent")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def show_state(self, text: str, live: bool) -> None:
        if (text, live) != self._state:
            self._state = (text, live)
            self.update()

    def _case(self, p: QPainter) -> None:
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        glass = self._booth.glass()
        path = QPainterPath()
        path.addRoundedRect(glass.adjusted(-2, -2, 2, 2), 38, 38)
        p.save()
        p.setClipPath(path)
        floor = QLinearGradient(0, glass.bottom() - glass.height() * 0.36, 0, glass.bottom())
        floor.setColorAt(0, QColor(3, 3, 6, 0))
        floor.setColorAt(1, QColor(3, 3, 6, 205))
        p.fillRect(glass, floor)
        p.restore()
        skin.nine(p, "bezel", QRectF(self.rect()))
        size = max(40.0, min(74.0, glass.height() * 0.16))
        x, base = glass.left() + 26, glass.bottom() - 46
        chip = QRectF(x, base - size * 0.72 - 32, 104, 22)
        p.setPen(QPen(QColor("#5f7a12"), 1))
        p.setBrush(QColor(20, 26, 6, 225))
        p.drawRoundedRect(chip, 4, 4)
        p.setFont(skin.face(14, spacing=0.6))
        p.setPen(QColor("#c4f735"))
        p.drawText(chip, Qt.AlignmentFlag.AlignCenter, "⁄⁄⁄  В ЭФИРЕ")
        skin.worn_text(p, x, base, "DJ FRANKY", skin.face(size, display=True), [("DJ FRANKY", "#d6d3c8")])
        p.setFont(skin.face(15, spacing=1.8))
        p.setPen(QColor("#b9b7ac"))
        p.drawText(QRectF(x + 1, base + 8, 420, 20), Qt.AlignmentFlag.AlignVCenter, "ЖИВОЙ МИКС  •  ЛАБОРАТОРИЯ ЗВУКА")

    def paintEvent(self, event: QPaintEvent) -> None:
        with QPainter(self) as p:
            p.drawPixmap(0, 0, cached(self, "booth-front", self._case))
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            glass = self._booth.glass()
            text, live = self._state
            p.setFont(skin.face(14, spacing=0.8))
            for title, right, on in (("КАБИНА 01", False, True), (text, True, live)):
                if not title:
                    continue
                w = p.fontMetrics().horizontalAdvance(title) + 40
                box = QRectF(glass.right() - w - 22 if right else glass.left() + 22, glass.top() + 18, w, 25)
                p.setPen(QPen(QColor("#5a564c"), 1))
                p.setBrush(QColor(8, 8, 12, 205))
                p.drawRoundedRect(box, 6, 6)
                if on:
                    lamp(p, box.left() + 14, box.center().y(), 9)
                else:
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(QColor("#6d6a60"))
                    p.drawEllipse(QPointF(box.left() + 14, box.center().y()), 3, 3)
                p.setPen(QColor("#efede6"))
                p.drawText(box.adjusted(26, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter, title)


class _Bands(QWidget):
    """Семь полос, которые видит Франки. Без сигнала пусто."""

    def __init__(self) -> None:
        super().__init__()
        self.setAccessibleName("Полосы, которые слышит Франки")
        self.setMinimumHeight(52)
        self.levels: tuple[int, ...] = ()

    def show_bands(self, bands: Any) -> None:
        levels = tuple(round(16 * max(0.0, min(1.0, v))) for v in bands)
        if levels != self.levels:
            self.levels = levels
            self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        with QPainter(self) as p:
            w, h = self.width(), self.height()
            screen(p, QRectF(0, 0, w, h), 5)
            size = (w - 24) / 7
            rows = max(4, int((h - 16) // 5))
            for i in range(7):
                level = self.levels[i] if i < len(self.levels) else 0
                lit = round(rows * level / 16)
                for n in range(rows):
                    color = "#26271f" if n >= lit else "#c4f735" if n < rows * 0.72 else "#e8b45b"
                    p.fillRect(QRectF(12 + i * size, h - 11 - n * 5, size - 6, 3.4), QColor(color))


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
        box.setSpacing(3)
        box.setContentsMargins(0, 0, 0, 0)
        self.portrait = Portrait(self)
        self.set_side(900)
        self.frame = _Booth()
        mount = QVBoxLayout(self.frame)
        mount.setContentsMargins(*_Booth.PAD)
        mount.addWidget(self.portrait, 1, Qt.AlignmentFlag.AlignHCenter)
        self.frame.front.raise_()
        box.addWidget(self.frame, 1)
        self._options_row = Plate(self)
        self._options_row.setObjectName("Transparent")
        self._options_row.setFixedWidth(312)
        row = QVBoxLayout(self._options_row)
        row.setContentsMargins(12, 14, 12, 15)
        row.setSpacing(6)
        row.addWidget(Tag("ПУЛЬТ УПРАВЛЕНИЯ", "КАБИНА DJ FRANKY", width=186), 0, Qt.AlignmentFlag.AlignHCenter)
        self.auto = Rocker("Автоэмоции", "реакция на трек", "face")
        self.audio = Rocker("В ритм", "слушает поток", "wave")
        self.reduce = Rocker("Меньше движения", "спокойный режим", "pause")
        self.audio.setToolTip("Анализировать только поток mpv этого плеера. Звук не сохраняется.")
        bank = QHBoxLayout()
        bank.setSpacing(2)
        row.addLayout(bank, 3)
        for button, value in (
            (self.auto, prefs.franky_auto),
            (self.audio, prefs.franky_audio),
            (self.reduce, prefs.franky_reduced),
        ):
            button.setChecked(value)
            button.toggled.connect(self._options)
            button.setObjectName("FrankySwitch")
            button.setAccessibleName(button.text())
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            bank.addWidget(button)
        box.addWidget(self._options_row)
        self.meter = Meter("ЭНЕРГИЯ  %", wide=True)
        row.addWidget(self.meter, 0, Qt.AlignmentFlag.AlignCenter)
        self.note = Tag("")
        self.note.setFixedWidth(262)
        row.addWidget(self.note, 0, Qt.AlignmentFlag.AlignHCenter)
        caption = QLabel("ЧТО СЛЫШИТ ФРАНКИ")
        caption.setObjectName("Legend")
        caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
        row.addWidget(caption)
        self.bands = _Bands()
        self.bands.setMaximumHeight(112)
        row.addWidget(self.bands, 1)
        row.addStretch(0)
        self._options()

    def show_controls(self, visible: bool) -> None:
        self._options_row.setVisible(visible)
        self.note.setVisible(visible)

    def set_side(self, side: int) -> None:
        n = max(112, min(900, side))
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
        self.bands.show_bands(self.pose.bands if engine.accepts_audio else ())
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
        self.frame.front.show_state(
            "МЕНЬШЕ ДВИЖЕНИЯ" if engine.reduced else "СЛУШАЕТ" if engine.accepts_audio and pid else "ИГРАЕТ" if engine.playing else "ПАУЗА",
            engine.playing and not engine.reduced,
        )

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
