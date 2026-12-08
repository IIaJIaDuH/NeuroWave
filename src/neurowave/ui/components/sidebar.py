"""Левая панель навигации (#Sidebar): 220 px или свёрнутая 64 px."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QButtonGroup, QFrame, QPushButton, QVBoxLayout, QWidget

from ..navigation import SECTIONS, Section, stage_text

EXPANDED_WIDTH = 220
COLLAPSED_WIDTH = 64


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
        layout.setContentsMargins(8, 12, 8, 12)
        layout.setSpacing(4)
        previous_group = ""
        for item in SECTIONS:
            if previous_group and item.group != previous_group:
                separator = QFrame()
                separator.setFrameShape(QFrame.Shape.HLine)
                separator.setObjectName("Separator")
                separator.setFixedHeight(1)
                layout.addSpacing(8)
                layout.addWidget(separator)
                layout.addSpacing(8)
            previous_group = item.group
            button = QPushButton()
            button.setObjectName("NavButton")
            button.setCheckable(True)
            button.setMinimumHeight(40)
            button.setAccessibleName(item.title)
            button.setToolTip(item.title if self._collapsed else "")
            self._group.addButton(button)
            self.buttons[item.id] = button
            button.toggled.connect(lambda checked, sid=item.id: on_select(sid) if checked else None)
            layout.addWidget(button)
        layout.addStretch(1)
        self.set_collapsed(False)

    @property
    def collapsed(self) -> bool:
        return self._collapsed

    def select(self, section_id: str) -> None:
        self.buttons[section_id].setChecked(True)

    def set_collapsed(self, collapsed: bool) -> None:
        self._collapsed = collapsed
        self.setFixedWidth(COLLAPSED_WIDTH if collapsed else EXPANDED_WIDTH)
        for item in SECTIONS:
            self._label(self.buttons[item.id], item)

    def _label(self, button: QPushButton, item: Section) -> None:
        if self._collapsed:
            button.setText(item.icon)
            button.setToolTip(item.title)
            button.setStyleSheet("text-align: center; padding: 8px 0;")
        else:
            button.setText(f"{item.icon}  {item.title}")
            button.setToolTip("" if item.ready else f"{item.title} — появится {stage_text(item)}")
            button.setStyleSheet("")
