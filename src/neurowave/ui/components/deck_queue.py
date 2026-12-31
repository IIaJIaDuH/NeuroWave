"""Три ближайших трека на панели проигрывателя. Только снимок уже загруженной очереди."""

from collections.abc import Callable

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ...domain import Track
from ..theme import DEEP_SPACE as t
from .cover import CoverService, CoverView
from .elided import ElidedLabel
from .icons import icon
from .keys import lit_frame
from .plate import Plate
from .spectrum import SignalDeck
from .transport import Guarded
from ..viewmodel import PlayerViewModel, UiState


class _QueueKey(QPushButton):
    """Строка ближайшего трека. Первая подсвечена: она заиграет следующей."""

    def __init__(self, *, first: bool) -> None:
        super().__init__()
        self.first = first
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            r = QRectF(self.rect()).adjusted(3, 2, -3, -2)
            hot = self.underMouse() or self.hasFocus()
            wash = QLinearGradient(r.topLeft(), r.topRight())
            wash.setColorAt(0, QColor("#2b360c" if self.first else "#141513"))
            wash.setColorAt(1, QColor("#14180b" if self.first else "#0f100f"))
            p.setPen(QPen(QColor("#66801a" if self.first else "#3a3832"), 1))
            p.setBrush(wash)
            p.drawRoundedRect(r, 5, 5)
            if self.first:
                p.fillRect(QRectF(r.left(), r.top() + 3, 3, r.height() - 6), QColor(t.mint))
            if hot:
                lit_frame(p, r, 5, 0.8 if self.hasFocus() else 0.45)


class DeckQueue(QWidget):
    def __init__(self, vm: PlayerViewModel, guarded: Guarded, covers: CoverService | None):
        super().__init__()
        self.setObjectName("Transparent")
        self.setFixedWidth(312)
        self.vm, self.guarded = vm, guarded
        self.open_queue: Callable[[], None] = lambda: None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(3)
        rack = Plate()
        outer.addWidget(rack, 1)
        layout = QVBoxLayout(rack)
        layout.setContentsMargins(12, 14, 12, 14)
        layout.setSpacing(6)
        head = QHBoxLayout()
        head.setContentsMargins(18, 0, 14, 3)
        head.setSpacing(12)
        glyph = QLabel()
        glyph.setPixmap(icon("playlists", t.ivory, 20).pixmap(20, 20))
        head.addWidget(glyph)
        self.heading = QLabel("Далее")
        self.heading.setStyleSheet("font-size: 20px;")
        head.addWidget(self.heading, 1)
        self.total = QLabel()
        self.total.setObjectName("Legend")
        head.addWidget(self.total)
        self.all_button = QPushButton("Все  ›")
        self.all_button.setAccessibleName("Открыть очередь")
        self.all_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.all_button.setStyleSheet(
            f"QPushButton {{ background: transparent; border: 1px solid transparent; font-size: 15px; padding: 2px 6px; }}"
            f"QPushButton:hover {{ color: {t.mint}; }} QPushButton:focus {{ border-color: {t.mint}; }}"
        )
        self.all_button.clicked.connect(lambda: self.open_queue())
        head.addWidget(self.all_button)
        layout.addLayout(head)
        self.rows = []
        self.slots: list[tuple[int, str]] = []
        self._shown: tuple[int, int, tuple[Track, ...]] | None = None
        for i in range(3):
            key = _QueueKey(first=i == 0)
            key.setMinimumHeight(56)
            key.setMaximumHeight(76)
            key.clicked.connect(lambda _, index=i: self._play(index))
            line = QHBoxLayout(key)
            line.setContentsMargins(9, 5, 12, 5)
            line.setSpacing(11)
            art = CoverView(48, service=covers, radius=3)
            line.addWidget(art)
            labels = QVBoxLayout()
            labels.setSpacing(0)
            labels.addStretch(1)
            title, artist = ElidedLabel(), ElidedLabel()
            title.setStyleSheet("font-size: 16px;")
            artist.setObjectName("Muted")
            for label in (title, artist):
                label.setTextFormat(Qt.TextFormat.PlainText)
                labels.addWidget(label)
            labels.addStretch(1)
            line.addLayout(labels, 1)
            length = QLabel()
            length.setObjectName("Muted")
            line.addWidget(length)
            self.rows.append((key, art, title, artist, length))
            layout.addWidget(key)
            key.hide()
        layout.addStretch()
        self.signal = SignalDeck(vm) if vm is not None else QWidget()
        outer.addWidget(self.signal)

    def _play(self, index: int) -> None:
        if index < len(self.slots):
            pos, key = self.slots[index]
            self.guarded("Играть", lambda: self.vm.play_at(pos, key))

    def refresh(self, snap: UiState, reduced: bool) -> None:
        if isinstance(self.signal, SignalDeck):
            self.signal.update_state(snap)
        try:
            view = self.vm.queue_view()
        except (AttributeError, NotImplementedError):
            self.hide()
            return
        first = max(0, view.position + 1)
        tracks = view.items[first : first + 3]
        signature = (first, len(view.items), tracks)
        if self._shown == signature:
            return
        self._shown = signature
        self.slots = [(first + i, track.key) for i, track in enumerate(tracks)]
        self.heading.setText("Далее" if tracks else "Очередь закончилась")
        self.total.setText(f"ТРЕКОВ {len(view.items) - first}" if tracks else "")
        for i, (key, art, title, artist, length) in enumerate(self.rows):
            key.setVisible(i < len(tracks))
            if i >= len(tracks):
                continue
            track = tracks[i]
            art.show_track(track)
            title.set_full_text(track.title)
            artist.set_full_text(track.artists_line)
            length.setText(track.duration_text)
            key.setAccessibleName(f"Включить {track.title} — {track.artists_line}")
