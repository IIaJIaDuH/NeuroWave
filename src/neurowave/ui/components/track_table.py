"""Таблица треков: виртуализированная модель, меню, «Играть отсюда» (UI-02 C1)."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from PySide6.QtCore import (
    QAbstractTableModel,
    QModelIndex,
    QPersistentModelIndex,
    QPoint,
    QSize,
    QSortFilterProxyModel,
    Qt,
    QTimer,
)
from PySide6.QtGui import QBrush, QColor, QKeyEvent, QPixmap, QResizeEvent, QShowEvent
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QMenu, QTableView

from neurowave.domain import Track

from ..data.covers import cover_url_for
from ..data.like_controller import LIKE_TITLE, UNLIKE_TITLE, LikeController
from ..data.likes import LikeStatus, LikeView
from ..theme import DEEP_SPACE
from ..viewmodel import PlayerViewModel
from .cover import COVER_SIZE_SMALL, CoverService, placeholder_pixmap, render_cover

Guarded = Callable[[str, Callable[[], Any]], None]

COLUMNS: tuple[str, ...] = ("№", "Название", "Исполнитель", "Альбом", "Длительность", "Источник")
COL_NUMBER, COL_TITLE, COL_ARTIST, COL_ALBUM, COL_DURATION, COL_SOURCE = range(6)
COL_STATUS = 6
STATUS_HEADER = "Статус"
NO_SOURCE = "—"
HEART = "♥"
RETRY_PREFIX = "Повторить: "
LIKE_HINT = "Лайки недоступны в этом режиме"
PLAYLIST_HINT = "Добавление в плейлист появится в UI-02c"
ARTIST_HINT = "Страница исполнителя появится позже"
ALBUM_HINT = "Страница альбома появится позже"
UNAVAILABLE_HINT = "Трек недоступен у сервиса"
SORT_ROLE = Qt.ItemDataRole.UserRole
COVER_SIDE = 32  # обложка в ячейке названия: строка (36 px) от неё не растёт
COVER_RADIUS = 4
COVER_DEBOUNCE_MS = 40  # при быстрой прокрутке запросы идут не на каждый кадр
ICON_CACHE_LIMIT = 600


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
        return None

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
        if role == Qt.ItemDataRole.DisplayRole:
            return self._text(track, column, index.row())
        if role == Qt.ItemDataRole.DecorationRole:
            return self._cover_icon(track) if column == COL_TITLE else None
        if role == Qt.ItemDataRole.ToolTipRole:
            text = self._text(track, column, index.row())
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
        haystack = " ".join((track.title, " ".join(track.artists), track.album or "")).casefold()
        return self._needle in haystack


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
        self._model = TrackTableModel(self, likes, with_status=show_status)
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
        if show_status:
            header.setSectionResizeMode(COL_STATUS, QHeaderView.ResizeMode.Interactive)
            self.setColumnWidth(COL_STATUS, 130)
        header.setSectionsClickable(sortable)
        self.setSortingEnabled(sortable)
        if sortable:
            # Исходный порядок сервиса — пока пользователь не выбрал сортировку.
            header.setSortIndicatorShown(True)
            self.sortByColumn(COL_NUMBER, Qt.SortOrder.AscendingOrder)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._on_context_menu)
        self.doubleClicked.connect(lambda index: self.play_row(index.row()))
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
        self._schedule_covers()

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802
        super().showEvent(event)
        self._schedule_covers()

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
