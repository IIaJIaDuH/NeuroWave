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
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.set_full_text(text)

    def full_text(self) -> str:
        return self._full

    def set_full_text(self, text: str) -> None:
        if self._full == text:
            return
        self._full = text
        self.setToolTip(text)
        self._apply()

    def _apply(self) -> None:
        shown = self._full
        if self._sized and shown:
            shown = QFontMetrics(self.font()).elidedText(shown, Qt.TextElideMode.ElideRight, max(0, self.contentsRect().width()))
        if shown != self.text():
            super().setText(shown)

    def resizeEvent(self, event: Any) -> None:
        self._sized = True
        self._apply()
        super().resizeEvent(event)

    def changeEvent(self, event: Any) -> None:
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.ContentsRectChange):
            self._apply()


class TrackLabel(ElidedLabel):
    """На наведении однократно прокрутить длинное название до конца."""
    def __init__(self,text: str=""):
        super().__init__(text)
        from PySide6.QtCore import QVariantAnimation
        self._slide=QVariantAnimation(self)
        self._slide.setStartValue(0)
        self._slide.valueChanged.connect(self._move)
        self._offset=0

    def _move(self,x):
        self._offset=x
        self.update()

    def enterEvent(self,e):
        super().enterEvent(e)
        distance=self.fontMetrics().horizontalAdvance(self.full_text())-self.width()
        if distance>0 and not self.window().property("reduced"):
            self._slide.setDuration(min(18000,900+distance*24))
            self._slide.setEndValue(distance)
            self._slide.start()

    def leaveEvent(self,e):
        self._slide.stop()
        self._move(0)
        super().leaveEvent(e)

    def hideEvent(self,e):
        self._slide.stop()
        self._offset=0
        super().hideEvent(e)

    def paintEvent(self,e):
        if not self._offset or self.window().property("reduced"):
            super().paintEvent(e)
            return
        from PySide6.QtGui import QPainter
        with QPainter(self) as p:
            box=self.rect().adjusted(-self._offset,0,0,0)
            p.drawText(box,Qt.AlignmentFlag.AlignVCenter|Qt.AlignmentFlag.AlignLeft,self.full_text())
