"""Три ближайших трека на панели проигрывателя. Только снимок уже загруженной очереди."""

from PySide6.QtCore import Qt
from ...domain import Track
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout
from .cover import CoverService, CoverView
from .elided import ElidedLabel
from .meter import Meter
from .plate import Plate
from .transport import Guarded
from ..viewmodel import PlayerViewModel, UiState


class DeckQueue(Plate):
    def __init__(self, vm: PlayerViewModel, guarded: Guarded, covers: CoverService | None):
        super().__init__()
        self.setFixedWidth(302)
        self.vm, self.guarded = vm, guarded
        layout = QVBoxLayout(self)
        layout.setContentsMargins(17, 14, 17, 14)
        layout.setSpacing(5)
        self.heading = QLabel("Далее")
        self.heading.setStyleSheet("font-size: 17px; font-weight: bold; padding-left:8px;")
        layout.addWidget(self.heading)
        self.rows = []
        self.slots: list[tuple[int, str]] = []
        self._shown: tuple[int, int, tuple[Track, ...]] | None = None
        for i in range(3):
            key = QPushButton()
            key.setMinimumHeight(56)
            key.setCursor(Qt.CursorShape.PointingHandCursor)
            key.setStyleSheet("""
                QPushButton { background: #101011; border:1px solid #373532; border-radius:4px; }
                QPushButton:hover, QPushButton:focus { border-color:#bfd929; background:#1c210d; }
            """)
            key.clicked.connect(lambda _, index=i: self._play(index))
            line = QHBoxLayout(key)
            line.setContentsMargins(6, 4, 6, 4)
            art = CoverView(44, service=covers, radius=3)
            line.addWidget(art)
            labels = QVBoxLayout()
            labels.setSpacing(1)
            title, artist = ElidedLabel(), ElidedLabel()
            artist.setObjectName("Muted")
            for label in (title, artist):
                label.setTextFormat(Qt.TextFormat.PlainText)
                labels.addWidget(label)
            line.addLayout(labels, 1)
            length = QLabel()
            length.setObjectName("Muted")
            line.addWidget(length)
            self.rows.append((key, art, title, artist, length))
            layout.addWidget(key)
            key.hide()
        layout.addStretch()
        self.meter = Meter("ГРОМКОСТЬ  %")
        self.meter.setFixedSize(222, 106)
        layout.addWidget(self.meter, 0, Qt.AlignmentFlag.AlignCenter)

    def _play(self, index: int) -> None:
        if index < len(self.slots):
            pos, key = self.slots[index]
            self.guarded("Играть", lambda: self.vm.play_at(pos, key))

    def refresh(self, snap: UiState, reduced: bool) -> None:
        self.meter.set_level(snap.applied_volume / 100, reduced)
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
        self.heading.setText(f"Далее   ·   {len(view.items) - first}" if tracks else "Очередь закончилась")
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
