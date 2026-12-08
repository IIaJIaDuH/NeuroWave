"""Верхняя панель (#Topbar): знак, поиск, выход и режим, настройки."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QPushButton, QSizePolicy, QWidget

from ..theme import DEEP_SPACE
from ..viewmodel import UiState
from .elided import ElidedLabel

SEARCH_HINT = "Поиск треков, исполнителей, альбомов"


class Topbar(QWidget):
    HEIGHT = 56

    def __init__(
        self,
        on_settings: Callable[[], None],
        on_search: Callable[[str], None] | None = None,
    ) -> None:
        super().__init__()
        self.setObjectName("Topbar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedHeight(self.HEIGHT)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 8, 16, 8)
        layout.setSpacing(16)

        brand = QLabel("NEYROWAVE")
        brand.setStyleSheet(f"color: {DEEP_SPACE.mint}; font-weight: bold; letter-spacing: 2px;")
        brand.setAccessibleName("NeuroWave")
        layout.addWidget(brand)

        self.search = QLineEdit()
        self.search.setPlaceholderText(SEARCH_HINT)
        self.search.setToolTip(SEARCH_HINT)
        self.search.setAccessibleName("Поиск")
        self.search.setClearButtonEnabled(True)
        if on_search is not None:
            self.search.textChanged.connect(on_search)
        self.search.setMaximumWidth(420)
        self.search.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        layout.addWidget(self.search, 1)
        layout.addStretch(1)

        self.output_label = ElidedLabel("")
        self.output_label.setObjectName("Muted")
        # Фиксированная ширина: при политике Ignored распорки сжимали подпись
        # до нуля, а длинное имя выхода обрезается многоточием (U-01).
        self.output_label.setFixedWidth(220)
        # Политика Ignored из ElidedLabel заставляла раскладку отводить ~0 px,
        # и подпись наезжала на кнопку настроек.
        self.output_label.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        self.output_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self.output_label)

        self.settings_button = QPushButton("⚙")
        self.settings_button.setAccessibleName("Настройки")
        self.settings_button.setToolTip("Настройки")
        self.settings_button.setObjectName("IconButton")
        self.settings_button.setFixedSize(36, 36)
        self.settings_button.clicked.connect(lambda: on_settings())
        layout.addWidget(self.settings_button)

    def update_state(self, snap: UiState) -> None:
        mode = "Pure" if snap.profile_mode == "pure" else "Enhanced"
        self.output_label.set_full_text(f"{snap.output_name} · {mode}")
