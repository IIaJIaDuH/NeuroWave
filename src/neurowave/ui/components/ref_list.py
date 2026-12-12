"""Список ссылок на исполнителей, альбомы и плейлисты (UI-02 C1)."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QListWidget, QListWidgetItem, QStyle, QStyledItemDelegate, QStyleOptionViewItem

from neurowave.domain import NamedRef

from .cover import placeholder_pixmap

REF_ROLE = Qt.ItemDataRole.UserRole


class _RefDelegate(QStyledItemDelegate):
    def sizeHint(self, option, index):  # noqa: N802
        return QSize(super().sizeHint(option, index).width(), 60)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:
        ref = index.data(REF_ROLE)
        if not isinstance(ref, NamedRef):
            super().paint(painter, option, index)
            return
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        opt.text = ""
        opt.widget.style().drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, opt.widget)
        painter.save()
        rect = option.rect
        painter.drawPixmap(rect.left() + 8, rect.center().y() - 20, placeholder_pixmap(40, 6, ref.id))
        x = rect.left() + 60
        width = max(0, rect.right() - x - 10)
        font = painter.font()
        font.setWeight(font.Weight.DemiBold)
        painter.setFont(font)
        painter.setPen(QColor("#F7F7FA"))
        y = rect.top() + (9 if ref.subtitle else 19)
        painter.drawText(QRect(x, y, width, 21), Qt.AlignmentFlag.AlignVCenter,
                         painter.fontMetrics().elidedText(ref.name, Qt.TextElideMode.ElideRight, width))
        if ref.subtitle:
            font.setWeight(font.Weight.Normal)
            font.setPointSizeF(max(8.0, font.pointSizeF() - 1))
            painter.setFont(font)
            painter.setPen(QColor("#A6A6B5"))
            painter.drawText(QRect(x, rect.top() + 31, width, 18), Qt.AlignmentFlag.AlignVCenter,
                             painter.fontMetrics().elidedText(ref.subtitle, Qt.TextElideMode.ElideRight, width))
        painter.restore()


class RefList(QListWidget):
    """Строка — имя и подзаголовок; полный текст в подсказке.

    ``hint`` — общая подсказка, если по элементу нельзя перейти.
    """

    def __init__(
        self,
        on_activate: Callable[[NamedRef], None] | None = None,
        hint: str = "",
        accessible_name: str = "Список",
        parent: Any = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("RefList")
        self.setAccessibleName(accessible_name)
        self.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.setUniformItemSizes(True)
        self.setItemDelegate(_RefDelegate(self))
        self._refs: tuple[NamedRef, ...] = ()
        self._hint = hint
        self._on_activate = on_activate
        self.itemActivated.connect(self._activated)
        self.itemClicked.connect(self._activated)

    def set_refs(self, refs: Sequence[NamedRef]) -> None:
        self.clear()
        self._refs = tuple(refs)
        for ref in self._refs:
            text = ref.name if not ref.subtitle else f"{ref.name}\n{ref.subtitle}"
            item = QListWidgetItem(text)
            item.setData(REF_ROLE, ref)
            tip = text if self._on_activate is not None or not self._hint else f"{text}\n{self._hint}"
            item.setToolTip(tip)
            self.addItem(item)

    def refs(self) -> tuple[NamedRef, ...]:
        return self._refs

    def select_ref(self, ref_id: str) -> bool:
        """Выделить элемент по id без вызова обработчика; ``False``, если его нет."""
        for row, ref in enumerate(self._refs):
            if ref.id == ref_id:
                self.blockSignals(True)
                self.setCurrentRow(row)
                self.blockSignals(False)
                return True
        return False

    def _activated(self, item: QListWidgetItem) -> None:
        ref = item.data(REF_ROLE)
        if self._on_activate is not None and isinstance(ref, NamedRef):
            self._on_activate(ref)
