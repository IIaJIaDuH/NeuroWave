"""Главная: hero «Моя волна». Подборки и «Недавно слушали» — в UI-02."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

from ..theme import DEEP_SPACE
from ..viewmodel import PlayerViewModel, UiState
from .scroll import scrollable

Guarded = Callable[[str, Callable[[], Any]], None]
NO_WAVE = "Волна ещё не запущена"


class HomePage:
    def __init__(self, vm: PlayerViewModel, guarded: Guarded) -> None:
        body = QWidget()
        outer = QVBoxLayout(body)
        outer.setContentsMargins(24, 24, 24, 24)
        outer.setSpacing(16)

        self.hero = QWidget()
        self.hero.setObjectName("Hero")
        self.hero.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        hero_layout = QVBoxLayout(self.hero)
        hero_layout.setContentsMargins(32, 32, 32, 32)
        hero_layout.setSpacing(8)
        tagline = QLabel("ТВОЯ ВОЛНА. ТВОЙ БИТ.")
        tagline.setStyleSheet(f"color: {DEEP_SPACE.mint}; font-size: {DEEP_SPACE.font_meta}px; letter-spacing: 2px;")
        title = QLabel("Моя волна")
        title.setStyleSheet(f"font-size: {DEEP_SPACE.font_title + 10}px; font-weight: 600;")
        self.source = QLabel(NO_WAVE)
        self.source.setObjectName("Muted")
        self.source.setWordWrap(True)
        self.wave_button = QPushButton("Волна")
        self.wave_button.setObjectName("PrimaryButton")
        self.wave_button.setMinimumHeight(40)
        self.wave_button.setMaximumWidth(200)
        self.wave_button.setAccessibleName("Запустить волну")
        self.wave_button.clicked.connect(lambda: guarded("Волна", vm.start_wave))
        hero_layout.addWidget(tagline)
        hero_layout.addWidget(title)
        hero_layout.addWidget(self.source)
        row = QHBoxLayout()
        row.addWidget(self.wave_button)
        row.addStretch(1)
        hero_layout.addSpacing(8)
        hero_layout.addLayout(row)
        outer.addWidget(self.hero)
        outer.addStretch(1)
        self.widget: QScrollArea = scrollable(body)

    def update_state(self, snap: UiState) -> None:
        self.source.setText("Источник: " + snap.quality if snap.quality else NO_WAVE)
