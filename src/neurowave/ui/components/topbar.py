"""Логотип, поиск, выход и настройки."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QPaintEvent, QPainter
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QPushButton, QSizePolicy, QWidget

from ..theme import DEEP_SPACE
from ..viewmodel import UiState
from .elided import ElidedLabel
from .icons import icon

SEARCH_HINT = "Поиск треков, исполнителей, альбомов"


class _Glyph(QWidget):
    def __init__(self, name: str, color: str, size: int) -> None:
        super().__init__()
        self._icon = icon(name, color, size)
        self.setFixedSize(size, size)

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        self._icon.paint(painter, self.rect())
        painter.end()


class Topbar(QWidget):
    HEIGHT = 64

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
        layout.setContentsMargins(19, 8, 18, 8)
        layout.setSpacing(16)

        brand = QWidget()
        brand.setFixedWidth(185)
        brand.setStyleSheet("background: transparent;")
        brand_layout = QHBoxLayout(brand)
        brand_layout.setContentsMargins(0, 0, 0, 0)
        brand_layout.setSpacing(8)
        brand_layout.addWidget(_Glyph("brand", DEEP_SPACE.mint, 30))
        wordmark = QLabel("NeuroWave")
        wordmark.setObjectName("Wordmark")
        brand_layout.addWidget(wordmark)
        brand_layout.addStretch()
        layout.addWidget(brand)

        self.search = QLineEdit()
        self.search.setObjectName("TopbarSearch")
        self.search.setPlaceholderText(SEARCH_HINT)
        self.search.setToolTip(SEARCH_HINT)
        self.search.setAccessibleName("Поиск")
        self.search.setClearButtonEnabled(True)
        self.search.addAction(icon("search", DEEP_SPACE.muted), QLineEdit.ActionPosition.LeadingPosition)
        if on_search is not None:
            self.search.textChanged.connect(on_search)
        self.search.setFixedHeight(38)
        self.search.setMaximumWidth(510)
        self.search.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        layout.addWidget(self.search, 1)
        layout.addStretch()

        output = QWidget()
        output.setObjectName("TopbarOutput")
        output.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        output.setFixedSize(228, 38)
        output_layout = QHBoxLayout(output)
        output_layout.setSpacing(8)
        output_layout.setContentsMargins(10, 0, 8, 0)
        output_layout.addWidget(_Glyph("headphones", DEEP_SPACE.muted, 18))
        self.output_label = ElidedLabel("")
        self.output_label.setObjectName("TopbarOutputName")
        self.output_label.setAccessibleName("Аудиовыход")
        output_layout.addWidget(self.output_label, 1)
        self._mode = QLabel()
        self._mode.setObjectName("TopbarOutputMode")
        output_layout.addWidget(self._mode, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(output)

        self.settings_button = QPushButton()
        self.settings_button.setIcon(icon("settings", DEEP_SPACE.ivory))
        self.settings_button.setIconSize(QSize(20, 20))
        self.settings_button.setAccessibleName("Настройки")
        self.settings_button.setToolTip("Настройки")
        self.settings_button.setObjectName("TopbarSettings")
        self.settings_button.setFixedSize(38, 38)
        self.settings_button.clicked.connect(lambda: on_settings())
        layout.addWidget(self.settings_button)
        self._style_header()

    def _style_header(self) -> None:
        t = DEEP_SPACE
        self.setStyleSheet(
            f"""
            #Topbar {{ background: {t.panel}; border-bottom: 1px solid {t.border}; }}
            #Wordmark {{ color: {t.ivory}; font-size: 21px; font-weight: 800; }}
            QLineEdit#TopbarSearch {{
                background: {t.midnight}; color: {t.ivory}; placeholder-text-color: {t.muted};
                border: 1px solid {t.border}; border-radius: 9px; padding: 0 10px; font-size: 13px;
            }}
            QLineEdit#TopbarSearch:focus {{ border-color: #626574; }}
            #TopbarOutput {{ background: {t.midnight}; border: 1px solid {t.border}; border-radius: 9px; }}
            #TopbarOutputName {{ color: {t.ivory}; font-size: 12px; }}
            #TopbarOutputMode {{
                background: {t.hover}; color: {t.muted}; border-radius: 5px;
                padding: 3px 6px; font-size: 11px; font-weight: 600;
            }}
            QPushButton#TopbarSettings {{
                background: {t.midnight}; border: 1px solid {t.border}; border-radius: 9px; padding: 0;
            }}
            QPushButton#TopbarSettings:hover {{ background: {t.hover}; }}
            QPushButton#TopbarSettings:focus {{ border-color: {t.mint}; }}
            """
        )

    def update_state(self, snap: UiState) -> None:
        mode = "Pure" if snap.profile_mode == "pure" else "Enhanced"
        original = snap.output_name
        system_output = snap.output_id == "auto" and original.casefold() in {
            "auto",
            "autoselect device",
            "autoselect device · auto",
        }
        self.output_label.set_full_text("Системный выход" if system_output else original)
        self.output_label.setToolTip(original)
        self._mode.setText(mode)
