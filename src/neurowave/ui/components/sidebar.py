"""Боковая навигация NeuroWave."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPaintEvent, QPainter, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QPushButton,
    QStyle,
    QStyleOptionButton,
    QStylePainter,
    QVBoxLayout,
    QWidget,
)

from ..navigation import SECTIONS
from ..theme import DEEP_SPACE
from .icons import icon

EXPANDED_WIDTH = 220
COLLAPSED_WIDTH = 64
ICON_SIZE = 20
PORTRAIT_SIZE = 24
_PENDING_COLOR = "#858695"

_NAV_ICONS = {"favorites": "heart"}
_FRANKY_PORTRAIT = Path(__file__).parents[2] / "franky" / "art" / "Franky_v2.png"


def _portrait() -> QIcon:
    source = QPixmap(str(_FRANKY_PORTRAIT))
    if source.isNull():
        return icon("headphones", DEEP_SPACE.muted, PORTRAIT_SIZE)
    face = source.copy(320, 120, 740, 740)
    result = QIcon()
    for density in (1, 2, 3):
        side = PORTRAIT_SIZE * density
        circle = QPixmap(side, side)
        circle.fill(Qt.GlobalColor.transparent)
        bounds = QRectF(0, 0, side, side)
        thumbnail = face.scaled(
            side, side, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation
        )
        painter = QPainter(circle)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(Qt.GlobalColor.white)
        painter.drawEllipse(bounds)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
        painter.drawPixmap(0, 0, thumbnail)
        painter.end()
        circle.setDevicePixelRatio(density)
        result.addPixmap(circle)
    return result


class _NavigationButton(QPushButton):
    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QStylePainter(self)
        option = QStyleOptionButton()
        self.initStyleOption(option)
        option.icon = QIcon()
        option.text = ""
        painter.drawControl(QStyle.ControlElement.CE_PushButton, option)

        title = self.text()
        size = self.iconSize().width()
        # Text and icons share a column in expanded mode, including Franky's larger portrait.
        left = 12 + (PORTRAIT_SIZE - size) // 2 if title else (self.width() - size) // 2
        self.icon().paint(painter, QRect(left, (self.height() - size) // 2, size, size))
        tones = DEEP_SPACE
        ink = tones.mint if self.isChecked() else _PENDING_COLOR if self.property("pending") else tones.muted
        painter.setPen(QColor(ink))
        if title:
            text_left = 12 + PORTRAIT_SIZE + 9
            painter.drawText(
                QRect(text_left, 0, self.width() - text_left, self.height()), Qt.AlignmentFlag.AlignVCenter, title
            )
        if self.isChecked():
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(tones.mint))
            painter.drawRoundedRect(QRectF(1, 6, 3, self.height() - 12), 1.5, 1.5)
        painter.end()


class Sidebar(QWidget):
    def __init__(self, on_select: Callable[[str], None]) -> None:
        super().__init__()
        self.setObjectName("Sidebar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._collapsed = False
        self.buttons: dict[str, QPushButton] = {}
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 6)
        layout.setSpacing(2)
        previous_group = ""
        for item in SECTIONS:
            if previous_group and item.group != previous_group:
                separator = QFrame()
                separator.setObjectName("SidebarDivider")
                separator.setFixedHeight(1)
                layout.addSpacing(5)
                layout.addWidget(separator)
                layout.addSpacing(5)
            previous_group = item.group
            button = _NavigationButton()
            button.setObjectName("NavButton")
            button.setProperty("pending", not item.ready)
            button.setCheckable(True)
            button.setMinimumHeight(29)
            button.setMaximumHeight(46)
            size = PORTRAIT_SIZE if item.id == "franky" else ICON_SIZE
            button.setIconSize(QSize(size, size))
            button.setAccessibleName(item.title)
            if item.id == "franky":
                regular = selected = _portrait()
            else:
                glyph = _NAV_ICONS.get(item.id, item.id)
                regular = icon(glyph, DEEP_SPACE.muted if item.ready else _PENDING_COLOR)
                selected = icon(glyph, DEEP_SPACE.mint)
            button.setIcon(regular)
            button.toggled.connect(lambda checked, b=button, a=regular, s=selected: b.setIcon(s if checked else a))
            button.toggled.connect(lambda checked, sid=item.id: on_select(sid) if checked else None)
            self._group.addButton(button)
            self.buttons[item.id] = button
            layout.addWidget(button, 1)
        layout.addStretch(1)
        self.set_collapsed(False)
        self._style_navigation()

    @property
    def collapsed(self) -> bool:
        return self._collapsed

    def select(self, section_id: str) -> None:
        self.buttons[section_id].setChecked(True)

    def set_collapsed(self, collapsed: bool) -> None:
        self._collapsed = collapsed
        self.setFixedWidth(COLLAPSED_WIDTH if collapsed else EXPANDED_WIDTH)
        for item in SECTIONS:
            button = self.buttons[item.id]
            button.setText("" if collapsed else item.title)
            button.setToolTip(item.title if collapsed or not item.ready else "")

    def _style_navigation(self) -> None:
        t = DEEP_SPACE
        self.setStyleSheet(
            f"""
            #Sidebar {{ background: {t.panel}; border-right: 1px solid {t.border}; }}
            #SidebarDivider {{ background: {t.border}; }}
            QPushButton#NavButton {{
                background: transparent; color: {t.muted}; border: 1px solid transparent;
                border-radius: 7px; font-size: 13px; padding: 0;
            }}
            QPushButton#NavButton:hover {{ background: {t.hover}; }}
            QPushButton#NavButton:checked {{
                background: #252C1D; border-color: #39442B; color: {t.mint}; font-weight: 600;
            }}
            QPushButton#NavButton:focus {{ border-color: {t.mint}; }}
            """
        )
