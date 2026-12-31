"""Карточка трека на главной: обложка, название, ход и круглая кнопка."""

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from neurowave.domain import Track

from ..theme import DEEP_SPACE as t
from ..timefmt import mmss
from .cover import CoverView
from .elided import ElidedLabel
from .icons import icon


class _Line(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setFixedHeight(10)
        self.value = 0.0

    def set_value(self, value: float) -> None:
        value = round(value, 3)
        if value != self.value:
            self.value = value
            self.update()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#33332d"))
            w = self.width()
            p.drawRoundedRect(QRectF(1, 3, w - 2, 4), 2, 2)
            if self.value > 0:
                fill = max(4.0, (w - 2) * self.value)
                p.setBrush(QColor(196, 247, 53, 50))
                p.drawRoundedRect(QRectF(0, 1, fill + 2, 8), 4, 4)
                p.setBrush(QColor(t.mint))
                p.drawRoundedRect(QRectF(1, 3, fill, 4), 2, 2)


class TrackCard(QWidget):
    def __init__(self, action: str) -> None:
        super().__init__()
        self.setObjectName("Transparent")
        self.setMinimumHeight(74)
        row = QHBoxLayout(self)
        row.setContentsMargins(9, 7, 10, 7)
        row.setSpacing(11)
        self.cover = CoverView(56, radius=4)
        row.addWidget(self.cover)
        column = QVBoxLayout()
        column.setSpacing(0)
        column.addStretch(1)
        self.title = ElidedLabel()
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.title.setStyleSheet("font-size: 16px;")
        self.artist = ElidedLabel()
        self.artist.setObjectName("Muted")
        self.artist.setTextFormat(Qt.TextFormat.PlainText)
        column.addWidget(self.title)
        column.addWidget(self.artist)
        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.line = _Line()
        foot.addWidget(self.line, 1)
        self.time = QLabel()
        self.time.setObjectName("Muted")
        foot.addWidget(self.time)
        column.addLayout(foot)
        column.addStretch(1)
        row.addLayout(column, 1)
        self.key = QPushButton()
        self.key.setFixedSize(38, 38)
        self.key.setAccessibleName(action)
        self.key.setToolTip(action)
        self.key.setCursor(Qt.CursorShape.PointingHandCursor)
        self.key.setStyleSheet(
            f"QPushButton {{ padding: 0; border-radius: 19px; border: 2px solid {t.mint}; background: #11150a; }}"
            f"QPushButton:hover, QPushButton:focus {{ background: {t.key_highlight}; }}"
            "QPushButton:disabled { border-color: #45423b; background: #0d0d0c; }"
        )
        row.addWidget(self.key)

    def show_track(self, track: Track | None, empty: str, position: int | None, progress: float, tag: str = "") -> None:
        self.cover.show_track(track)
        self.title.set_full_text(track.title if track else empty)
        self.artist.set_full_text(track.artists_line if track else "")
        length = mmss(track.duration_ms) if track and track.duration_ms else ""
        self.time.setText(f"{mmss(position)} / {length}" if position is not None and length else " • ".join(p for p in (tag, length) if p))
        self.line.set_value(progress if position is not None else 0.0)
        self.line.setVisible(track is not None)
        self.key.setEnabled(track is not None)

    def set_playing(self, playing: bool) -> None:
        if self.key.property("playing") != playing:
            self.key.setProperty("playing", playing)
            self.key.setIcon(icon("pause" if playing else "play", t.mint, 18))

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(QPen(QColor("#46433b"), 1))
            p.setBrush(QColor(10, 11, 10, 190))
            p.drawRoundedRect(QRectF(0.5, 0.5, self.width() - 1, self.height() - 1), 6, 6)
