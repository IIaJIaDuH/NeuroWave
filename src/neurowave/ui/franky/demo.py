"""Run with python -m neurowave.ui.franky.demo."""

from __future__ import annotations

from math import exp
from time import monotonic

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from .reactions import AnalysisFrame, ReactionEvent, ReactionKind
from .widget import FrankyWidget

_CUES = (
    ("Движение век", "blink"),
    ("Левый глаз", "wink-left"),
    ("Правый глаз", "wink-right"),
    ("Улыбка", "smile"),
    ("Ухмылка", "smirk"),
    ("Оскал", "grin"),
    ("Смех", "laugh"),
    ("Возмущение", "annoyed"),
    ("Удивление", "surprise"),
)
_EVENTS = (
    ("Новый трек", ReactionKind.TRACK_STARTED),
    ("Тот же трек", ReactionKind.TRACK_STARTED),
    ("Лайк подтверждён", ReactionKind.LIKED),
    ("Музыкальное открытие", ReactionKind.DISCOVERY),
    ("Шутка показана", ReactionKind.JOKE),
    ("Воспроизведение не восстановилось", ReactionKind.PLAYBACK_FAILED),
)


class FrankyDemo(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("NeuroWave • DJ Franky")
        self.resize(640, 760)
        self._franky = FrankyWidget(self, automatic_reactions=True)
        self._generation = 0
        self._track_key = 0

        self._bpm = QSpinBox()
        self._bpm.setRange(50, 200)
        self._bpm.setValue(108)
        self._bpm.setSuffix(" BPM")
        self._bpm.setAccessibleName("Темп демо-сигнала")
        self._audio_enabled = QCheckBox("Демо-сигнал")
        self._audio_enabled.setToolTip("Синтетический пульс баса и энергии")
        self._audio_enabled.toggled.connect(self._franky.set_playing)
        reduced = QCheckBox("Меньше движения")
        reduced.toggled.connect(self._franky.set_reduced_motion)
        automatic = QCheckBox("Автоэмоции")
        automatic.setChecked(True)
        automatic.toggled.connect(self._franky.set_automatic_reactions)

        controls = QHBoxLayout()
        controls.addWidget(self._audio_enabled)
        controls.addWidget(self._bpm)
        controls.addStretch()
        controls.addWidget(automatic)
        controls.addWidget(reduced)

        self._events = QComboBox()
        self._events.setAccessibleName("Событие плеера")
        self._events.addItems([label for label, _ in _EVENTS])
        dispatch = QPushButton("Подать событие")
        dispatch.clicked.connect(self._send_event)
        event_bar = QHBoxLayout()
        event_bar.addWidget(self._events, 1)
        event_bar.addWidget(dispatch)
        self._reaction_status = QLabel()
        self._reaction_status.setAccessibleName("Результат реакции")
        self._reaction_status.setStyleSheet("font-size: 13px; font-weight: normal;")

        faces = QGridLayout()
        for index, (label, cue) in enumerate(_CUES):
            button = QPushButton(label)
            button.clicked.connect(lambda checked=False, cue=cue: self._franky.express(cue))
            faces.addWidget(button, index // 3, index % 3)
        speak = QPushButton("Речь")
        speak.clicked.connect(lambda: self._franky.speak(2.5))
        faces.addWidget(speak, 3, 0, 1, 2)
        reset = QPushButton("Покой")
        reset.clicked.connect(self._rest)
        faces.addWidget(reset, 3, 2)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("DJ FRANKY"))
        layout.addWidget(self._franky, 1)
        layout.addLayout(controls)
        layout.addLayout(event_bar)
        layout.addWidget(self._reaction_status)
        layout.addLayout(faces)

        self.setStyleSheet("""
            QWidget { background: #101119; color: #eef1f7; font-size: 14px; }
            QLabel { color: #d9e7ff; font-size: 21px; font-weight: bold; }
            QPushButton, QSpinBox { background: #1d2132; border: 1px solid #374464;
                                   border-radius: 7px; padding: 8px 10px; }
            QPushButton:hover, QPushButton:focus { border-color: #67dbea; }
        """)
        self._next_beat = monotonic()
        self._last_beat = -float("inf")
        self._timer = QTimer(self)
        self._timer.setInterval(25)
        self._timer.timeout.connect(self._audio_frame)
        self._audio_enabled.toggled.connect(self._toggle_signal)
        self._audio_enabled.setChecked(True)

    def _rest(self) -> None:
        self._audio_enabled.setChecked(False)
        self._franky.express("neutral")

    def _toggle_signal(self, enabled: bool) -> None:
        if enabled:
            self._next_beat = monotonic()
            self._timer.start()
        else:
            self._timer.stop()

    def _send_event(self) -> None:
        selected = self._events.currentIndex()
        _, kind = _EVENTS[selected]
        track_key = None
        if kind == ReactionKind.TRACK_STARTED:
            if selected == 0:
                self._track_key += 1
            track_key = str(self._track_key)
            self._generation += 1
            self._franky.set_generation(self._generation)
            self._audio_enabled.setChecked(True)
        elif kind == ReactionKind.PLAYBACK_FAILED:
            self._audio_enabled.setChecked(False)
        cue = self._franky.react(ReactionEvent(kind, self._generation, monotonic(), track_key))
        self._reaction_status.setText(f"Реакция · {cue}" if cue else "Событие пропущено")

    def _audio_frame(self) -> None:
        now = monotonic()
        beat = now >= self._next_beat
        if beat:
            self._last_beat = now
            self._next_beat = now + 60 / self._bpm.value()
        pulse = exp(-(now - self._last_beat) / 0.12)
        self._franky.feed_analysis(
            AnalysisFrame(self._generation, now, 0.08 + 0.86 * pulse, 0.19 + 0.63 * pulse, beat)
        )


def main() -> int:
    app = QApplication([])
    demo = FrankyDemo()
    demo.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
