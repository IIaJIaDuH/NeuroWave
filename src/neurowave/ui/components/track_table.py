"""Таблица треков: виртуализированная модель, меню, «Играть отсюда» (UI-02 C1)."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from PySide6.QtCore import (
    QAbstractTableModel,
    QModelIndex,
    QPersistentModelIndex,
    QPoint,
    QSortFilterProxyModel,
    Qt,
)
from PySide6.QtGui import QBrush, QColor, QKeyEvent
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QMenu, QTableView

from neurowave.domain import Track

from ..theme import DEEP_SPACE
from ..viewmodel import PlayerViewModel

Guarded = Callable[[str, Callable[[], Any]], None]

COLUMNS: tuple[str, ...] = ("№", "Название", "Исполнитель", "Альбом", "Длительность", "Источник")
COL_NUMBER, COL_TITLE, COL_ARTIST, COL_ALBUM, COL_DURATION, COL_SOURCE = range(6)
NO_SOURCE = "—"
LIKE_HINT = "Лайки с подтверждением появятся в UI-02c"
PLAYLIST_HINT = "Добавление в плейлист появится в UI-02c"
ARTIST_HINT = "Страница исполнителя появится позже"
ALBUM_HINT = "Страница альбома появится позже"
UNAVAILABLE_HINT = "Трек недоступен у сервиса"
SORT_ROLE = Qt.ItemDataRole.UserRole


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

    def __init__(self, parent: Any = None) -> None:
        super().__init__(parent)
        self._tracks: tuple[Track, ...] = ()

    def set_tracks(self, tracks: Sequence[Track]) -> None:
        self.beginResetModel()
        self._tracks = tuple(tracks)
        self.endResetModel()

    def tracks(self) -> tuple[Track, ...]:
        return self._tracks

    def rowCount(self, parent: QModelIndex | QPersistentModelIndex = QModelIndex()) -> int:  # noqa: B008
        return 0 if parent.isValid() else len(self._tracks)

    def columnCount(self, parent: QModelIndex | QPersistentModelIndex = QModelIndex()) -> int:  # noqa: B008
        return 0 if parent.isValid() else len(COLUMNS)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return COLUMNS[section]
        return None

    def data(self, index: QModelIndex | QPersistentModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid() or not 0 <= index.row() < len(self._tracks):
            return None
        track = self._tracks[index.row()]
        column = index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            return _cell_text(track, column, index.row())
        if role == Qt.ItemDataRole.ToolTipRole:
            text = _cell_text(track, column, index.row())
            return text if track.available else f"{text}\n{UNAVAILABLE_HINT}"
        if role == SORT_ROLE:
            if column == COL_NUMBER:
                return index.row()
            if column == COL_DURATION:
                return track.duration_ms if track.duration_ms is not None else -1
            return _cell_text(track, column, index.row()).casefold()
        if role == Qt.ItemDataRole.ForegroundRole and not track.available:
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
        haystack = " ".join((track.title, " ".join(track.artists), track.album or "")).casefold()
        return self._needle in haystack


class TrackTable(QTableView):
    def __init__(self, vm: PlayerViewModel, guarded: Guarded, sortable: bool = False, parent: Any = None) -> None:
        super().__init__(parent)
        self._vm = vm
        self._guarded = guarded
        self._model = TrackTableModel(self)
        self._proxy = _FilterProxy(self)
        self._proxy.setSourceModel(self._model)
        self.setModel(self._proxy)
        self.setObjectName("TrackTable")
        self.setAccessibleName("Список треков")
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.verticalHeader().setVisible(False)
        self.verticalHeader().setDefaultSectionSize(36)
        self.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        header = self.horizontalHeader()
        header.setStretchLastSection(False)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setMinimumSectionSize(40)
        for column, width in ((COL_NUMBER, 56), (COL_ARTIST, 200), (COL_ALBUM, 200), (COL_DURATION, 120), (COL_SOURCE, 110)):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Interactive)
            self.setColumnWidth(column, width)
        header.setSectionResizeMode(COL_TITLE, QHeaderView.ResizeMode.Stretch)
        header.setSectionsClickable(sortable)
        self.setSortingEnabled(sortable)
        if sortable:
            # Исходный порядок сервиса — пока пользователь не выбрал сортировку.
            header.setSortIndicatorShown(True)
            self.sortByColumn(COL_NUMBER, Qt.SortOrder.AscendingOrder)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._on_context_menu)
        self.doubleClicked.connect(lambda index: self.play_row(index.row()))

    # --- данные ---------------------------------------------------------
    def set_tracks(self, tracks: Sequence[Track]) -> None:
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
        for title, hint in (
            ("Лайк", LIKE_HINT),
            ("В плейлист", PLAYLIST_HINT),
            ("Исполнитель", ARTIST_HINT),
            ("Альбом", ALBUM_HINT),
        ):
            action = menu.addAction(title)
            action.setEnabled(False)
            action.setToolTip(hint)
        return menu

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
