"""Боковая навигация NeuroWave."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPaintEvent, QPainter, QPainterPath, QPen, QPixmap, QResizeEvent
from PySide6.QtWidgets import (
    QButtonGroup,
    QLabel,
    QPushButton,
    QVBoxLayout,
)

from ..navigation import SECTIONS
from ..theme import DEEP_SPACE
from .icons import icon
from .plate import Plate, grain, lamp

EXPANDED_WIDTH = 224
COLLAPSED_WIDTH = 64
ICON_SIZE = 22
PORTRAIT_SIZE = 24
_PENDING_COLOR = "#858C89"
_GROUP_TITLES = {"home": "ОБЗОР", "library": "КОЛЛЕКЦИЯ", "soundlab": "СТУДИЯ"}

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
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            c = DEEP_SPACE
            w, h = self.width(), self.height()
            title = self.text()
            selected = self.isChecked()
            cap = QPainterPath()
            cap.addRoundedRect(QRectF(1, 1, w-2, h-2), 5, 5)
            if selected:
                from PySide6.QtGui import QLinearGradient
                glow = QLinearGradient(0,0,w,0)
                for at, color in [(0,"#9eb900"),(.08,"#556304"),(.42,"#2b3308"),(.92,"#1c2108"),(1,"#53620b")]:
                    glow.setColorAt(at,QColor(color))
                p.fillPath(cap, glow)
                p.setPen(QPen(QColor("#819323"),1))
                p.drawPath(cap)
                p.drawTiledPixmap(self.rect(), grain())
                p.fillRect(2,4,4,h-8,QColor(c.mint))
                p.fillRect(10,2,w-20,1,QColor("#569ec915"))
                if title:
                    lamp(p,w-16,h/2,15)
            elif self.underMouse() or self.isDown():
                p.fillPath(cap, QColor(c.hover if not self.isDown() else c.border))
            if self.hasFocus():
                p.setPen(QPen(QColor(c.mint), 1.5))
                p.drawPath(cap)
            size = self.iconSize().width()
            left = 12 + (PORTRAIT_SIZE - size) // 2 if title else (w - size) // 2
            self.icon().paint(p, QRect(left, (h - size) // 2, size, size))
            if title:
                color = c.mint if selected else _PENDING_COLOR if self.property("pending") else c.ivory
                p.setPen(QColor(color))
                font = self.font()
                font.setBold(selected)
                p.setFont(font)
                p.drawText(QRect(46, 0, w - 61, h), Qt.AlignmentFlag.AlignVCenter, title)
        finally:
            p.end()


class Sidebar(Plate):
    def __init__(self, on_select: Callable[[str], None]) -> None:
        super().__init__()
        self.setObjectName("Sidebar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._collapsed = False
        self.buttons: dict[str, QPushButton] = {}
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 17, 8, 17)
        layout.setSpacing(2)
        self._labels: list[QLabel] = []
        for item in SECTIONS:
            if item.id in _GROUP_TITLES:
                group = QLabel(_GROUP_TITLES[item.id])
                group.setObjectName("BankLabel")
                group.setFixedHeight(24)
                group.setContentsMargins(12, 6, 0, 0)
                group.setVisible(False)
                self._labels.append(group)
                layout.addWidget(group)
            button = _NavigationButton()
            button.setObjectName("NavButton")
            button.setProperty("pending", not item.ready)
            button.setCheckable(True)
            button.setMinimumHeight(26)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setMaximumHeight(49)
            size = PORTRAIT_SIZE if item.id == "franky" else ICON_SIZE
            button.setIconSize(QSize(size, size))
            button.setAccessibleName(item.title)
            if item.id == "franky":
                regular = selected = _portrait()
            else:
                glyph = _NAV_ICONS.get(item.id, item.id)
                regular = icon(glyph, "#B3BAB8" if item.ready else _PENDING_COLOR)
                selected = icon(glyph, DEEP_SPACE.mint)
            button.setIcon(regular)
            button.toggled.connect(lambda checked, b=button, a=regular, s=selected: b.setIcon(s if checked else a))
            button.toggled.connect(lambda checked, sid=item.id: on_select(sid) if checked else None)
            self._group.addButton(button)
            self.buttons[item.id] = button
            layout.addWidget(button, 1)
            button.setVisible(item.ready)
        layout.addStretch(0)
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
        self._fit_groups()
        for item in SECTIONS:
            button = self.buttons[item.id]
            button.setText("" if collapsed else item.title)
            button.setToolTip(item.title if collapsed or not item.ready else "")

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._fit_groups()

    def _fit_groups(self) -> None:
        show = not self._collapsed and self.height() >= 542
        for label in self._labels:
            label.setVisible(show)

    def _style_navigation(self) -> None:
        t = DEEP_SPACE
        self.setStyleSheet(
            f"""
            #Sidebar {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #1d1e21,stop:0.97 #151618,stop:1 #101113); border-right: 1px solid {t.border}; }}
            QLabel#BankLabel {{ color: #929C97; font-size: 10px; font-weight: 700; letter-spacing: 1.8px; }}
            QPushButton#NavButton {{
                background: transparent; color: {t.ivory}; border: none; font-size: 15px; padding: 0;
            }}
            """
        )
