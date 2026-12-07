"""Подпись с многоточием: длинный текст не расширяет окно (гейт U-01)."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import QLabel, QSizePolicy


class ElidedLabel(QLabel):
    """``QLabel``, обрезающий текст многоточием по своей ширине.

    ``text()`` возвращает показанный (возможно обрезанный) текст, полный текст
    лежит в tooltip и в :meth:`full_text`. Пока виджет не получил размер
    (окно не показано), текст не обрезается.
    """

    def __init__(self, text: str = "", parent: Any = None) -> None:
        super().__init__("", parent)
        self._full = ""
        self._sized = False
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.set_full_text(text)

    def full_text(self) -> str:
        return self._full

    def set_full_text(self, text: str) -> None:
        self._full = text
        self.setToolTip(text)
        self._apply()

    def _apply(self) -> None:
        shown = self._full
        if self._sized and shown:
            shown = QFontMetrics(self.font()).elidedText(shown, Qt.TextElideMode.ElideRight, max(0, self.width()))
        if shown != self.text():
            super().setText(shown)

    def resizeEvent(self, event: Any) -> None:
        self._sized = True
        self._apply()
        super().resizeEvent(event)

    def changeEvent(self, event: Any) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange:
            self._apply()
