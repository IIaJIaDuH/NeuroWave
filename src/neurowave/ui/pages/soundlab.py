"""Страница Sound Lab: кнопка открывает прежний диалог (полировка — UI-03)."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtWidgets import QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

from ..theme import DEEP_SPACE
from .scroll import scrollable


def soundlab_page(on_open: Callable[[], None]) -> QScrollArea:
    body = QWidget()
    layout = QVBoxLayout(body)
    layout.setContentsMargins(24, 24, 24, 24)
    layout.setSpacing(8)
    title = QLabel("Sound Lab")
    title.setStyleSheet(f"font-size: {DEEP_SPACE.font_title}px; font-weight: 600;")
    note = QLabel("Эквалайзер и профили звука. Новый вид страницы появится на этапе UI-03.")
    note.setObjectName("Muted")
    note.setWordWrap(True)
    button = QPushButton("Открыть Sound Lab")
    button.setObjectName("PrimaryButton")
    button.setMinimumHeight(40)
    button.setMaximumWidth(240)
    button.clicked.connect(lambda: on_open())
    layout.addWidget(title)
    layout.addWidget(note)
    layout.addSpacing(8)
    layout.addWidget(button)
    layout.addStretch(1)
    return scrollable(body)
