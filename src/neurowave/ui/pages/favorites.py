"""Избранное: понравившиеся треки с подтверждением операций (UI-02c B3)."""

from __future__ import annotations

from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from neurowave.domain import Track

from ..components.page_status import StatefulArea
from ..components.keys import PlayAllKey
from ..components.track_table import TrackTable,COL_STATUS
from ..components.plate import Plate, counter
from ..data.catalog import CatalogGateway
from ..data.like_controller import PENDING_TEXT, SECTION_FAVORITES, UNLIKE_TITLE, LikeController
from ..data.likes import LikeStatus
from ..data.loader import Loader, LoadResult
from ..data.page_state import PageState, PageStatus
from ..viewmodel import PlayerViewModel, UiState
from .common import NO_CATALOG, Guarded

FAVORITES_KEY = "favorites"
FAVORITES_LIMIT = 200
EMPTY_MESSAGE = "В избранном пока нет треков"
RETRY_TEXT = "Повторить"
NO_LIKES = "Лайки недоступны в этом режиме"


class FavoritesPage:
    def __init__(
        self,
        vm: PlayerViewModel,
        guarded: Guarded,
        catalog: CatalogGateway | None = None,
        loader: Loader | None = None,
        likes: LikeController | None = None,
    ) -> None:
        self._catalog = catalog
        self._loader = loader
        self._likes = likes
        self._generation = 0
        self._requested = False
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(5, 4, 5, 3)
        layout.setSpacing(2)

        frame = Plate()
        row = QHBoxLayout(frame)
        row.setContentsMargins(26, 11, 26, 11)
        row.setSpacing(10)
        self.remove_button = QPushButton(UNLIKE_TITLE)
        self.remove_button.setMinimumHeight(36)
        self.remove_button.clicked.connect(self._remove)
        self.retry_button = QPushButton(RETRY_TEXT)
        self.retry_button.setMinimumHeight(36)
        self.retry_button.clicked.connect(self._retry)
        self.refresh_button = QPushButton("Обновить")
        self.refresh_button.setMinimumHeight(36)
        self.refresh_button.clicked.connect(self.reload)
        self.count = counter("ТРЕКОВ  0")
        self.play_all = PlayAllKey("Играть всё")
        self.play_all.setEnabled(False)
        row.addWidget(self.play_all)
        row.addWidget(self.count)
        self.remove_button.setParent(body)
        self.remove_button.hide()
        row.addWidget(self.retry_button)
        row.addStretch(1)
        row.addWidget(self.refresh_button)
        layout.addWidget(frame)
        # Строка под кнопками занимает место всегда: текст не двигает таблицу.
        self.note = QLabel("")
        self.note.setObjectName("Muted")
        self.note.setWordWrap(True)
        self.note.setMinimumHeight(20)
        case = Plate()
        shelf = QVBoxLayout(case)
        shelf.setContentsMargins(17, 12, 17, 15)
        shelf.setSpacing(2)
        shelf.addWidget(self.note)
        layout.addWidget(case, 1)

        self.table = TrackTable(vm, guarded, sortable=True, likes=likes, show_status=True)
        self.table.setColumnHidden(COL_STATUS,True)
        self.play_all.clicked.connect(lambda:self.table.play_row(0))
        self.area = StatefulArea(self.table, on_retry=self.reload)
        shelf.addWidget(self.area, 1)
        self.widget = body
        self.table.selectionModel().selectionChanged.connect(lambda *_: self._sync_buttons())
        if likes is not None:
            self.widget.destroyed.connect(likes.on_change(self._sync_buttons))
        if catalog is None or loader is None:
            self.area.show_state(PageState.unsupported(NO_CATALOG))
            self.refresh_button.setEnabled(False)
            self.refresh_button.setToolTip(NO_CATALOG)
        self._sync_buttons()

    # --- данные ---------------------------------------------------------
    def reload(self) -> None:
        catalog = self._catalog
        loader = self._loader
        if catalog is None or loader is None:
            self.area.show_state(PageState.unsupported(NO_CATALOG))
            return
        if self._likes is not None:
            self._likes.clear_stale(SECTION_FAVORITES)
        self.area.show_state(PageState.loading())
        self._generation = loader.request(
            FAVORITES_KEY, lambda: catalog.liked(FAVORITES_LIMIT), "загрузить избранное", EMPTY_MESSAGE
        )
        self._sync_buttons()

    def on_show(self) -> None:
        stale = self._likes is not None and self._likes.is_stale(SECTION_FAVORITES)
        if not self._requested or stale:
            self._requested = True
            self.reload()

    def handles(self, key: str) -> bool:
        return key == FAVORITES_KEY

    def apply(self, result: LoadResult) -> None:
        if result.key != FAVORITES_KEY or result.generation != self._generation:
            return
        state: PageState[Track] = result.state
        if self._likes is not None and state.status is PageStatus.READY:
            self._likes.seed_liked_list(state.items)
        self.count.setText(f"ТРЕКОВ  {len(state.items)}")
        self.play_all.setEnabled(bool(state.items))
        self.table.set_tracks(state.items)
        self.area.show_state(state)
        self._sync_buttons()

    def update_state(self, snap: UiState) -> None:
        return None

    # --- действия -------------------------------------------------------
    def _remove(self) -> None:
        track = self.table.selected_track()
        if track is not None and self._likes is not None:
            self._likes.toggle(track)

    def _retry(self) -> None:
        self._remove()  # toggle сам выбирает повтор неудавшейся операции

    def _sync_buttons(self) -> None:
        likes = self._likes
        track = self.table.selected_track()
        remove = False
        retry = False
        note = ""
        failed = False
        tip = ""
        if likes is None:
            tip = NO_LIKES
        elif track is not None:
            view = likes.view(track)
            allowed, reason = likes.can_like(track)
            tip = "" if allowed else reason
            retry = allowed and view.status is LikeStatus.FAILED
            remove = allowed and view.status is not LikeStatus.FAILED and likes.next_op(track) == "unlike"
            if view.status is LikeStatus.FAILED:
                note, failed = view.message, True
            elif view.status is LikeStatus.PENDING:
                note = PENDING_TEXT
        self.remove_button.setEnabled(remove)
        self.remove_button.setToolTip(tip if not remove else "")
        self.retry_button.setEnabled(retry)
        self.retry_button.setVisible(retry)
        self.note.setVisible(bool(note))
        self.note.setText(note)
        self.note.setObjectName("StatusError" if failed else "Muted")
        self.note.style().unpolish(self.note)
        self.note.style().polish(self.note)
