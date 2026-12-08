"""Честная заглушка для разделов, которых ещё нет."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QScrollArea, QVBoxLayout, QWidget

from ..navigation import Section, stage_text
from ..theme import DEEP_SPACE
from .scroll import scrollable


def placeholder_page(item: Section, extra: QWidget | None = None) -> QScrollArea:
    """Заглушка раздела; ``extra`` — уже работающая настройка, которой пока негде жить."""
    body = QWidget()
    layout = QVBoxLayout(body)
    layout.setContentsMargins(24, 24, 24, 24)
    layout.setSpacing(8)
    title = QLabel(item.title)
    title.setStyleSheet(f"font-size: {DEEP_SPACE.font_title}px; font-weight: 600;")
    note = QLabel(f"Раздел появится {stage_text(item)}")
    note.setObjectName("Muted")
    note.setWordWrap(True)
    note.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
    layout.addWidget(title)
    layout.addWidget(note)
    if extra is not None:
        layout.addWidget(extra)
    layout.addStretch(1)
    return scrollable(body)
