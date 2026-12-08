"""Список ссылок на исполнителей, альбомы и плейлисты (UI-02 C1)."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QListWidget, QListWidgetItem

from neurowave.domain import NamedRef

REF_ROLE = Qt.ItemDataRole.UserRole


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
