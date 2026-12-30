"""Честная заглушка для разделов, которых ещё нет."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QScrollArea, QVBoxLayout, QWidget

from ..navigation import Section
from ..theme import DEEP_SPACE
from .scroll import scrollable


def placeholder_page(item: Section, extra: QWidget | None = None) -> QScrollArea:
    """Заглушка раздела; ``extra`` — уже работающая настройка, которой пока негде жить."""
    body = QWidget()
    layout = QVBoxLayout(body)
    layout.setContentsMargins(32, 32, 32, 32)
    layout.setSpacing(12)
    kicker = QLabel("NEUROWAVE  ·  СКОРО")
    kicker.setStyleSheet(f"color: {DEEP_SPACE.mint}; font-size: 11px; font-weight: 700; letter-spacing: 1px;")
    layout.addWidget(kicker)
    title = QLabel(item.title)
    title.setStyleSheet("font-size: 30px; font-weight: 700;")
    note = QLabel("Отсек закрыт. Здесь скоро появятся новые возможности.")
    note.setObjectName("Muted")
    note.setWordWrap(True)
    note.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
    layout.addWidget(title)
    layout.addWidget(note)
    if extra is not None:
        layout.addWidget(extra)
    layout.addStretch(1)
    return scrollable(body)
