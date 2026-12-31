"""Поиск: debounce 300 мс, вкладки по типам, защита от устаревших ответов (UI-02 C2)."""

from __future__ import annotations

import time
from collections.abc import Callable

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QHBoxLayout, QLineEdit, QTabWidget, QVBoxLayout, QWidget

from neurowave.domain import NamedRef, SearchResults

from ..components.page_status import StatefulArea
from ..components.plate import Plate, counter
from ..components.ref_list import RefList
from ..components.track_table import TrackTable
from ..data.catalog import CatalogGateway
from ..data.debounce import Debouncer
from ..data.like_controller import LikeController
from ..data.loader import Loader, LoadResult
from ..data.page_state import PageState, PageStatus
from ..viewmodel import PlayerViewModel, UiState
from .common import NO_CATALOG, Guarded

SEARCH_KEY = "search"
DEBOUNCE_SECONDS = 0.3
TICK_MS = 50
IDLE_MESSAGE = "Введите запрос, чтобы найти треки, исполнителей, альбомы и плейлисты"
TAB_TRACKS, TAB_ARTISTS, TAB_ALBUMS, TAB_PLAYLISTS = range(4)
TAB_TITLES = ("Треки", "Исполнители", "Альбомы", "Плейлисты")
ARTIST_HINT = "Страница исполнителя появится позже"
ALBUM_HINT = "Страница альбома появится позже"
PLAYLIST_HINT = "Откроется в разделе «Плейлисты»"


def _nonempty(results: SearchResults) -> list[SearchResults]:
    """Пустой ответ превращается в пустой набор: загрузчик покажет «ничего не найдено»."""
    return [] if results.is_empty() else [results]


def _mirror(field: QLineEdit, text: str) -> None:
    if field.text() != text:
        field.setText(text)


class SearchPage:
    def __init__(
        self,
        vm: PlayerViewModel,
        guarded: Guarded,
        catalog: CatalogGateway | None = None,
        loader: Loader | None = None,
        open_playlist: Callable[[NamedRef], None] | None = None,
        clock: Callable[[], float] = time.monotonic,
        likes: LikeController | None = None,
        *,
        field: QLineEdit | None = None,
    ) -> None:
        self._catalog = catalog
        self._loader = loader
        self._open_playlist = open_playlist
        self._debouncer = Debouncer(DEBOUNCE_SECONDS, clock)
        self._generation = 0
        self._query = ""
        self.on_query_changed: Callable[[str], None] | None = None

        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(5, 4, 5, 3)
        layout.setSpacing(2)
        self.field = field if field is not None else QLineEdit()
        if field is None:
            self.field.setPlaceholderText("Поиск треков, исполнителей, альбомов")
            self.field.setAccessibleName("Поиск")
            self.field.setClearButtonEnabled(True)
            layout.addWidget(self.field)
        self.scan = QLineEdit() if field is not None else self.field
        if field is not None:
            frame = Plate()
            channel = QHBoxLayout(frame)
            channel.setContentsMargins(28, 13, 28, 13)
            channel.setSpacing(12)
            self.scan.setPlaceholderText("Трек, исполнитель, альбом или плейлист")
            self.scan.setAccessibleName("Найти музыку")
            self.scan.setClearButtonEnabled(True)
            self.scan.setStyleSheet("font-size: 18px; padding: 9px 12px;")
            self.scan.setText(field.text())
            # setText только при отличии: повторная запись того же текста уносит курсор в конец.
            self.scan.textChanged.connect(lambda text, other=field: _mirror(other, text))
            field.textChanged.connect(lambda text, other=self.scan: _mirror(other, text))
            channel.addWidget(self.scan, 1)
            channel.addWidget(counter("Ctrl + F"))
            layout.addWidget(frame)
        self.field.textChanged.connect(self._on_text)

        self.tabs = QTabWidget()
        self.tracks = TrackTable(vm, guarded, likes=likes)
        self.artists = RefList(hint=ARTIST_HINT, accessible_name="Исполнители")
        self.albums = RefList(hint=ALBUM_HINT, accessible_name="Альбомы")
        self.playlists = RefList(on_activate=self._on_playlist, hint=PLAYLIST_HINT, accessible_name="Плейлисты")
        for widget, title in zip((self.tracks, self.artists, self.albums, self.playlists), TAB_TITLES, strict=True):
            self.tabs.addTab(widget, title)
        self.area = StatefulArea(self.tabs, on_retry=self.reload)
        case = Plate()
        shelf = QVBoxLayout(case)
        shelf.setContentsMargins(17, 24, 17, 16)
        shelf.addWidget(self.area)
        layout.addWidget(case, 1)
        self.widget = body

        if catalog is None or loader is None:
            self.area.show_state(PageState.unsupported(NO_CATALOG))
        else:
            self._show_idle()
        if self.field.text():
            self._on_text(self.field.text())
        self._timer = QTimer(body)
        self._timer.setInterval(TICK_MS)
        self._timer.timeout.connect(self.tick)
        self._timer.start()

    # --- ввод -----------------------------------------------------------
    def focus(self) -> None:
        self.field.setFocus()
        self.field.selectAll()

    def set_query(self, text: str) -> None:
        """Запустить поиск по тексту так же, как при вводе в поле."""
        if self.field.text() != text:
            self.field.setText(text)

    def _on_text(self, text: str) -> None:
        self._debouncer.push(text)
        if self.on_query_changed is not None:
            self.on_query_changed(text)

    def tick(self) -> None:
        """Раз в 50 мс (Qt-таймер): выдать запрос, если пауза после ввода прошла."""
        value = self._debouncer.due()
        if value is not None:
            self._submit(value)

    # --- данные ---------------------------------------------------------
    def _show_idle(self) -> None:
        self.area.show_state(PageState(status=PageStatus.EMPTY, message=IDLE_MESSAGE))

    def _submit(self, text: str) -> None:
        loader = self._loader
        catalog = self._catalog
        self._query = text
        if catalog is None or loader is None:
            self.area.show_state(PageState.unsupported(NO_CATALOG))
            return
        if not text:
            # Пустой запрос: ответ на предыдущий больше не нужен.
            loader.cancel(SEARCH_KEY)
            self._generation = 0
            self._clear()
            self._show_idle()
            return
        self.area.show_state(PageState.loading())
        self._generation = loader.request(
            SEARCH_KEY,
            lambda: _nonempty(catalog.search(text)),
            "выполнить поиск",
            f"Ничего не найдено по запросу «{text}»",
        )

    def reload(self) -> None:
        """«Повторить»: тот же запрос ещё раз."""
        if self._query:
            self._submit(self._query)

    def on_show(self) -> None:
        return None

    def handles(self, key: str) -> bool:
        return key == SEARCH_KEY

    def apply(self, result: LoadResult) -> None:
        # Загрузчик уже отбрасывает старые поколения; сверка здесь — второй рубеж.
        if result.key != SEARCH_KEY or result.generation != self._generation:
            return
        state = result.state
        if state.status is PageStatus.READY:
            found: SearchResults = state.items[0]
            self._fill(found)
        else:
            self._clear()
        self.area.show_state(state)

    def _clear(self) -> None:
        self.tracks.set_tracks(())
        self.artists.set_refs(())
        self.albums.set_refs(())
        self.playlists.set_refs(())

    def _fill(self, found: SearchResults) -> None:
        self.tracks.setProperty("query", self._query)
        self.tracks.set_tracks(found.tracks)
        self.artists.set_refs(found.artists)
        self.albums.set_refs(found.albums)
        self.playlists.set_refs(found.playlists)
        counts = (len(found.tracks), len(found.artists), len(found.albums), len(found.playlists))
        first: int | None = None
        for index, count in enumerate(counts):
            self.tabs.setTabEnabled(index, count > 0)  # пустая вкладка выключена
            if count > 0 and first is None:
                first = index
        if first is not None and not self.tabs.isTabEnabled(self.tabs.currentIndex()):
            self.tabs.setCurrentIndex(first)

    def _on_playlist(self, ref: NamedRef) -> None:
        if self._open_playlist is not None:
            self._open_playlist(ref)

    def update_state(self, snap: UiState) -> None:
        return None
