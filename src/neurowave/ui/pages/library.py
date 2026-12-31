"""Медиатека: понравившиеся треки сервиса, локальный фильтр и сортировка (UI-02 C2)."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget

from neurowave.domain import Track

from ..components.page_status import StatefulArea
from ..components.track_table import TrackTable
from ..components.shelf import Shelf
from ..components import skin
from ..components.keys import Segments, ViewSwitch
from ..components.plate import Plate, Tag, cached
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


class _Case(QWidget):
    """Тёмный шкаф за полками."""

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.drawPixmap(0, 0, cached(self, "case-wood", self._draw))

    def _draw(self, p):
        r = QRectF(self.rect())
        p.fillRect(r, QColor("#070706"))
        shade = QLinearGradient(0, 0, r.width(), 0)
        for at, alpha in ((0, 200), (0.05, 0), (0.95, 0), (1, 200)):
            shade.setColorAt(at, QColor(0, 0, 0, alpha))
        p.fillRect(r, shade)
        skin.nine(p, "plate", r)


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
        layout.setContentsMargins(5, 4, 5, 3)
        layout.setSpacing(2)
        rack = Plate()
        bank = QVBoxLayout(rack)
        bank.setContentsMargins(26, 11, 26, 11)
        bank.setSpacing(8)
        layout.addWidget(rack)
        head = QHBoxLayout()
        head.setSpacing(12)
        self.group = Segments(["Альбомы", "Исполнители", "Жанры"], "Группировка", tabs=True)
        head.addWidget(self.group)
        head.addStretch(1)
        self.count = Tag("АРХИВ", " ", width=230)
        head.addWidget(self.count)
        head.addStretch(1)
        self.list_mode = ViewSwitch()
        head.addWidget(self.list_mode)
        bank.addLayout(head)
        row = QHBoxLayout()
        row.setSpacing(10)
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Фильтр по названию, исполнителю, альбому или жанру")
        self.filter.setAccessibleName("Фильтр медиатеки")
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(self._on_filter)
        self.refresh_button = QPushButton("Обновить")
        self.refresh_button.clicked.connect(self.reload)
        row.addWidget(self.filter, 1)
        sort = QLabel("СОРТИРОВКА")
        sort.setObjectName("Legend")
        row.addWidget(sort)
        self.order = Segments(["Как в сервисе", "Название", "Исполнитель", "Альбом"], "Сортировка")
        row.addWidget(self.order)
        row.addWidget(self.refresh_button)
        bank.addLayout(row)

        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(8)
        self._shelves = _Case()
        self.table = TrackTable(vm, guarded, sortable=True, likes=likes)
        self.no_match = QLabel(NO_MATCH)
        self.no_match.setObjectName("Muted")
        self.no_match.setVisible(False)
        self.shelf = Shelf(self.table, True)
        case = QVBoxLayout(self._shelves)
        case.setContentsMargins(12, 9, 8, 9)
        case.addWidget(self.shelf)
        content_layout.addWidget(self._shelves, 1)
        content_layout.addWidget(self.table, 1)
        self.table.hide()
        self.group.currentIndexChanged.connect(self._sync_no_match)
        self.list_mode.toggled.connect(self.table.setVisible)
        self.list_mode.toggled.connect(self.shelf.setHidden)
        self.list_mode.toggled.connect(self._shelves.setHidden)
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
        minutes = sum(track.duration_ms or 0 for track in tracks) // 60_000
        length = f"{minutes // 60} Ч {minutes % 60} МИН" if minutes >= 60 else f"{minutes} МИН"
        known = shown and all(tr.duration_ms for tr in tracks)
        kind = ("ПЛАСТИНОК", "ИСПОЛНИТЕЛЕЙ", "ЖАНРОВ")[self.group.currentIndex()]
        self.count.setText(f"АРХИВ: {kind} {len(self.shelf.groups)}")
        self.count.set_note(f"ТРЕКОВ {shown}  •  {length}" if known else f"ТРЕКОВ {shown}")
        self.no_match.setVisible(self.area.status is PageStatus.READY and shown == 0 and self.table.source_count() > 0)
