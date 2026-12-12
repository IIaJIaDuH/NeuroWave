"""Логотип, поиск, выход и настройки."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPaintEvent, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QPushButton, QSizePolicy, QWidget

from ..theme import DEEP_SPACE
from ..viewmodel import UiState
from .elided import ElidedLabel
from .icons import icon

SEARCH_HINT = "Треки, исполнители, альбомы"


class _Glyph(QWidget):
    def __init__(self, name: str, color: str, size: int) -> None:
        super().__init__()
        self._icon = icon(name, color, size)
        self.setFixedSize(size, size)

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        self._icon.paint(painter, self.rect())
        painter.end()


class _Signature(QWidget):
    """Folded NW monogram and a tightly fitted, slanted wordmark."""

    def __init__(self) -> None:
        super().__init__()
        self.setFixedSize(188, 42)
        self.setAccessibleName("NeuroWave")

    def paintEvent(self, event: QPaintEvent) -> None:
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(DEEP_SPACE.mint))
            mark = QPainterPath()
            mark.moveTo(0, 31)
            for x, y in ((7, 11), (13, 11), (17, 23), (21, 11), (27, 11), (30, 21),
                         (34, 11), (40, 11), (32, 31), (27, 31), (24, 20), (20, 31),
                         (14, 31), (10, 20), (6, 31)):
                mark.lineTo(x, y)
            mark.closeSubpath()
            p.drawPath(mark)
            font = QFont("DejaVu Sans")
            font.setWeight(QFont.Weight.Black)
            font.setPixelSize(23)
            font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, -1.4)
            p.setFont(font)
            p.setPen(QColor(DEEP_SPACE.ivory))
            p.translate(47, 29)
            p.shear(-0.17, 0)
            p.drawText(0, 0, "NeuroWave")
        finally:
            p.end()


class _SearchField(QLineEdit):
    """Show the actual shortcut on empty, wide search fields only."""

    def paintEvent(self, event: QPaintEvent) -> None:
        super().paintEvent(event)
        if self.text() or self.hasFocus() or self.width() < 410:
            return
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            box = QRect(self.width() - 63, (self.height() - 20) // 2, 51, 20)
            p.setPen(QPen(QColor("#3B4140")))
            p.drawRoundedRect(box, 3, 3)
            font = QFont("DejaVu Sans Mono")
            font.setPixelSize(11)
            p.setFont(font)
            p.setPen(QColor(DEEP_SPACE.muted))
            p.drawText(box, Qt.AlignmentFlag.AlignCenter, "Ctrl F")
        finally:
            p.end()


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
        layout.setSpacing(18)

        layout.addWidget(_Signature())
        self.search = _SearchField()
        self.search.setObjectName("TopbarSearch")
        self.search.setPlaceholderText(SEARCH_HINT)
        self.search.setToolTip(SEARCH_HINT)
        self.search.setAccessibleName("Поиск")
        self.search.setClearButtonEnabled(True)
        self.search.addAction(icon("search", DEEP_SPACE.muted), QLineEdit.ActionPosition.LeadingPosition)
        if on_search is not None:
            self.search.textChanged.connect(on_search)
        self.search.setFixedHeight(38)
        self.search.setMaximumWidth(525)
        self.search.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        layout.addWidget(self.search, 1)
        layout.addStretch()
        self._quality = QLabel()
        self._quality.setObjectName("SourceQuality")
        self._quality.setTextFormat(Qt.TextFormat.PlainText)
        self._quality.setMaximumWidth(195)
        self._quality.hide()
        layout.addWidget(self._quality)

        output = QWidget()
        output.setObjectName("TopbarOutput")
        output.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        output.setFixedSize(260, 38)
        output_layout = QHBoxLayout(output)
        output_layout.setSpacing(10)
        output_layout.setContentsMargins(16, 0, 0, 0)
        output_layout.addWidget(_Glyph("headphones", DEEP_SPACE.ivory, 21))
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
        self.settings_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.settings_button.clicked.connect(lambda: on_settings())
        layout.addWidget(self.settings_button)
        self._style_header()

    def _style_header(self) -> None:
        t = DEEP_SPACE
        self.setStyleSheet(
            f"""
            #Topbar {{ background: {t.panel}; border-bottom: 1px solid {t.border}; }}
            QLineEdit#TopbarSearch {{
                background: #111415; color: {t.ivory}; placeholder-text-color: {t.muted};
                border: 1px solid #323737; border-top-color: #090B0B; border-bottom-color: #444947;
                border-radius: 4px; padding: 0 10px; font-size: 13px;
            }}
            QLineEdit#TopbarSearch:focus {{ border-color: {t.mint}; }}
            #TopbarOutput {{ background: transparent; border-left: 1px solid #3B4140; }}
            #TopbarOutputName {{ color: {t.ivory}; font-size: 13px; }}
            #SourceQuality {{ color: {t.muted}; font: 12px 'DejaVu Sans Mono'; }}
            #TopbarOutputMode {{
                background: #0F1212; color: {t.mint}; border: 1px solid {t.border}; border-radius: 2px;
                padding: 4px 8px; font: bold 11px "DejaVu Sans Mono"; letter-spacing: 0.6px;
            }}
            QPushButton#TopbarSettings {{
                background: transparent; border: 1px solid #404644; border-radius: 3px; padding: 0;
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
        self._mode.setText("?" if snap.dsp_unknown else mode.upper())
        self._quality.setText(snap.quality)
        self._quality.setToolTip(snap.quality)
        self._quality.setVisible(bool(snap.quality) and self.width() >= 1100)
