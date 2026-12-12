"""Interactive offline QA for Franky v2. No mpv, account or sound server required."""

from __future__ import annotations

import math
import sys
from pathlib import Path
from time import monotonic
from types import SimpleNamespace

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QGridLayout, QLabel, QPushButton, QVBoxLayout, QWidget

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from neurowave.franky.analyzer import Analyzer  # noqa: E402
from neurowave.franky.panel import FrankyPanel  # noqa: E402
import numpy as np  # noqa: E402


class Demo(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("NeuroWave · DJ Franky 2.0")
        self.setStyleSheet("""
            QWidget {background:#0b0f1c;color:#e8eaf4;font:14px sans-serif}
            QLabel#Title {font:bold 22px sans-serif;color:#5ce6da}
            QLabel#Muted {color:#a4adc6;font-size:12px}
            QPushButton {padding:9px;border:1px solid #344060;border-radius:7px;background:#171f35}
            QPushButton:hover {border-color:#5ce6da}
            QPushButton:pressed {background:#403174}
        """)
        self.setMinimumWidth(474)
        self.layout_box = QVBoxLayout(self)
        self.layout_box.setContentsMargins(20, 16, 20, 20)
        title = QLabel("DJ Franky  /  2.0")
        title.setObjectName("Title")
        self.layout_box.addWidget(title)
        self.panel = FrankyPanel(
            None, None, SimpleNamespace(franky_auto=True, franky_audio=True, franky_reduced=False), self
        )
        self.panel.set_side(370)
        self.layout_box.addWidget(self.panel)
        self.engine = self.panel.engine
        self.t0 = monotonic()
        self.track = 0
        self._resume_playing = False
        self.kind = "bass"
        self.analyzer = Analyzer(-1)
        self.history = QLabel()
        self.layout_box.addWidget(self.history)
        grid = QGridLayout()
        self.layout_box.addLayout(grid)
        for i, (text, name) in enumerate(
            (
                ("Бас", "bass"),
                ("Спокойная", "calm"),
                ("Тишина", "silent"),
                ("Пауза / пуск", "toggle"),
                ("Далее", "next"),
                ("Повтор", "repeat"),
                ("♥ Лайк", "liked"),
                ("Открытие", "discovery"),
                ("Шутка", "joke"),
                ("Речь", "speech"),
                ("Перемотка", "seek"),
                ("Сбой", "failed"),
            )
        ):
            b = QPushButton(text)
            grid.addWidget(b, i // 3, i % 3)
            b.clicked.connect(lambda checked=False, cmd=name: self.command(cmd))
        self.timer = QTimer(self)
        self.timer.setInterval(20)
        self.timer.timeout.connect(self.tick)
        self.timer.start()

    def hideEvent(self, event) -> None:
        self._resume_playing = self.engine.playing
        self.timer.stop()
        super().hideEvent(event)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.timer.start()
        if self._resume_playing:
            self._resume_playing = False
            QTimer.singleShot(0, self._resume)

    def _resume(self) -> None:
        if self.isVisible() and not self.isMinimized():
            self.engine.transport("track", monotonic(), f"demo:{self.track}")

    def command(self, cmd: str) -> None:
        e = self.engine
        now = monotonic()
        if cmd in ("bass", "silent", "calm"):
            self.kind = cmd
            if not e.playing:
                e.transport("track", now, f"demo:{self.track}")
        elif cmd == "toggle":
            e.transport("paused" if e.playing else "resumed", now, f"demo:{self.track}")
        elif cmd in ("next", "repeat"):
            self.track += int(cmd == "next")
            e.transport("track", now, f"demo:{self.track}")
            if cmd == "next":
                e.event("next", now, e.generation, now, e.track)
        elif cmd == "speech":
            e.speak(2.2, now)
        elif cmd in ("failed", "seek"):
            e.transport(cmd, now)
        else:
            e.event(cmd, now, e.generation, now, e.track)

    def tick(self) -> None:
        if not self.isVisible():
            return
        now = monotonic()
        e = self.engine
        if e.accepts_audio:
            if self.analyzer.generation != e.generation:
                self.analyzer = Analyzer(e.generation)
            t = now - self.t0 + np.arange(960) / 48000
            if self.kind == "bass":
                x = (
                    0.8 * np.sin(2 * math.pi * 60 * t) * np.exp(-18 * (t % 0.5))
                    + 0.065 * np.sin(2 * math.pi * 440 * t)
                    + 0.11 * np.sin(2 * math.pi * 6200 * t) * np.exp(-34 * (t % 0.25))
                )
            elif self.kind == "calm":
                x = 0.014 * np.sin(2 * math.pi * 432 * t)
            else:
                x = np.zeros_like(t)
            data = (np.column_stack([x, x]) * 32767).astype("<i2").tobytes()
            f = self.analyzer.push(data, now)
            self.panel.feed_analysis(f)
        p = self.panel.pose
        self.history.setText(
            f"{p.state}   /   {p.emotion}     ·     {self.track + 1}     ·     {round(p.power * 100)} %"
        )


if __name__ == "__main__":
    app = QApplication([])
    demo = Demo()
    app.aboutToQuit.connect(demo.panel.shutdown)
    demo.show()
    QTimer.singleShot(1250, lambda: demo.command("bass"))
    sys.exit(app.exec())
