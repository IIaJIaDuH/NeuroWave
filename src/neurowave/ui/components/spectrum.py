"""Sound Lab: спектр и уровни PCM своего mpv. Включается вручную, работает только на виду.

Карточка подписывается на общий захват окна (`vm.pcm`). Выключение, пауза, уход
со страницы, прокрутка за край и сворачивание снимают подписку, и без других
потребителей процесс записи завершается. Если кадров нет, показывается причина,
а не последний уровень.
"""

from __future__ import annotations

import math
from collections import deque
from collections.abc import Callable, Sequence
from time import monotonic
from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QHideEvent, QPaintEvent, QPainter, QPen, QShowEvent, QLinearGradient
from PySide6.QtWidgets import QButtonGroup, QCheckBox, QGridLayout, QHBoxLayout, QLabel, QPushButton, QSizePolicy
from PySide6.QtWidgets import QVBoxLayout, QWidget

from ...franky.capture import LIVE, NO_AUDIO, WAIT, Capture
from ...franky.engine import FRAME_TTL
from ...franky.levels import BAND_CHOICES, LevelFrame, band_edges_hz, merge_bands
from . import skin
from .meter import DarkMeter, Meter
from .plate import Plate, screen
from ..state import UiPreferences
from ..theme import DEEP_SPACE
from ..viewmodel import PlayerViewModel, UiState

#: 20 кадров в секунду; при «меньше движения» 4 кадра и без плавного спада.
INTERVAL_MS, REDUCED_INTERVAL_MS = 50, 250
FLOOR_DB = -90.0
METER_FLOOR_DB = -60.0
#: Столбики растут сразу, а падают не быстрее этого, иначе взгляд не успевает.
FALL_DB_PER_S = 45.0
PEAK_HOLD_S = 1.0
NUMBERS_S = 0.2
FREQUENCIES = (50, 100, 200, 500, 1000, 2000, 5000, 10000)
NOTE = (
    "Поток mpv после DSP и громкости плеера, до громкости устройства. Полосы: RMS в dBFS, среднее L и R, "
    "окно 171 мс, спад сглажен. Пик по отсчётам, держится 1 с (не true peak). RMS за 300 мс (не LUFS), "
    "синус 0 dBFS даёт −3."
)
OFF = "Выключен"
IDLE = "Нет воспроизведения"
STATUS = {LIVE: "Идёт измерение", NO_AUDIO: "Недоступно: нет отдельного потока mpv", WAIT: "Жду поток mpv"}


def fall(shown: float, level: float, seconds: float) -> float:
    """Рост без задержки, спад с ограниченной скоростью. Тишина приходит к нижней границе шкалы."""
    return max(level, shown - FALL_DB_PER_S * seconds, FLOOR_DB)


def db_text(value: float | None) -> str:
    if value is None:
        return "—"
    if value == -math.inf:
        return "−∞"
    return f"{value:.1f}".replace("-0.0", "0.0").replace("-", "−")


def _mono(painter: QPainter) -> None:
    painter.setFont(skin.face(12))


class SpectrumView(QWidget):
    """Столбики полос. Пустой график означает «нет данных», а не тишину."""

    def __init__(self) -> None:
        super().__init__()
        self.setMinimumSize(260, 170)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAccessibleName("Спектр, dBFS")
        self.stage = False
        self.bands: tuple[float, ...] = ()
        self._edges = band_edges_hz(BAND_CHOICES[0])

    def show_bands(self, bands: Sequence[float], count: int) -> None:
        bands = tuple(max(FLOOR_DB, v) for v in bands)
        if bands == self.bands and len(self._edges) == count + 1:
            return
        self.bands, self._edges = bands, band_edges_hz(count)
        self.update()

    def position(self, hz: float) -> float:
        """Доля ширины для частоты: полосы одинаковой ширины, внутри полосы шкала логарифмическая."""
        edges = self._edges
        for i, (low, high) in enumerate(zip(edges, edges[1:], strict=False)):
            if low <= hz < high:
                return (i + math.log(hz / low) / math.log(high / low)) / (len(edges) - 1)
        return 0.0 if hz < edges[0] else 1.0

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        rect = QRectF(38, 8, max(10, self.width() - 46), max(10, self.height() - 30))
        screen(painter, rect.adjusted(-2, -2, 2, 2), 3)
        _mono(painter)
        grid, muted = QPen(QColor(150, 190, 194, 30), 1), QColor(DEEP_SPACE.muted)
        for db in range(0, int(FLOOR_DB) - 1, -15):
            y = rect.top() + db / FLOOR_DB * rect.height()
            painter.setPen(grid)
            painter.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))
            if db % 30 == 0:
                painter.setPen(muted)
                box = QRectF(0, min(max(0.0, y - 8), self.height() - 16), rect.left() - 6, 16)
                painter.drawText(
                    box, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, db_text(float(db))[:-2]
                )
        for hz in FREQUENCIES:
            x = rect.left() + self.position(hz) * rect.width()
            painter.setPen(grid)
            painter.drawLine(QPointF(x, rect.top()), QPointF(x, rect.bottom()))
            painter.setPen(muted)
            text = f"{hz // 1000}k" if hz >= 1000 else str(hz)
            painter.drawText(QRectF(x - 20, rect.bottom() + 4, 40, 16), Qt.AlignmentFlag.AlignCenter, text)
        if self.bands:
            step = rect.width() / len(self.bands)
            bar = QLinearGradient(rect.topLeft(), rect.topRight())
            for at, color in ((0, DEEP_SPACE.violet), (0.42, DEEP_SPACE.cyan), (0.85, DEEP_SPACE.mint)):
                bar.setColorAt(at, QColor(color))
            for i, level in enumerate(self.bands):
                height = (1 - max(FLOOR_DB, min(0.0, level)) / FLOOR_DB) * rect.height()
                if height > 0:
                    painter.fillRect(
                        QRectF(rect.left() + i * step + 1, rect.bottom() - height, max(1, step - 2), height), bar
                    )
        painter.end()


class LevelBars(QWidget):
    """Два вертикальных столбика: заливка RMS, черта пика."""

    def __init__(self) -> None:
        super().__init__()
        self.setFixedWidth(82)
        self.setMinimumHeight(110)
        self.setAccessibleName("Уровни L и R, dBFS")
        self.levels: tuple[tuple[float, float], tuple[float, float]] | None = None

    def show_levels(self, levels: tuple[tuple[float, float], tuple[float, float]] | None) -> None:
        if levels is not None:  # ниже шкалы картинка не меняется, перерисовка не нужна
            (a, b), (c, d) = levels
            levels = (max(a, METER_FLOOR_DB), max(b, METER_FLOOR_DB)), (max(c, METER_FLOOR_DB), max(d, METER_FLOOR_DB))
        if levels != self.levels:
            self.levels = levels
            self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        _mono(painter)
        rect = QRectF(30, 8, self.width() - 32, self.height() - 16)
        for db in (0, -20, -40, -60):
            y = rect.top() + db / METER_FLOOR_DB * rect.height()
            painter.setPen(QColor(DEEP_SPACE.muted))
            box = QRectF(0, min(max(0.0, y - 8), self.height() - 16), 26, 16)
            painter.drawText(box, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, db_text(float(db))[:-2])
        for i in range(2):
            column = QRectF(rect.left() + i * 26, rect.top(), 22, rect.height())
            painter.fillRect(column, QColor(DEEP_SPACE.midnight))
            if self.levels is None:
                continue
            peak, rms = self.levels[0][i], self.levels[1][i]
            height = (1 - max(METER_FLOOR_DB, min(0.0, rms)) / METER_FLOOR_DB) * column.height()
            painter.fillRect(
                QRectF(column.left(), column.bottom() - height, column.width(), height),
                QColor(DEEP_SPACE.mint if i else DEEP_SPACE.cyan),
            )
            if peak > METER_FLOOR_DB:
                y = column.top() + min(0.0, peak) / METER_FLOOR_DB * column.height()
                color = DEEP_SPACE.amber if peak > -0.1 else DEEP_SPACE.ivory
                painter.fillRect(QRectF(column.left(), y, column.width(), 2), QColor(color))
        painter.end()


def _meter(generation: int) -> Any:
    from ...franky.meter import Meter  # NumPy нужен только здесь, в потоке захвата

    return Meter(generation)


class AnalyzerCard(Plate):
    """Подписчик общего захвата. Всё состояние меняется в GUI-потоке."""

    def __init__(self, vm: PlayerViewModel, *, stage: bool = False) -> None:
        super().__init__()
        self.stage = stage
        self._vm = vm
        self._prefs = UiPreferences()
        self.capture = Capture(hub=vm.pcm, analyzer=_meter)
        self._detach: Callable[[], None] | None = None
        self._events: deque[str] = deque(maxlen=64)
        self._generation = 0
        self._pid: int | None = None
        self._latest: float | None = None
        self._shown: tuple[float, ...] = ()
        self._held: list[tuple[float, float]] = []  # пик и его время для L и R
        self._drawn_at = self._numbers_at = -math.inf
        self._clear_readings()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._advance)

        self.mirror: QLabel | None = None  # та же строка состояния рядом со стрелками
        self.setObjectName("AnalyzerCard")
        self._build()
        self.attach(self._prefs)
        self.toggle.toggled.connect(self._toggled)
        self._choice.idToggled.connect(self._bands_changed)

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 13, 24, 13)
        layout.setSpacing(10)
        header = QHBoxLayout()
        title = QLabel("СПЕКТР И УРОВНИ")
        title.setObjectName("RackLabel")
        header.addWidget(title)
        self.status = QLabel(OFF)
        self.status.setObjectName("Muted")
        self.status.setMinimumWidth(0)
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.status.setAccessibleDescription("Состояние анализатора")  # имя для чтеца: сам текст
        header.addSpacing(8)
        header.addWidget(self.status, 1)
        self._choice = QButtonGroup(self)
        self.band_buttons: dict[int, QPushButton] = {}
        for count in BAND_CHOICES:
            button = QPushButton(str(count))
            button.setCheckable(True)
            button.setAccessibleName(f"{count} полосы")
            button.setToolTip(f"Показывать {count} полосы")
            self._choice.addButton(button, count)
            self.band_buttons[count] = button
            header.addWidget(button)
        self.toggle = QCheckBox("Анализатор")
        self.toggle.setToolTip("Измерять только поток mpv этого плеера. Звук не меняется и не сохраняется.")
        header.addWidget(self.toggle)
        layout.addLayout(header)

        self.body = QWidget()
        self.body.setObjectName("Transparent")
        content = QVBoxLayout(self.body)
        content.setContentsMargins(0, 0, 0, 0)
        content.setSpacing(8)
        row = QHBoxLayout()
        row.setSpacing(16)
        self.spectrum = SpectrumView()
        if self.stage:
            self.spectrum.stage = True
            self.spectrum.setMinimumHeight(104)
            self.spectrum.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        row.addWidget(self.spectrum, 1)
        self.bars = LevelBars()
        row.addWidget(self.bars)
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        self.needles = (Meter("L   RMS", decibels=True), Meter("R   RMS", decibels=True))
        pair = QHBoxLayout()
        pair.setSpacing(3)
        for dial in self.needles:
            dial.setFixedSize(150, 112)
            dial.setToolTip(f"{dial.accessibleName()}  ·  −60…0 dBFS")
            pair.addWidget(dial)
        grid.addLayout(pair, 0, 0, 1, 3)
        self.numbers: dict[tuple[str, int], QLabel] = {}
        for column, name in enumerate(("L", "R"), 1):
            grid.addWidget(self._caption(name), 1, column, Qt.AlignmentFlag.AlignRight)
        for line, name in enumerate(("Пик", "RMS"), 2):
            grid.addWidget(self._caption(name), line, 0)
            for column in (0, 1):
                value = QLabel("—")
                value.setStyleSheet("font-size: 15px;")
                value.setMinimumWidth(52)
                value.setAlignment(Qt.AlignmentFlag.AlignRight)
                value.setAccessibleDescription(f"{name} {'LR'[column]}, dBFS")
                self.numbers[name, column] = value
                grid.addWidget(value, line, column + 1)
        grid.addWidget(self._caption("dBFS"), 1, 0, Qt.AlignmentFlag.AlignRight)
        grid.setRowStretch(4, 1)
        row.addLayout(grid)
        content.addLayout(row)
        note = self._caption(NOTE)
        note.setWordWrap(True)
        if self.stage:
            note.setText("RMS за 300 мс  ·  Пик за 1 с  ·  После обработки, до устройства")
            self.setToolTip(NOTE)
        content.addWidget(note)
        self.note = note
        layout.addWidget(self.body)

    @staticmethod
    def _caption(text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("Muted")
        return label

    def attach(self, prefs: UiPreferences) -> None:
        """Взять сохранённый выбор окна. По умолчанию анализатор выключен."""
        self._prefs = prefs
        enabled = prefs.stage_analyzer if self.stage else prefs.soundlab_analyzer
        for widget, value in ((self.band_buttons[prefs.soundlab_bands], True), (self.toggle, enabled)):
            blocked = widget.blockSignals(True)
            widget.setChecked(value)
            widget.blockSignals(blocked)
        self._show_mode()

    def _show_mode(self) -> None:
        on = self.toggle.isChecked()
        self.body.setVisible(on or self.stage)
        if self.stage:
            self.note.setText(
                "RMS за 300 мс  ·  Пик за 1 с  ·  После обработки, до устройства"
                if on
                else "Включите анализатор для измерения потока плеера. Звук не сохраняется."
            )
        for button in self.band_buttons.values():
            button.setVisible(on)
        if not on:
            self._say(OFF)

    def _toggled(self, on: bool) -> None:
        if self.stage:
            self._prefs.stage_analyzer = on
        else:
            self._prefs.soundlab_analyzer = on
        self._show_mode()
        self.update_state(self._vm.snapshot())

    def _bands_changed(self, count: int, checked: bool) -> None:
        if checked:
            self._prefs.soundlab_bands = count
            self._shown = ()  # другие границы: спад со старых значений был бы выдумкой
            self.spectrum.show_bands((), count)

    # --- жизненный цикл ---------------------------------------------------
    def update_state(self, snap: UiState) -> None:
        """Раз за обновление окна: видимость, пауза, свёрнутое окно."""
        if not self.toggle.isChecked():
            self._stop(OFF)
        elif self.window().isMinimized() or not self._on_screen():
            self._stop(STATUS[WAIT])
        elif not snap.is_playing:
            self._stop(IDLE)
        else:
            self._start()

    def _on_screen(self) -> bool:
        """Видна карточка или её приборы: в Sound Lab стрелки стоят выше, на первом экране."""
        return any(w.isVisible() and not w.visibleRegion().isEmpty() for w in (self, *self.needles))

    def _reduced(self) -> bool:
        return self._prefs.franky_reduced or self._vm.franky_reduced_motion

    def _start(self) -> None:
        interval = REDUCED_INTERVAL_MS if self._reduced() else INTERVAL_MS
        if self._timer.isActive() and self._timer.interval() == interval:
            return
        self._timer.start(interval)
        if self._detach is None:
            events = self._events = deque(maxlen=64)
            self._detach = self._vm.observe_franky(lambda name, key, at: events.append(name))
            self._generation += 1
            self._pid = self._vm.franky_audio_pid
            self._advance()

    def _stop(self, reason: str) -> None:
        if self._detach is not None:
            self._detach()
            self._detach = None
            self._timer.stop()
            self.capture.select(self._generation, None)
            self._clear()
        self._say(reason)

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        if self.stage and self.toggle.isChecked() != self._prefs.stage_analyzer:
            self.attach(self._prefs)  # переключили у пластинки
        # Два независимых разрешения, общий выбор разрешения спектра.
        if not self.band_buttons[self._prefs.soundlab_bands].isChecked():
            self.band_buttons[self._prefs.soundlab_bands].setChecked(True)
        self.update_state(self._vm.snapshot())

    def hideEvent(self, event: QHideEvent) -> None:
        self._stop(self.status.text())
        super().hideEvent(event)

    # --- кадр ---------------------------------------------------------------
    def _advance(self) -> None:
        pid = self._vm.franky_audio_pid
        changed = pid != self._pid  # mpv перезапущен: уровни прежнего процесса не продолжаются
        self._pid = pid
        while self._events:
            name = self._events.popleft()
            if name in {"paused", "stopped", "finished", "failed"}:
                self._stop(IDLE)  # снимок окна включит снова, если музыка уже играет
                return
            changed = changed or name in {"track", "resumed", "seek", "output"}
        if changed:
            self._generation += 1
            self._clear()
        self.capture.select(self._generation, pid)
        now = monotonic()
        frames = [f for f in self.capture.drain() if f.generation == self._generation]
        if frames and now - frames[-1].captured_at <= FRAME_TTL:
            self._show_frames(frames, now)
        elif self._latest is not None and now - self._latest > FRAME_TTL:
            self._clear()
        status = self.capture.status
        self._say(STATUS.get(status, status) if pid else STATUS[NO_AUDIO])

    def _show_frames(self, frames: list[LevelFrame], now: float) -> None:
        count = self._prefs.soundlab_bands
        elapsed = now - self._drawn_at
        self._drawn_at = now
        self._latest = frames[-1].captured_at
        bands = merge_bands(frames[-1].bands, count)
        if self._shown and not self._reduced():
            bands = tuple(fall(a, b, elapsed) for a, b in zip(self._shown, bands, strict=True))
        self._shown = bands
        self.spectrum.show_bands(bands, count)
        # Пик берётся из всех кадров с прошлой перерисовки, а не только из последнего.
        for channel in (0, 1):
            peak = max(f.peak[channel] for f in frames)
            held, at = self._held[channel]
            if peak >= held or now - at > PEAK_HOLD_S:
                self._held[channel] = (peak, now)
        peaks = (self._held[0][0], self._held[1][0])
        rms = frames[-1].rms
        self.bars.show_levels((peaks, rms))
        for dial, level in zip(self.needles, rms, strict=True):
            dial.set_rms(level, self._reduced())
        if now - self._numbers_at >= NUMBERS_S:
            self._numbers_at = now
            self._show_numbers(peaks, rms)

    def _show_numbers(self, peaks: Sequence[float | None], rms: Sequence[float | None]) -> None:
        for name, values in (("Пик", peaks), ("RMS", rms)):
            for column in (0, 1):
                self.numbers[name, column].setText(db_text(values[column]))

    def _clear_readings(self) -> None:
        self._latest = None
        self._shown = ()
        self._held = [(-math.inf, -math.inf), (-math.inf, -math.inf)]
        self._drawn_at = self._numbers_at = -math.inf

    def _clear(self) -> None:
        """Нет данных: пустой график и прочерки, а не ноль и не прошлый уровень."""
        self._clear_readings()
        self.spectrum.show_bands((), self._prefs.soundlab_bands)
        self.bars.show_levels(None)
        for dial in self.needles:
            dial.set_rms(None, True)
        self._show_numbers((None, None), (None, None))

    def _say(self, text: str) -> None:
        if self.status.text() != text:
            self.status.setText(text)
            self.status.setToolTip(text)
            if self.mirror is not None:
                self.mirror.setText(text)


class _Quiet:
    """Места, которых в узкой панели нет: полосы и столбики."""

    def show_bands(self, bands: Sequence[float], count: int) -> None:
        return None

    show_levels = show_bands


class _Bar(QWidget):
    """Горизонтальный столбик канала из сегментов."""

    def __init__(self, name: str, color: str) -> None:
        super().__init__()
        self.setAccessibleName(f"Канал {name}, RMS")
        self.name, self.color = name, color
        self.setFixedHeight(20)
        self.level: float | None = None

    def show_level(self, level: float | None) -> None:
        if level is not None:
            level = round(max(METER_FLOOR_DB, min(0.0, level)))
        if level != self.level:
            self.level = level
            self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            screen(p, QRectF(0, 0, 20, 20), 4, "#1a1b19")
            p.setFont(skin.face(13, bold=True))
            p.setPen(QColor(DEEP_SPACE.ivory))
            p.drawText(QRectF(0, 0, 20, 20), Qt.AlignmentFlag.AlignCenter, self.name)
            count = max(4, (self.width() - 28) // 4)
            lit = 0 if self.level is None else round(count * (1 - self.level / METER_FLOOR_DB))
            for i in range(count):
                p.fillRect(QRectF(27 + i * 4, 5, 2.6, 10), QColor(self.color if i < lit else "#2a2b28"))


class SignalDeck(AnalyzerCard):
    """«Уровень сигнала» возле проигрывателя: те же измерения, две стрелки и сумма."""

    def __init__(self, vm: PlayerViewModel) -> None:
        super().__init__(vm, stage=True)

    def _build(self) -> None:
        self.setFixedHeight(214)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 13, 22, 15)
        layout.setSpacing(5)
        header = QHBoxLayout()
        title = QLabel("УРОВЕНЬ СИГНАЛА")
        title.setObjectName("RackLabel")
        header.addSpacing(8)
        header.addWidget(title, 1)
        self.toggle = QCheckBox()
        self.toggle.setAccessibleName("Измерять уровень")
        self.toggle.setToolTip("Измерять только поток mpv этого плеера. Звук не меняется и не сохраняется.")
        header.addWidget(self.toggle)
        layout.addLayout(header)
        self.dark = DarkMeter()
        self.dark.setToolTip(NOTE)
        layout.addWidget(self.dark, 1)
        foot = QHBoxLayout()
        foot.setSpacing(10)
        self.channels = (_Bar("L", DEEP_SPACE.cyan), _Bar("R", DEEP_SPACE.mint))
        for bar in self.channels:
            foot.addWidget(bar, 1)
        self.sum = QLabel("—")
        self.sum.setMinimumWidth(64)
        self.sum.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.sum.setToolTip("Среднее RMS двух каналов, dBFS")
        foot.addWidget(self.sum)
        layout.addLayout(foot)
        self.status = QLabel(OFF)
        self.status.hide()
        self._choice = QButtonGroup(self)
        self.band_buttons = {}
        self.spectrum = self.bars = _Quiet()  # type: ignore[assignment]
        self.needles = ()  # type: ignore[assignment]
        self.numbers = {}

    def attach(self, prefs: UiPreferences) -> None:
        self._prefs = prefs
        blocked = self.toggle.blockSignals(True)
        self.toggle.setChecked(prefs.stage_analyzer)
        self.toggle.blockSignals(blocked)
        self._show_mode()

    def _show_mode(self) -> None:
        if not self.toggle.isChecked():
            self._say(OFF)

    def showEvent(self, event: QShowEvent) -> None:
        QWidget.showEvent(self, event)
        if self.toggle.isChecked() != self._prefs.stage_analyzer:
            self.attach(self._prefs)  # включили на экране «Спектр»
        self.update_state(self._vm.snapshot())

    def _show_frames(self, frames: list[LevelFrame], now: float) -> None:
        self._latest = frames[-1].captured_at
        rms = frames[-1].rms
        self.dark.show_levels((rms[0], rms[1]))
        for bar, level in zip(self.channels, rms, strict=True):
            bar.show_level(level)
        if now - self._numbers_at >= NUMBERS_S:
            self._numbers_at = now
            power = sum(10 ** (level / 10) for level in rms) / 2
            self.sum.setText(f"Σ {db_text(10 * math.log10(power) if power > 0 else -math.inf)} dB")

    def _clear(self) -> None:
        self._clear_readings()
        self.dark.show_levels(None, self._hint())
        for bar in self.channels:
            bar.show_level(None)
        self.sum.setText("—")

    def _hint(self) -> str:
        if not self.toggle.isChecked():
            return "АНАЛИЗ ВЫКЛЮЧЕН"
        text = self.status.text()
        return "НЕТ ПОТОКА MPV" if text == STATUS[NO_AUDIO] else text.upper()

    def _say(self, text: str) -> None:
        super()._say(text)
        if self.dark.levels is None:
            self.dark.show_levels(None, self._hint())
