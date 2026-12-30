"""Список ссылок на исполнителей, альбомы и плейлисты (UI-02 C1)."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any, cast

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QListWidget, QListWidgetItem, QStyle, QStyledItemDelegate, QStyleOptionViewItem

from neurowave.domain import NamedRef

from .cover import placeholder_pixmap, render_cover, COVER_SIZE_SMALL
from ..data.covers import cover_url_for
from .plate import gradient
from ..theme import DEEP_SPACE as t

REF_ROLE = Qt.ItemDataRole.UserRole


class _RefDelegate(QStyledItemDelegate):
    def sizeHint(self, option, index):  # noqa: N802
        if cast("RefList", self.parent()).cards:
            return QSize(176, 194)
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
        view = cast("RefList", self.parent())
        if view.cards:
            service = getattr(view.window(), "_covers", None)
            url = cover_url_for(ref.cover_url, COVER_SIZE_SMALL)
            source = service.peek(url) if service and url else None
            if service and url and source is None:
                service.request(url)
            image = render_cover(source, 150, 3) if source is not None else placeholder_pixmap(150, 3, ref.id)
            painter.drawPixmap(rect.left() + 10, rect.top() + 6, image)
            painter.setPen(QColor(t.ivory))
            painter.drawText(
                rect.adjusted(10, 157, -10, 0),
                Qt.AlignmentFlag.AlignCenter,
                painter.fontMetrics().elidedText(ref.name, Qt.TextElideMode.ElideRight, 150),
            )
            painter.restore()
            return
        painter.fillRect(rect.adjusted(1, 2, -1, -3), gradient(rect.top(), 60, t.steel, t.panel, t.panel, t.black))
        painter.fillRect(
            rect.left(),
            rect.top() + 2,
            4,
            55,
            QColor(t.mint if option.state & QStyle.StateFlag.State_Selected else t.rim),
        )
        tracks = view.mosaics.get(ref.id, ())
        service = getattr(view.window(), "_covers", None)
        for i in range(4):
            track = tracks[i % len(tracks)] if tracks else None
            url = cover_url_for(track.cover_url, COVER_SIZE_SMALL) if track else None
            src = service.peek(url) if service and url else None
            if service and url and not src:
                service.request(url)
            pix = (
                render_cover(src, 20, 1) if src else placeholder_pixmap(20, 1, track.key if track else ref.id + str(i))
            )
            painter.drawPixmap(rect.left() + 10 + i % 2 * 20, rect.top() + 10 + i // 2 * 20, pix)
        x = rect.left() + 60
        width = max(0, rect.right() - x - 10)
        font = painter.font()
        font.setWeight(font.Weight.DemiBold)
        painter.setFont(font)
        painter.setPen(QColor("#F5F1E7"))
        y = rect.top() + (9 if ref.subtitle else 19)
        painter.drawText(
            QRect(x, y, width, 21),
            Qt.AlignmentFlag.AlignVCenter,
            painter.fontMetrics().elidedText(ref.name, Qt.TextElideMode.ElideRight, width),
        )
        if ref.subtitle:
            font.setWeight(font.Weight.Normal)
            font.setPointSizeF(max(8.0, font.pointSizeF() - 1))
            painter.setFont(font)
            painter.setPen(QColor("#ABB0AC"))
            painter.drawText(
                QRect(x, rect.top() + 31, width, 18),
                Qt.AlignmentFlag.AlignVCenter,
                painter.fontMetrics().elidedText(ref.subtitle, Qt.TextElideMode.ElideRight, width),
            )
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
        self.mosaics: dict[str, tuple] = {}
        self.cards = accessible_name in ("Исполнители", "Альбомы")
        if self.cards:
            self.setViewMode(QListWidget.ViewMode.IconMode)
            self.setMovement(QListWidget.Movement.Static)
            self.setResizeMode(QListWidget.ResizeMode.Adjust)
            self.setGridSize(QSize(176, 194))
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
