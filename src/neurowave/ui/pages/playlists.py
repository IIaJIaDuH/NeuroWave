"""Плейлисты: список слева, треки выбранного справа, «Играть всё» (UI-02 C2)."""

from __future__ import annotations

from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from neurowave.domain import NamedRef, Track

from ..components.elided import ElidedLabel
from ..components.page_status import StatefulArea
from ..components.ref_list import RefList
from ..components.keys import Lever
from ..components.plate import Plate
from ..components.track_table import TrackTable
from ..data.catalog import CatalogGateway
from ..data.like_controller import LikeController
from ..data.loader import Loader, LoadResult
from ..data.page_state import PageState, PageStatus
from ..theme import DEEP_SPACE
from ..viewmodel import PlayerViewModel, UiState
from .common import NO_CATALOG, Guarded

LIST_KEY = "playlists"
TRACKS_PREFIX = "playlist:"
LIST_EMPTY = "Плейлистов пока нет"
TRACKS_EMPTY = "В плейлисте нет треков"
PICK_HINT = "Выберите плейлист слева"
EDIT_HINT = "Редактирование плейлистов пока не поддерживается"


class PlaylistsPage:
    def __init__(
        self,
        vm: PlayerViewModel,
        guarded: Guarded,
        catalog: CatalogGateway | None = None,
        loader: Loader | None = None,
        likes: LikeController | None = None,
    ) -> None:
        self._vm = vm
        self._guarded = guarded
        self._catalog = catalog
        self._loader = loader
        self._list_generation = 0
        self._tracks_generation = 0
        self._requested = False
        self._current: NamedRef | None = None
        self._tracks: tuple[Track, ...] = ()

        body = QWidget()
        outer = QHBoxLayout(body)
        outer.setContentsMargins(6, 5, 6, 5)
        outer.setSpacing(4)

        left = Plate()
        left.setMaximumWidth(380)
        left.setMinimumWidth(240)
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(16, 15, 16, 17)
        left_layout.setSpacing(8)
        heading = QLabel("Плейлисты")
        heading.setObjectName("PageTitle")
        left_layout.addWidget(heading)
        from PySide6.QtWidgets import QLineEdit

        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Найти плейлист")
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(self._filter)
        left_layout.addWidget(self.filter)
        self.refs = RefList(on_activate=self._on_pick, accessible_name="Плейлисты")
        self.list_area = StatefulArea(self.refs, on_retry=self.reload)
        left_layout.addWidget(self.list_area, 1)
        edit_row = QHBoxLayout()
        self.edit_buttons: list[QPushButton] = []
        for title in ("Создать", "Переименовать", "Удалить"):
            button = QPushButton(title)
            button.setEnabled(False)
            button.setToolTip(EDIT_HINT)
            self.edit_buttons.append(button)
            edit_row.addWidget(button)
        left_layout.addLayout(edit_row)
        outer.addWidget(left)

        right = Plate()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(16, 15, 16, 17)
        right_layout.setSpacing(8)
        head = QHBoxLayout()
        self.title = ElidedLabel("")
        self.title.setStyleSheet(f"font-size: {DEEP_SPACE.font_title - 2}px; font-weight: 600;")
        self.play_all = Lever("Играть всё")
        self.play_all.setObjectName("PrimaryButton")
        self.play_all.setMinimumHeight(36)
        self.play_all.setEnabled(False)
        self.play_all.clicked.connect(self._play_all)
        head.addWidget(self.title, 1)
        head.addWidget(self.play_all)
        right_layout.addLayout(head)
        self.table = TrackTable(vm, guarded, likes=likes)
        self.tracks_area = StatefulArea(self.table, on_retry=self.retry_tracks)
        right_layout.addWidget(self.tracks_area, 1)
        outer.addWidget(right, 1)
        self.widget = body

        if catalog is None or loader is None:
            self.list_area.show_state(PageState.unsupported(NO_CATALOG))
            self.tracks_area.show_state(PageState.unsupported(NO_CATALOG))
        else:
            self.tracks_area.show_state(PageState(status=PageStatus.EMPTY, message=PICK_HINT))

    # --- данные ---------------------------------------------------------
    def _filter(self, text: str):
        for i, ref in enumerate(self.refs.refs()):
            self.refs.setRowHidden(i, text.strip().casefold() not in ref.name.casefold())

    def reload(self) -> None:
        catalog = self._catalog
        loader = self._loader
        if catalog is None or loader is None:
            self.list_area.show_state(PageState.unsupported(NO_CATALOG))
            return
        self.list_area.show_state(PageState.loading())
        self._list_generation = loader.request(LIST_KEY, lambda: catalog.playlists(), "загрузить плейлисты", LIST_EMPTY)

    def on_show(self) -> None:
        if not self._requested:
            self._requested = True
            self.reload()

    def _on_pick(self, ref: NamedRef) -> None:
        # Клик и Enter/двойной клик приходят парой: тот же плейлист второй раз не грузим.
        current = self._current
        busy = self.tracks_area.status in (PageStatus.LOADING, PageStatus.READY)
        if current is not None and current.id == ref.id and busy:
            return
        self.open_ref(ref)

    def open_ref(self, ref: NamedRef) -> None:
        """Показать треки плейлиста (из списка или из результатов поиска)."""
        catalog = self._catalog
        loader = self._loader
        previous = self._current
        self._current = ref
        self.title.set_full_text(ref.name)
        self.play_all.setEnabled(False)
        self.refs.select_ref(ref.id)
        if catalog is None or loader is None:
            self.tracks_area.show_state(PageState.unsupported(NO_CATALOG))
            return
        if previous is not None and previous.id != ref.id:
            # Ответ на прежний плейлист больше не нужен.
            loader.cancel(TRACKS_PREFIX + previous.id)
        self._requested = True
        self.tracks_area.show_state(PageState.loading())
        self._tracks_generation = loader.request(
            TRACKS_PREFIX + ref.id,
            lambda: catalog.playlist_tracks(ref),
            "загрузить плейлист",
            TRACKS_EMPTY,
        )

    def retry_tracks(self) -> None:
        if self._current is not None:
            self.open_ref(self._current)

    def handles(self, key: str) -> bool:
        return key == LIST_KEY or key.startswith(TRACKS_PREFIX)

    def apply(self, result: LoadResult) -> None:
        if result.key == LIST_KEY:
            if result.generation != self._list_generation:
                return
            self.refs.set_refs(result.state.items)
            self._filter(self.filter.text())
            self.list_area.show_state(result.state)
            if self._current is not None:
                self.refs.select_ref(self._current.id)
            return
        current = self._current
        if current is None or result.key != TRACKS_PREFIX + current.id:
            return  # ответ про плейлист, который уже не выбран
        if result.generation != self._tracks_generation:
            return
        state: PageState[Track] = result.state
        self._tracks = state.items
        self.refs.mosaics[current.id] = self._tracks[:4]
        self.refs.viewport().update()
        self.table.set_tracks(state.items)
        self.tracks_area.show_state(state)
        self.play_all.setEnabled(state.status is PageStatus.READY)

    def update_state(self, snap: UiState) -> None:
        return None

    def _play_all(self) -> None:
        tracks = self._tracks
        if tracks:
            self._guarded("Играть всё", lambda: self._vm.play_tracks(tracks, 0))
