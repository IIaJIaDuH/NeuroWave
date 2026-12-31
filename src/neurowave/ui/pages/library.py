"""Медиатека: понравившиеся треки сервиса, локальный фильтр и сортировка (UI-02 C2)."""

from __future__ import annotations

from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget

from neurowave.domain import Track

from ..components.page_status import StatefulArea
from ..components.track_table import TrackTable
from ..components.shelf import Shelf
from ..components.plate import Plate, counter
from ..timefmt import mmss
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QCheckBox
from ..data.catalog import CatalogGateway
from ..data.like_controller import SECTION_LIBRARY, LikeController
from ..data.loader import Loader, LoadResult
from ..data.page_state import PageState, PageStatus
from ..viewmodel import PlayerViewModel, UiState
from .common import NO_CATALOG, Guarded

LIBRARY_KEY = "liked"
LIBRARY_LIMIT = 200
EMPTY_MESSAGE = "В медиатеке пока нет понравившихся треков"
NO_MATCH = "Нет совпадений с фильтром"


class LibraryPage:
    def __init__(
        self,
        vm: PlayerViewModel,
        guarded: Guarded,
        catalog: CatalogGateway | None = None,
        loader: Loader | None = None,
        likes: LikeController | None = None,
    ) -> None:
        self._likes = likes
        self._catalog = catalog
        self._loader = loader
        self._generation = 0
        self._requested = False
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(6, 5, 6, 5)
        layout.setSpacing(4)
        title = QLabel("Медиатека")
        title.setObjectName("PageTitle")
        rack = Plate()
        bank = QVBoxLayout(rack)
        bank.setContentsMargins(22, 12, 22, 13)
        layout.addWidget(rack)
        head = QHBoxLayout()
        head.addWidget(title)
        head.addStretch()
        self.count = counter()
        head.addWidget(self.count)
        self.group = QComboBox()
        self.group.addItems(["Альбомы", "Исполнители", "Жанры"])
        self.group.setAccessibleName("Группировка")
        head.addWidget(self.group)
        self.list_mode = QCheckBox("Список")
        head.addWidget(self.list_mode)
        bank.addLayout(head)
        row = QHBoxLayout()
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Фильтр по названию, исполнителю, альбому или жанру")
        self.filter.setAccessibleName("Фильтр медиатеки")
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(self._on_filter)
        self.refresh_button = QPushButton("Обновить")
        self.refresh_button.setMinimumHeight(36)
        self.refresh_button.clicked.connect(self.reload)
        row.addWidget(self.filter, 1)
        self.order = QComboBox()
        self.order.addItems(["Как в сервисе", "Название", "Исполнитель", "Альбом"])
        self.order.setAccessibleName("Сортировка")
        row.addWidget(self.order)
        row.addWidget(self.refresh_button)
        bank.addLayout(row)

        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(8)
        self.table = TrackTable(vm, guarded, sortable=True, likes=likes)
        self.no_match = QLabel(NO_MATCH)
        self.no_match.setObjectName("Muted")
        self.no_match.setVisible(False)
        self.shelf = Shelf(self.table, True)
        content_layout.addWidget(self.shelf, 1)
        content_layout.addWidget(self.table, 1)
        self.table.hide()
        self.group.currentIndexChanged.connect(self._sync_no_match)
        self.list_mode.toggled.connect(self.table.setVisible)
        self.list_mode.toggled.connect(self.shelf.setHidden)
        self.list_mode.toggled.connect(self.group.setDisabled)
        self.order.currentIndexChanged.connect(
            lambda i: self.table.sortByColumn(i if i else -1, Qt.SortOrder.AscendingOrder)
        )
        self.table.model().layoutChanged.connect(self._sync_no_match)
        content_layout.addWidget(self.no_match)
        self.area = StatefulArea(content, on_retry=self.reload)
        layout.addWidget(self.area, 1)
        self.widget = body
        if catalog is None or loader is None:
            self.area.show_state(PageState.unsupported(NO_CATALOG))
            self.refresh_button.setEnabled(False)
            self.refresh_button.setToolTip(NO_CATALOG)

    # --- данные ---------------------------------------------------------
    def reload(self) -> None:
        catalog = self._catalog
        loader = self._loader
        if catalog is None or loader is None:
            self.area.show_state(PageState.unsupported(NO_CATALOG))
            return
        if self._likes is not None:
            self._likes.clear_stale(SECTION_LIBRARY)
        self.area.show_state(PageState.loading())
        self._generation = loader.request(
            LIBRARY_KEY, lambda: catalog.liked(LIBRARY_LIMIT), "загрузить медиатеку", EMPTY_MESSAGE
        )

    def on_show(self) -> None:
        stale = self._likes is not None and self._likes.is_stale(SECTION_LIBRARY)
        if not self._requested or stale:
            self._requested = True
            self.reload()

    def handles(self, key: str) -> bool:
        return key == LIBRARY_KEY

    def apply(self, result: LoadResult) -> None:
        if result.key != LIBRARY_KEY or result.generation != self._generation:
            return
        state: PageState[Track] = result.state
        if self._likes is not None and state.status is PageStatus.READY:
            self._likes.seed_liked_list(state.items)
        self.table.set_tracks(state.items)
        self.area.show_state(state)
        self._sync_no_match()

    def update_state(self, snap: UiState) -> None:
        return None

    # --- фильтр ---------------------------------------------------------
    def _on_filter(self, text: str) -> None:
        self.table.set_filter(text)
        self._sync_no_match()

    def _sync_no_match(self) -> None:
        tracks = self.table.displayed_tracks()
        self.shelf.regroup(artist=self.group.currentIndex() == 1, genre=self.group.currentIndex() == 2)
        shown = len(tracks)
        duration = mmss(sum(track.duration_ms or 0 for track in tracks))
        self.count.setText(
            f"ТРЕКОВ  {shown}   /   {duration}" if all(tr.duration_ms for tr in tracks) else f"ТРЕКОВ  {shown}"
        )
        self.no_match.setVisible(self.area.status is PageStatus.READY and shown == 0 and self.table.source_count() > 0)
