"""Таблица треков: виртуализированная модель, меню, «Играть отсюда» (UI-02 C1)."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any, cast

from PySide6.QtCore import (
    QAbstractTableModel,
    QEvent,
    QModelIndex,
    QPersistentModelIndex,
    QPoint,
    QRect,
    QSize,
    QSortFilterProxyModel,
    Qt,
    QTimer,
)
from PySide6.QtGui import QBrush, QColor, QFont, QHideEvent, QKeyEvent, QMouseEvent, QPainter, QPixmap, QResizeEvent, QShowEvent
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QMenu, QStyle, QStyledItemDelegate, QStyleOptionViewItem, QTableView

from neurowave.domain import Track

from ..data.covers import cover_url_for
from ..data.like_controller import LIKE_TITLE, UNLIKE_TITLE, LikeController
from ..data.likes import LikeStatus, LikeView
from ..theme import DEEP_SPACE
from ..viewmodel import PlayerViewModel
from . import skin
from .cover import COVER_SIZE_SMALL, CoverService, placeholder_pixmap, render_cover
from .icons import icon

Guarded = Callable[[str, Callable[[], Any]], None]

COLUMNS: tuple[str, ...] = ("№", "Название", "Исполнитель", "Альбом", "Длительность", "Источник")
COL_NUMBER, COL_TITLE, COL_ARTIST, COL_ALBUM, COL_DURATION, COL_SOURCE = range(6)
COL_STATUS = 6
STATUS_HEADER = "Статус"
NO_SOURCE = "—"
HEART = "♥"
RETRY_PREFIX = "Повторить: "
LIKE_HINT = "Лайки недоступны в этом режиме"
PLAYLIST_HINT = "Добавление в плейлист пока недоступно"
ARTIST_HINT = "Страница исполнителя появится позже"
ALBUM_HINT = "Страница альбома появится позже"
UNAVAILABLE_HINT = "Трек недоступен у сервиса"
SORT_ROLE = Qt.ItemDataRole.UserRole
COVER_SIDE = 40
COVER_RADIUS = 2
_ACTIVE_ROW = "#1c230b"
COVER_DEBOUNCE_MS = 40  # при быстрой прокрутке запросы идут не на каждый кадр
ICON_CACHE_LIMIT = 600
TRACK_ROLE = Qt.ItemDataRole.UserRole + 1


def status_text(view: LikeView) -> str:
    """Подпись колонки «Статус»: только подтверждённое сервисом или идущая операция."""
    if view.status is LikeStatus.PENDING:
        return "отправляем…"
    if view.status is LikeStatus.FAILED:
        return "ошибка"
    if view.status is LikeStatus.LIKED:
        return "подтверждено"
    if view.status is LikeStatus.NOT_LIKED:
        return "убран"
    return NO_SOURCE


def _cell_text(track: Track, column: int, row: int) -> str:
    if column == COL_NUMBER:
        return str(row + 1)
    if column == COL_TITLE:
        return track.title
    if column == COL_ARTIST:
        return track.artists_line
    if column == COL_ALBUM:
        return track.album or ""
    if column == COL_DURATION:
        return track.duration_text
    return track.provider or NO_SOURCE


class TrackTableModel(QAbstractTableModel):
    """Модель по неизменяемому набору треков; строки создаются по требованию."""

    def __init__(self, parent: Any = None, likes: LikeController | None = None, with_status: bool = False) -> None:
        super().__init__(parent)
        self._tracks: tuple[Track, ...] = ()
        self._likes = likes
        self._with_status = with_status
        self._covers: CoverService | None = None
        self._icons: dict[str, QPixmap] = {}
        self._cover_rows: dict[str, tuple[int, int]] = {}  # адрес → (первая, последняя) строка
        self.current_key: str | None = None
        self.playing = False

    def is_liked(self, track: Track) -> bool | None:
        """Подтверждённый лайк для карточек; None, если лайков у таблицы нет."""
        return bool(self._likes.view(track).liked) if self._likes is not None else None

    def set_covers(self, covers: CoverService | None) -> None:
        """Подключить сервис обложек: ячейки названия получают заглушку, затем картинку."""
        if self._covers is not None:
            self._covers.ready.disconnect(self.on_cover_ready)
        self._covers = covers
        self._icons.clear()
        if covers is not None:
            covers.ready.connect(self.on_cover_ready)
        self._index_covers()
        count = len(self._tracks)
        if count:
            self.dataChanged.emit(
                self.index(0, COL_TITLE), self.index(count - 1, COL_TITLE), [Qt.ItemDataRole.DecorationRole]
            )

    def _index_covers(self) -> None:
        rows: dict[str, tuple[int, int]] = {}
        if self._covers is not None:
            for row, track in enumerate(self._tracks):
                url = cover_url_for(track.cover_url, COVER_SIZE_SMALL)
                if url is not None:
                    first, _last = rows.get(url, (row, row))
                    rows[url] = (first, row)
        self._cover_rows = rows

    def on_cover_ready(self, url: str) -> None:
        """Загрузка адреса закончилась: перерисовать только ячейки с этой обложкой."""
        span = self._cover_rows.get(url)
        self._icons.pop(url, None)
        if span is not None:
            self.dataChanged.emit(
                self.index(span[0], COL_TITLE), self.index(span[1], COL_TITLE), [Qt.ItemDataRole.DecorationRole]
            )

    def _cover_icon(self, track: Track) -> QPixmap | None:
        covers = self._covers
        if covers is None:
            return None
        url = cover_url_for(track.cover_url, COVER_SIZE_SMALL)
        if url is None:
            return placeholder_pixmap(COVER_SIDE, COVER_RADIUS)
        icon = self._icons.get(url)
        if icon is not None:
            return icon
        source = covers.peek(url)
        if source is None:
            return placeholder_pixmap(COVER_SIDE, COVER_RADIUS)
        if len(self._icons) >= ICON_CACHE_LIMIT:
            self._icons.clear()
        icon = render_cover(source, COVER_SIDE, COVER_RADIUS)
        self._icons[url] = icon
        return icon

    def refresh_likes(self) -> None:
        """Лайки изменились: перерисовать ♥, статус и цвет без смены строк."""
        count = len(self._tracks)
        if count:
            self.dataChanged.emit(self.index(0, 0), self.index(count - 1, self.columnCount() - 1))

    def _view(self, track: Track) -> LikeView | None:
        return self._likes.view(track) if self._likes is not None else None

    def set_tracks(self, tracks: Sequence[Track]) -> None:
        self.beginResetModel()
        self._tracks = tuple(tracks)
        self._index_covers()
        self.endResetModel()

    def tracks(self) -> tuple[Track, ...]:
        return self._tracks

    def rowCount(self, parent: QModelIndex | QPersistentModelIndex = QModelIndex()) -> int:  # noqa: B008
        return 0 if parent.isValid() else len(self._tracks)

    def columnCount(self, parent: QModelIndex | QPersistentModelIndex = QModelIndex()) -> int:  # noqa: B008
        if parent.isValid():
            return 0
        return len(COLUMNS) + (1 if self._with_status else 0)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return STATUS_HEADER if section == COL_STATUS else COLUMNS[section]
        if orientation == Qt.Orientation.Horizontal and section == COL_SOURCE and role in (
            Qt.ItemDataRole.ToolTipRole, Qt.ItemDataRole.AccessibleTextRole
        ):
            return "Избранное"
        return None

    def _like_description(self, track: Track) -> str:
        if self._likes is None:
            return LIKE_HINT
        view = self._likes.view(track)
        action = UNLIKE_TITLE if self._likes.next_op(track) == "unlike" else LIKE_TITLE
        allowed, reason = self._likes.can_like(track)
        state = "В избранном" if view.liked else "Не в избранном" if view.liked is False else "Статус неизвестен"
        if view.pending:
            state += "; операция выполняется"
        if view.status is LikeStatus.FAILED and view.message:
            state += f"; {view.message}"
        if not allowed and reason:
            state += f"; {reason}"
        return f"{action}: {track.title}. {state}"

    def _text(self, track: Track, column: int, row: int) -> str:
        view = self._view(track)
        if column == COL_STATUS:
            return status_text(view) if view is not None else NO_SOURCE
        text = _cell_text(track, column, row)
        # ♥ — только по подтверждённому сервисом значению; пока лайк в пути, вид прежний.
        if column == COL_TITLE and view is not None and view.liked is True:
            return f"{HEART} {text}"
        return text

    def data(self, index: QModelIndex | QPersistentModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid() or not 0 <= index.row() < len(self._tracks):
            return None
        track = self._tracks[index.row()]
        column = index.column()
        if role == TRACK_ROLE:
            return track
        if role == Qt.ItemDataRole.BackgroundRole and self.playing and track.key == self.current_key:
            return QBrush(QColor(_ACTIVE_ROW))
        if role == Qt.ItemDataRole.DisplayRole:
            return self._text(track, column, index.row())
        if role == Qt.ItemDataRole.DecorationRole:
            return self._cover_icon(track) if column == COL_TITLE else None
        if column == COL_SOURCE and role in (
            Qt.ItemDataRole.ToolTipRole, Qt.ItemDataRole.AccessibleTextRole, Qt.ItemDataRole.AccessibleDescriptionRole
        ):
            return self._like_description(track)
        if role == Qt.ItemDataRole.ToolTipRole:
            text = self._text(track, column, index.row())
            if column == COL_TITLE and track.provider:
                text += f"\nИсточник: {track.provider}"
            view = self._view(track)
            if view is not None and view.status is LikeStatus.FAILED and view.message:
                text = f"{text}\n{view.message}"
            return text if track.available else f"{text}\n{UNAVAILABLE_HINT}"
        if role == SORT_ROLE:
            if column == COL_NUMBER:
                return index.row()
            if column == COL_DURATION:
                return track.duration_ms if track.duration_ms is not None else -1
            if column == COL_STATUS:
                return self._text(track, column, index.row()).casefold()
            return _cell_text(track, column, index.row()).casefold()
        if role == Qt.ItemDataRole.ForegroundRole:
            view = self._view(track)
            removed = view is not None and view.status is LikeStatus.NOT_LIKED
            if not track.available or removed:
                return QBrush(QColor(DEEP_SPACE.muted))
        if role == Qt.ItemDataRole.TextAlignmentRole and column in (COL_NUMBER, COL_DURATION):
            return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        return None


class _FilterProxy(QSortFilterProxyModel):
    """Локальный фильтр по названию, исполнителю и альбому (без сети)."""

    def __init__(self, parent: Any = None) -> None:
        super().__init__(parent)
        self._needle = ""
        self.setSortRole(SORT_ROLE)
        self.setDynamicSortFilter(True)

    def set_needle(self, text: str) -> None:
        needle = text.strip().casefold()
        if hasattr(self, "beginFilterChange"):  # Qt 6.9+: invalidateFilter объявлен устаревшим
            self.beginFilterChange()
            self._needle = needle
            self.endFilterChange()
        else:
            self._needle = needle
            self.invalidateFilter()

    def filterAcceptsRow(self, source_row: int, source_parent: QModelIndex | QPersistentModelIndex) -> bool:
        if not self._needle:
            return True
        model = self.sourceModel()
        if not isinstance(model, TrackTableModel):
            return True
        track = model.tracks()[source_row]
        haystack = " ".join((track.title, " ".join(track.artists), track.album or "", track.genre or "")).casefold()
        return self._needle in haystack


class _TrackHeader(QHeaderView):
    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self.logicalIndexAt(event.pos()) != COL_SOURCE:
            super().mousePressEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self.logicalIndexAt(event.pos()) != COL_SOURCE:
            super().mouseReleaseEvent(event)

    def paintSection(self, painter: QPainter, rect: QRect, logical_index: int) -> None:  # noqa: N802
        # Draw the actual visible columns. Sorting remains on QHeaderView and
        # the underlying labels stay available to assistive technology.
        painter.save()
        try:
            painter.setClipRect(rect)
            painter.fillRect(rect, QColor(DEEP_SPACE.midnight))
            painter.fillRect(rect.left(), rect.bottom(), rect.width(), 1, QColor(DEEP_SPACE.border))
            font = skin.face(12)
            font.setPixelSize(10)
            font.setBold(True)
            font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.4)
            painter.setFont(font)
            painter.setPen(QColor(DEEP_SPACE.muted))
            sorted_here = self.isSortIndicatorShown() and self.sortIndicatorSection() == logical_index
            box = rect.adjusted(0, 0, -14 if sorted_here else 0, 0)
            if logical_index in (COL_SOURCE, COL_DURATION):
                symbol = "heart" if logical_index == COL_SOURCE else "clock"
                if logical_index == COL_DURATION:
                    box = box.adjusted(0, 0, -14, 0)
                align = Qt.AlignmentFlag.AlignHCenter if logical_index == COL_SOURCE else Qt.AlignmentFlag.AlignRight
                icon(symbol, DEEP_SPACE.muted, 15).paint(painter, box, align | Qt.AlignmentFlag.AlignVCenter)
            elif logical_index == COL_NUMBER:
                painter.drawText(box, Qt.AlignmentFlag.AlignCenter, "№")
            else:
                text = STATUS_HEADER if logical_index == COL_STATUS else COLUMNS[logical_index]
                box = box.adjusted(5 if logical_index == COL_TITLE else 12, 0, -2, 0)
                painter.drawText(box, Qt.AlignmentFlag.AlignVCenter,
                                 painter.fontMetrics().elidedText(text.upper(), Qt.TextElideMode.ElideRight, box.width()))
            if sorted_here:
                arrow = "up" if self.sortIndicatorOrder() == Qt.SortOrder.AscendingOrder else "down"
                icon(arrow, DEEP_SPACE.mint, 14).paint(painter, rect, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        finally:
            painter.restore()


class _RowDelegate(QStyledItemDelegate):
    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex | QPersistentModelIndex) -> None:
        col = index.column()
        opt = self._base(painter, option, index)
        r = option.rect
        painter.save()
        try:
            painter.setClipRect(r)
            font = opt.font
            if col in (COL_NUMBER, COL_DURATION):
                font = skin.face(14)
            painter.setFont(font)
            text = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
            selected = bool(opt.state & QStyle.StateFlag.State_Selected)
            painter.setPen(QColor(DEEP_SPACE.ivory if selected or col == COL_DURATION else DEEP_SPACE.muted))
            if col == COL_NUMBER:
                if index.data(Qt.ItemDataRole.BackgroundRole) is not None:
                    painter.fillRect(r.left(), r.top(), 3, r.height() - 1, QColor(DEEP_SPACE.mint))
                    x = r.center().x() - 6
                    for i, height in enumerate((6, 13, 9, 4)):
                        painter.fillRect(x + 4 * i, r.center().y() - height // 2, 2, height, QColor(DEEP_SPACE.mint))
                else:
                    painter.drawText(r, Qt.AlignmentFlag.AlignCenter, text.zfill(2))
            else:
                box = r.adjusted(12, 0, -13, 0)
                align = Qt.AlignmentFlag.AlignRight if col == COL_DURATION else Qt.AlignmentFlag.AlignLeft
                painter.drawText(box, align | Qt.AlignmentFlag.AlignVCenter,
                                 painter.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, max(0, box.width())))
        finally:
            painter.restore()

    def _base(self, painter: QPainter, option: QStyleOptionViewItem,
              index: QModelIndex | QPersistentModelIndex) -> QStyleOptionViewItem:
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        opt.text = ""
        opt.icon = type(opt.icon)()
        opt.widget.style().drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, opt.widget)
        # QSS item borders can swallow the model brush under Fusion.
        if index.data(Qt.ItemDataRole.BackgroundRole) is not None and not opt.state & QStyle.StateFlag.State_Selected:
            painter.fillRect(option.rect.adjusted(0, 0, 0, -1), QColor(_ACTIVE_ROW))
        return opt


class _HeartDelegate(_RowDelegate):
    def __init__(self, parent: Any) -> None:
        super().__init__(parent)
        self._double_click = False

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex | QPersistentModelIndex) -> None:
        table = cast("TrackTable", self.parent())
        track = index.data(TRACK_ROLE)
        self._base(painter, option, index)
        if isinstance(track, Track) and table.negative_feedback is not None:
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            view = table._likes.view(track) if table._likes else None
            half = option.rect.width() // 2
            for i, glyph in enumerate(("heart-fill" if view and view.liked else "heart", "minus")):
                r = QRect(option.rect.x() + half * i + 3, option.rect.center().y() - 13, half - 6, 27)
                active = bool(i == 0 and view and view.liked)
                painter.setPen(QColor("#dcff7a" if active else "#4b473f"))
                painter.setBrush(QColor("#a8d11c" if active else "#141513"))
                painter.drawRoundedRect(r, 5, 5)
                enabled = table.feedback_enabled if i else view is not None
                color = "#10140a" if active else DEEP_SPACE.ivory if enabled else DEEP_SPACE.disabled
                if i == 0 and view and view.status is LikeStatus.FAILED:
                    glyph, color = "alert", DEEP_SPACE.error
                icon(glyph, color, 16).paint(painter, r, Qt.AlignmentFlag.AlignCenter)
            painter.restore()
            return
        if isinstance(track, Track) and table._likes is not None:
            view = table._likes.view(track)
            if view.status is LikeStatus.FAILED:
                painter.save()
                painter.setPen(QColor(DEEP_SPACE.error))
                painter.drawText(option.rect,Qt.AlignmentFlag.AlignCenter,"⚠")
                painter.restore()
                return
            color = DEEP_SPACE.mint if view.liked else "#868D8C"
            icon("heart-fill" if view.liked else "heart", color, 18).paint(
                painter, option.rect, Qt.AlignmentFlag.AlignCenter
            )

    def helpEvent(self, event, view, option, index):  # noqa: N802
        if getattr(view, "negative_feedback", None) and event.pos().x() > option.rect.center().x():
            from PySide6.QtWidgets import QToolTip
            QToolTip.showText(event.globalPos(), "Не нравится · не рекомендовать и убрать из избранного", view)
            return True
        return super().helpEvent(event, view, option, index)

    def editorEvent(self, event, model, option, index):  # noqa: N802
        table = cast("TrackTable", self.parent())
        track = index.data(TRACK_ROLE)
        if event.type() == QEvent.Type.MouseButtonDblClick and event.button() == Qt.MouseButton.LeftButton:
            self._double_click = True
            return True
        if event.type() == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
            if self._double_click:
                self._double_click = False
                return True
            if table.negative_feedback and event.position().x() > option.rect.center().x():
                if isinstance(track, Track) and table.feedback_enabled:
                    table.negative_feedback(track)
                return True
            if isinstance(track, Track) and table._likes is not None and table._likes.can_like(track)[0]:
                table._likes.toggle(track)
                return True
        return False


class _TrackTitleDelegate(_RowDelegate):
    """Artwork and two lines of metadata, while the model keeps its accessible text."""

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex | QPersistentModelIndex) -> None:
        track = index.data(TRACK_ROLE)
        if not isinstance(track, Track):
            super().paint(painter, option, index)
            return
        table = cast("TrackTable", self.parent())
        self._base(painter, option, index)
        painter.save()
        rect = option.rect
        painter.setClipRect(rect)
        art = index.data(Qt.ItemDataRole.DecorationRole)
        covers = table._covers
        url = cover_url_for(track.cover_url, COVER_SIZE_SMALL)
        if covers is None or url is None or covers.peek(url) is None:
            art = placeholder_pixmap(COVER_SIDE, COVER_RADIUS, track.key)
        painter.drawPixmap(QRect(rect.left() + 4, rect.center().y() - COVER_SIDE // 2, COVER_SIDE, COVER_SIDE), art)
        x = rect.left() + COVER_SIDE + 15
        width = max(0, rect.right() - x - 8)
        active = table._current_key == track.key
        font = painter.font()
        font.setPixelSize(16)
        font.setWeight(font.Weight.Normal)
        painter.setFont(font)
        painter.setPen(QColor(DEEP_SPACE.mint if active else DEEP_SPACE.ivory if track.available else DEEP_SPACE.muted))
        title = track.title
        query=table.property("query")
        if query and query.casefold() in title.casefold():
            painter.setPen(QColor(DEEP_SPACE.mint))
        painter.drawText(QRect(x, rect.center().y() - 19, width, 21), Qt.AlignmentFlag.AlignVCenter,
                         painter.fontMetrics().elidedText(title, Qt.TextElideMode.ElideRight, width))
        font.setPixelSize(13)
        painter.setFont(font)
        painter.setPen(QColor(DEEP_SPACE.muted))
        painter.drawText(QRect(x, rect.center().y() + 1, width, 18), Qt.AlignmentFlag.AlignVCenter,
                         painter.fontMetrics().elidedText(track.artists_line, Qt.TextElideMode.ElideRight, width))
        painter.restore()


class TrackTable(QTableView):
    def __init__(
        self,
        vm: PlayerViewModel,
        guarded: Guarded,
        sortable: bool = False,
        parent: Any = None,
        likes: LikeController | None = None,
        show_status: bool = False,
    ) -> None:
        super().__init__(parent)
        # Обложки запрашиваются для видимых строк; пока сервис не подключён, их нет.
        self._covers: CoverService | None = None
        self._vm = vm
        self._guarded = guarded
        self._likes = likes
        self.negative_feedback: Callable[[Track], None] | None = None
        self.feedback_enabled = False
        self._model = TrackTableModel(self, likes, with_status=show_status)
        self._proxy = _FilterProxy(self)
        self._proxy.setSourceModel(self._model)
        self.setModel(self._proxy)
        self.setObjectName("TrackTable")
        self.setHorizontalHeader(_TrackHeader(Qt.Orientation.Horizontal, self))
        self.setAccessibleName("Список треков")
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.verticalHeader().setVisible(False)
        self.verticalHeader().setDefaultSectionSize(50)
        self.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        header = self.horizontalHeader()
        header.setFixedHeight(27)
        header.setStretchLastSection(False)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setMinimumSectionSize(40)
        for column, width in ((COL_NUMBER, 44), (COL_ARTIST, 160), (COL_ALBUM, 150), (COL_DURATION, 90), (COL_SOURCE, 100)):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Interactive)
            self.setColumnWidth(column, width)
        header.setSectionResizeMode(COL_TITLE, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(COL_ALBUM, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(COL_SOURCE, QHeaderView.ResizeMode.Fixed)
        self.setColumnWidth(COL_SOURCE, 44)
        header.moveSection(header.visualIndex(COL_SOURCE), header.visualIndex(COL_DURATION))
        self.setColumnHidden(COL_ARTIST, True)
        self.setItemDelegate(_RowDelegate(self))
        self.setItemDelegateForColumn(COL_TITLE, _TrackTitleDelegate(self))
        self.setItemDelegateForColumn(COL_SOURCE, _HeartDelegate(self))
        self._current_key: str | None = None
        self._playing = False
        self._current_timer = QTimer(self)
        self._current_timer.setInterval(500)
        self._current_timer.timeout.connect(self._refresh_current)
        if show_status:
            header.setSectionResizeMode(COL_STATUS, QHeaderView.ResizeMode.Interactive)
            self.setColumnWidth(COL_STATUS, 150)
        header.setSectionsClickable(sortable)
        self.setSortingEnabled(sortable)
        if sortable:
            # Исходный порядок сервиса — пока пользователь не выбрал сортировку.
            header.setSortIndicatorShown(True)
            # -1 сохраняет исходный порядок без сортировки тысяч уже упорядоченных строк.
            self.sortByColumn(-1, Qt.SortOrder.AscendingOrder)
            header.setToolTip("Правая кнопка мыши: сортировка по исполнителю или источнику")
            header.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            header.customContextMenuRequested.connect(self._show_sort_menu)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._on_context_menu)
        self.doubleClicked.connect(self._on_double_click)
        self._cover_timer = QTimer(self)
        self._cover_timer.setSingleShot(True)
        self._cover_timer.setInterval(COVER_DEBOUNCE_MS)
        self._cover_timer.timeout.connect(self.request_visible_covers)
        self.verticalScrollBar().valueChanged.connect(self._schedule_covers)
        for signal in (
            self._proxy.modelReset,
            self._proxy.layoutChanged,
            self._proxy.rowsInserted,
            self._proxy.rowsRemoved,
        ):
            signal.connect(self._schedule_covers)
        if likes is not None:
            # Отписка при удалении виджета: лямбда не держит ссылку на сам виджет.
            self.destroyed.connect(likes.on_change(self._model.refresh_likes))

    # --- обложки --------------------------------------------------------
    def is_liked(self, track: Track) -> bool | None:
        """Подтверждённый лайк для карточек; None, если лайков у таблицы нет."""
        return bool(self._likes.view(track).liked) if self._likes is not None else None

    def _refresh_current(self) -> None:
        player = getattr(self._vm, "player", None)
        current = getattr(player, "current_track", None)
        key = getattr(current, "key", None)
        status = getattr(getattr(player, "state", None), "status", None)
        playing = getattr(status, "value", status) == "playing"
        if key != self._current_key or playing != self._playing:
            self._current_key = key
            self._playing = playing
            self._model.current_key = key
            self._model.playing = playing
            self.viewport().update()

    @property
    def has_covers(self) -> bool:
        return self._covers is not None

    def set_covers(self, covers: CoverService | None) -> None:
        self._covers = covers
        self._model.set_covers(covers)
        self.setIconSize(QSize(COVER_SIDE, COVER_SIDE))
        self._schedule_covers()

    def _schedule_covers(self, *_args: Any) -> None:
        if self._covers is not None:
            self._cover_timer.start()

    def request_visible_covers(self) -> None:
        """Запросить обложки строк, видимых сейчас; остальные (до 5000) не трогаются.

        Повторный запрос уже загружаемого или загруженного адреса сервис
        отбрасывает, поэтому прокрутка туда-сюда дублей не создаёт.
        """
        covers = self._covers
        count = self._proxy.rowCount()
        if covers is None or count == 0:
            return
        top = max(self.rowAt(0), 0)
        bottom = self.rowAt(self.viewport().height() - 1)
        bottom = count - 1 if bottom < 0 else min(bottom, count - 1)
        tracks = self._model.tracks()
        for row in range(top, bottom + 1):
            source = self._proxy.mapToSource(self._proxy.index(row, 0)).row()
            url = cover_url_for(tracks[source].cover_url, COVER_SIZE_SMALL)
            if url is not None:
                covers.request(url)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        status_offset = 20 if self._model.columnCount() > COL_STATUS else 0
        self.setColumnWidth(COL_TITLE, max(170, self.viewport().width() // 2 - self.columnWidth(COL_NUMBER) - status_offset))
        self._schedule_covers()

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802
        super().showEvent(event)
        self._refresh_current()
        self._current_timer.start()
        self._schedule_covers()

    def hideEvent(self, event: QHideEvent) -> None:  # noqa: N802
        self._current_timer.stop()
        super().hideEvent(event)

    def sort_menu(self) -> QMenu:
        menu = QMenu(self)
        for label, column in (("Исполнитель", COL_ARTIST), ("Источник", COL_SOURCE)):
            for suffix, order in (("по возрастанию", Qt.SortOrder.AscendingOrder),
                                  ("по убыванию", Qt.SortOrder.DescendingOrder)):
                action = menu.addAction(f"{label}: {suffix}")
                action.triggered.connect(lambda checked=False, c=column, o=order: self.sortByColumn(c, o))
        return menu

    def _show_sort_menu(self, pos: QPoint) -> None:
        self.sort_menu().exec(self.horizontalHeader().viewport().mapToGlobal(pos))

    def _on_double_click(self, index: QModelIndex) -> None:
        if index.column() != COL_SOURCE:
            self.play_row(index.row())

    # --- данные ---------------------------------------------------------
    def set_tracks(self, tracks: Sequence[Track]) -> None:
        if self._likes is not None:
            self._likes.seed(tuple(tracks))
        self._model.set_tracks(tracks)

    def set_filter(self, text: str) -> None:
        self._proxy.set_needle(text)

    def source_count(self) -> int:
        return len(self._model.tracks())

    def displayed_tracks(self) -> tuple[Track, ...]:
        """Треки в том порядке, в котором их видит пользователь (после фильтра и сортировки)."""
        tracks = self._model.tracks()
        rows = (self._proxy.mapToSource(self._proxy.index(row, 0)).row() for row in range(self._proxy.rowCount()))
        return tuple(tracks[row] for row in rows)

    # --- действия -------------------------------------------------------
    def play_group(self, tracks: Sequence[Track]) -> None:
        self._guarded("Играть подборку", lambda:self._vm.play_tracks(tracks,0))

    def play_row(self, row: int) -> None:
        """«Играть отсюда»: вся видимая таблица становится очередью, старт с ``row``."""
        tracks = self.displayed_tracks()
        if not 0 <= row < len(tracks):
            return
        self._guarded("Играть", lambda: self._vm.play_tracks(tracks, row))

    def _play_next(self, track: Track) -> None:
        self._guarded("Играть следующим", lambda: self._vm.play_next(track))

    def _enqueue(self, track: Track) -> None:
        self._guarded("В конец очереди", lambda: self._vm.enqueue([track]))

    def build_menu(self, row: int) -> QMenu:
        """Контекстное меню строки. Недоступные пункты видны, с объяснением."""
        tracks = self.displayed_tracks()
        menu = QMenu(self)
        menu.setToolTipsVisible(True)
        if not 0 <= row < len(tracks):
            return menu
        track = tracks[row]
        menu.addAction("Играть").triggered.connect(lambda: self.play_row(row))
        menu.addAction("Играть следующим").triggered.connect(lambda: self._play_next(track))
        menu.addAction("В конец очереди").triggered.connect(lambda: self._enqueue(track))
        menu.addSeparator()
        self._add_like_action(menu, track)
        for title, hint in (
            ("В плейлист", PLAYLIST_HINT),
            ("Исполнитель", ARTIST_HINT),
            ("Альбом", ALBUM_HINT),
        ):
            action = menu.addAction(title)
            action.setEnabled(False)
            action.setToolTip(hint)
        return menu

    def _add_like_action(self, menu: QMenu, track: Track) -> None:
        likes = self._likes
        if likes is None:
            action = menu.addAction("Лайк")
            action.setEnabled(False)
            action.setToolTip(LIKE_HINT)
            return
        view = likes.view(track)
        title = UNLIKE_TITLE if likes.next_op(track) == "unlike" else LIKE_TITLE
        allowed, reason = likes.can_like(track)
        if view.status is LikeStatus.FAILED:
            title = RETRY_PREFIX + title
        action = menu.addAction(title)
        action.setEnabled(allowed)
        action.setToolTip(view.message if allowed and view.status is LikeStatus.FAILED else reason)
        action.triggered.connect(lambda: likes.toggle(track))

    def selected_track(self) -> Track | None:
        """Трек выбранной строки (после фильтра и сортировки) или ``None``."""
        rows = self.selectionModel().selectedRows()
        tracks = self.displayed_tracks()
        if not rows or not 0 <= rows[0].row() < len(tracks):
            return None
        return tracks[rows[0].row()]

    def _on_context_menu(self, pos: QPoint) -> None:
        index = self.indexAt(pos)
        if not index.isValid():
            return
        self.selectRow(index.row())
        self.build_menu(index.row()).exec(self.viewport().mapToGlobal(pos))

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            index = self.currentIndex()
            if index.isValid():
                self.play_row(index.row())
                return
        super().keyPressEvent(event)
