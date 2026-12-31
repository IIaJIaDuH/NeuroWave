"""UI-02 C3: музыкальные страницы, таблица треков, очередь (Qt offscreen).

Каталог подменён управляемым двойником, загрузчик — ручным: ответы приходят
тогда, когда тест решает, и в том порядке, в каком он решает. Интерфейс у
двойников тот же, что у настоящих ``CatalogGateway`` и ``Loader``.
"""

from __future__ import annotations

import ast
import os
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

pytest.importorskip("PySide6.QtWidgets", reason="нет PySide6")

from neurowave.audio import NullBackend  # noqa: E402
from neurowave.config import Settings  # noqa: E402
from neurowave.dispatcher import CommandDispatcher  # noqa: E402
from neurowave.domain import NamedRef, SearchResults  # noqa: E402
from neurowave.errors import (  # noqa: E402
    ApiError,
    AuthError,
    CapabilityMissing,
    NetworkError,
    SubscriptionRequired,
)
from neurowave.player import PlayerService  # noqa: E402
from neurowave.ui.data import PageState, PageStatus  # noqa: E402
from neurowave.ui.data.catalog import CatalogGateway  # noqa: E402
from neurowave.ui.data.loader import Loader  # noqa: E402
from neurowave.ui.viewmodel import PlayerViewModel, UiState  # noqa: E402
from tests.conftest import FakeAdapter, make_track  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
UI = ROOT / "src" / "neurowave" / "ui"
SECRET = "Bearer SECRET-TOKEN-123"


# --- двойники -------------------------------------------------------------
class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class FakeCatalog:
    """Шлюз без сети: ответы и ошибки задаёт тест; каждый вызов помнит свой поток."""

    def __init__(self) -> None:
        self.values: dict[str, Any] = {
            "recent": [],
            "liked": [],
            "playlists": [],
            "wave_source": "Тестовый сервис",
        }
        self.search_results: dict[str, SearchResults] = {}
        self.playlist_tracks_by_id: dict[str, list[Any]] = {}
        self.errors: dict[str, BaseException] = {}
        self.calls: list[tuple[str, str]] = []

    def _hit(self, name: str) -> None:
        self.calls.append((name, threading.current_thread().name))
        if name in self.errors:
            raise self.errors[name]

    def recent(self, limit: int = 20) -> list[Any]:
        self._hit("recent")
        return list(self.values["recent"])

    def search(self, text: str, limit: int = 30) -> SearchResults:
        self._hit("search")
        return self.search_results.get(text, SearchResults())

    def liked(self, limit: int = 200) -> list[Any]:
        self._hit("liked")
        return list(self.values["liked"])

    def playlists(self) -> list[NamedRef]:
        self._hit("playlists")
        return list(self.values["playlists"])

    def playlist_tracks(self, playlist: NamedRef, limit: int = 500) -> list[Any]:
        self._hit("playlist_tracks")
        return list(self.playlist_tracks_by_id.get(playlist.id, []))

    def wave_source(self) -> str:
        self._hit("wave_source")
        return str(self.values["wave_source"])

    def provider_title(self) -> str:
        return "Тестовый сервис"


class ManualLoader(Loader):
    """Настоящий ``Loader`` без потоков: запросы ждут ``flush``; поколения и отбрасывание — прежние."""

    def __init__(self, auto: bool = False) -> None:
        super().__init__(max_workers=1)
        self.auto = auto
        self.pending: list[tuple[str, int, Callable[[], Any], str, str]] = []
        self.requests: list[tuple[str, int]] = []

    def request(self, key: str, fn: Callable[[], Any], action: str, empty_message: str = "Ничего нет") -> int:
        with self._lock:
            generation = self._generations.get(key, 0) + 1
            self._generations[key] = generation
        self.requests.append((key, generation))
        if self.auto:
            self._run(key, generation, fn, action, empty_message)
        else:
            self.pending.append((key, generation, fn, action, empty_message))
        return generation

    def flush(self, reverse: bool = False) -> None:
        batch = list(reversed(self.pending)) if reverse else list(self.pending)
        self.pending.clear()
        for key, generation, fn, action, empty in batch:
            self._run(key, generation, fn, action, empty)


def guarded_direct(_action: str, fn: Callable[[], Any]) -> None:
    fn()


def pump(page: Any, loader: Loader) -> None:
    for result in loader.drain():
        if page.handles(result.key):
            page.apply(result)


def texts_of(widget: Any) -> list[str]:
    from PySide6.QtWidgets import QLabel

    return [label.text() for label in widget.findChildren(QLabel)]


# --- фикстуры -------------------------------------------------------------
@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


@pytest.fixture
def core(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("NEUROWAVE_HOME", str(tmp_path))
    backend = NullBackend()
    backend.is_running = True
    player = PlayerService(adapter=FakeAdapter(), backend=backend, settings=Settings(), prefetch=False)
    model = PlayerViewModel(player, dispatcher=CommandDispatcher())
    yield player, model
    model.close()


@pytest.fixture
def make_page(core):
    """Фабрика страниц с двойниками; всё закрывается по завершении теста."""
    _, model = core
    made: list[tuple[Any, Loader]] = []

    def build(cls: type, *, catalog: Any = None, loader: Loader | None = None, **kwargs: Any):
        page_loader = loader if loader is not None else ManualLoader(auto=True)
        page = cls(model, guarded_direct, catalog, page_loader, **kwargs)
        made.append((page, page_loader))
        return page, page_loader

    yield build
    from PySide6.QtWidgets import QApplication

    for page, page_loader in made:
        page.widget.close()
        page.widget.deleteLater()
        page_loader.close()
    QApplication.processEvents()


@pytest.fixture
def make_window(core):
    from neurowave.ui.app import _build_window

    _, model = core
    windows: list[Any] = []
    loaders: list[Loader] = []

    def build(catalog: Any = None, loader: Loader | None = None):
        page_loader = loader if loader is not None else ManualLoader(auto=True)
        loaders.append(page_loader)
        window = _build_window(model, catalog=catalog, loader=page_loader)
        windows.append(window)
        return window

    yield build
    for window in windows:
        window.close()
    for loader in loaders:
        loader.close()


def tracks(count: int, start: int = 1) -> list[Any]:
    return [make_track(number) for number in range(start, start + count)]


ERROR_CASES = [
    (ApiError("500 " + SECRET), PageStatus.ERROR, True),
    (RuntimeError(SECRET), PageStatus.ERROR, True),
    (NetworkError(SECRET), PageStatus.OFFLINE, True),
    (AuthError(SECRET), PageStatus.AUTH_REQUIRED, False),
    (SubscriptionRequired(SECRET), PageStatus.UNSUPPORTED, False),
    (CapabilityMissing("Сервис не поддерживает поиск"), PageStatus.UNSUPPORTED, False),
]


# --- таблица треков -------------------------------------------------------
def test_table_columns_and_unknown_duration(make_page, core) -> None:
    from neurowave.ui.components.track_table import COLUMNS, TrackTable

    _, model = core
    table = TrackTable(model, guarded_direct)
    table.set_tracks([make_track(1, duration_ms=None, provider="yandex")])
    proxy = table.model()
    assert [proxy.headerData(c, table.horizontalHeader().orientation()) for c in range(6)] == list(COLUMNS)
    cells = [proxy.index(0, c).data() for c in range(6)]
    assert cells == ["1", "Song 1", "Artist 1", "Test Album", "--:--", "yandex"]
    table.deleteLater()


def test_table_long_text_is_in_tooltip(core) -> None:
    from neurowave.ui.components.track_table import COL_TITLE, TrackTable

    _, model = core
    table = TrackTable(model, guarded_direct)
    long_title = "Очень длинное название " * 20
    table.set_tracks([make_track(1, title=long_title)])
    index = table.model().index(0, COL_TITLE)
    assert index.data() == long_title
    assert index.data(3) == long_title  # Qt.ToolTipRole
    assert table.textElideMode().name == "ElideRight"
    table.deleteLater()


def test_table_5000_rows_is_fast_and_virtual(core) -> None:
    from neurowave.ui.components.track_table import TrackTable

    _, model = core
    big = tracks(5000)
    start = time.perf_counter()
    table = TrackTable(model, guarded_direct, sortable=True)
    table.set_tracks(big)
    elapsed = time.perf_counter() - start
    assert table.model().rowCount() == 5000
    assert elapsed < 0.5
    table.deleteLater()


def test_double_click_plays_from_row(core) -> None:
    from neurowave.ui.components.track_table import TrackTable

    player, model = core
    table = TrackTable(model, guarded_direct)
    table.set_tracks(tracks(5))
    table.doubleClicked.emit(table.model().index(3, 0))
    assert model.dispatcher.wait_idle(3)
    assert [t.id for t in player.queue.items] == ["1", "2", "3", "4", "5"]
    assert player.queue.position == 3
    table.deleteLater()


def test_heart_click_accessibility_and_double_click_do_not_play(core, qapp) -> None:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from neurowave.ui.components.track_table import COL_SOURCE, COL_TITLE, TrackTable
    from neurowave.ui.data.likes import LikeStatus, LikeView

    class Likes:
        def __init__(self):
            self.toggled = []

        def seed(self, items): pass
        def on_change(self, callback): return lambda: None
        def view(self, track): return LikeView(LikeStatus.NOT_LIKED, False, None)
        def next_op(self, track): return "like"
        def can_like(self, track): return True, ""
        def toggle(self, track): self.toggled.append(track.key)

    player, model = core
    likes = Likes()
    table = TrackTable(model, guarded_direct, likes=likes)
    table.resize(700, 300)
    table.set_tracks([make_track(1, provider="yandex")])
    table.show()
    qapp.processEvents()
    heart = table.model().index(0, COL_SOURCE)
    assert "Не в избранном" in heart.data(Qt.ItemDataRole.AccessibleTextRole)
    assert "Источник: yandex" in table.model().index(0, COL_TITLE).data(Qt.ItemDataRole.ToolTipRole)
    QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, pos=table.visualRect(heart).center())
    assert likes.toggled == ["yandex:1"]
    QTest.mouseDClick(table.viewport(), Qt.MouseButton.LeftButton, pos=table.visualRect(heart).center())
    table.doubleClicked.emit(heart)
    assert model.dispatcher.wait_idle(3)
    assert player.current_track is None
    table.deleteLater()


def test_header_menu_sorts_hidden_artist_and_source(core) -> None:
    from neurowave.ui.components.track_table import TrackTable

    _, model = core
    table = TrackTable(model, guarded_direct, sortable=True)
    table.set_tracks([make_track(1, artists=("Zed",), provider="a"),
                      make_track(2, artists=("Ada",), provider="z")])
    menu = table.sort_menu()
    next(a for a in menu.actions() if a.text() == "Исполнитель: по возрастанию").trigger()
    assert [track.id for track in table.displayed_tracks()] == ["2", "1"]
    next(a for a in menu.actions() if a.text() == "Источник: по возрастанию").trigger()
    assert [track.id for track in table.displayed_tracks()] == ["1", "2"]
    table.deleteLater()


def test_current_highlight_refreshes_after_show(core, qapp) -> None:
    from PySide6.QtCore import Qt

    from neurowave.ui.components.track_table import TrackTable

    player, model = core
    items = tracks(2)
    player.play_tracks(items, 0)
    table = TrackTable(model, guarded_direct)
    table.set_tracks(items)
    table.show()
    qapp.processEvents()
    assert table.model().index(0, 0).data(Qt.ItemDataRole.BackgroundRole) is not None
    table.hide()
    assert not table._current_timer.isActive()
    player.play_tracks(items, 1)
    table.show()
    qapp.processEvents()
    assert table._current_timer.isActive()
    assert table.model().index(0, 0).data(Qt.ItemDataRole.BackgroundRole) is None
    assert table.model().index(1, 0).data(Qt.ItemDataRole.BackgroundRole) is not None
    table.deleteLater()


def test_enter_plays_current_row(core) -> None:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from neurowave.ui.components.track_table import TrackTable

    player, model = core
    table = TrackTable(model, guarded_direct)
    table.set_tracks(tracks(4))
    table.setCurrentIndex(table.model().index(2, 0))
    QTest.keyClick(table, Qt.Key.Key_Return)
    assert model.dispatcher.wait_idle(3)
    assert player.queue.position == 2
    table.deleteLater()


def test_context_menu_play_next_and_enqueue_reach_core(core) -> None:
    from neurowave.ui.components.track_table import TrackTable

    player, model = core
    player.play_tracks(tracks(2))
    table = TrackTable(model, guarded_direct)
    table.set_tracks(tracks(2, start=10))
    menu = table.build_menu(1)
    actions = {action.text(): action for action in menu.actions() if action.text()}
    actions["Играть следующим"].trigger()
    assert model.dispatcher.wait_idle(3)
    assert [t.id for t in player.queue.items][:3] == ["1", "11", "2"]
    actions["В конец очереди"].trigger()
    assert model.dispatcher.wait_idle(3)
    assert player.queue.items[-1].id == "11"
    menu.deleteLater()
    table.deleteLater()


def test_context_menu_disabled_items_are_visible_with_reason(core) -> None:
    from neurowave.ui.components.track_table import TrackTable

    _, model = core
    table = TrackTable(model, guarded_direct)
    table.set_tracks(tracks(1))
    menu = table.build_menu(0)
    by_text = {action.text(): action for action in menu.actions() if action.text()}
    for title in ("Лайк", "В плейлист", "Исполнитель", "Альбом"):
        assert title in by_text, f"пункт {title!r} спрятан"
        assert by_text[title].isEnabled() is False
        assert by_text[title].toolTip()
    for title in ("Играть", "Играть следующим", "В конец очереди"):
        assert by_text[title].isEnabled() is True
    menu.deleteLater()
    table.deleteLater()


# --- состояния: общий виджет ---------------------------------------------
@pytest.mark.parametrize(
    ("state", "retry"),
    [
        (PageState.loading(), False),
        (PageState.ready([], "Пусто"), False),
        (PageState(PageStatus.ERROR, message="Не удалось X", retryable=True), True),
        (PageState(PageStatus.OFFLINE, message="Нет сети", retryable=True), True),
        (PageState.unsupported("Нельзя"), False),
        (PageState(PageStatus.AUTH_REQUIRED, message="Войдите"), False),
    ],
)
def test_page_status_view_retry_only_when_retryable(qapp, state, retry) -> None:
    from neurowave.ui.components.page_status import PageStatusView

    calls: list[int] = []
    view = PageStatusView(on_retry=lambda: calls.append(1))
    view.show_state(state)
    assert view.message.text() == state.message
    assert (not view.retry_button.isHidden()) is retry
    if retry:
        view.retry_button.click()
        assert calls == [1]
    view.deleteLater()


def test_loading_status_has_no_animation_and_fixed_text(qapp) -> None:
    from neurowave.ui.components.page_status import PageStatusView

    view = PageStatusView()
    view.show_state(PageState.loading())
    assert view.message.text() == "Загрузка…"
    assert view.message.movie() is None
    view.deleteLater()


# --- поиск ----------------------------------------------------------------
def make_search(make_page, loader=None, catalog=None, **kwargs):
    from neurowave.ui.pages.search import SearchPage

    clock = Clock()
    catalog = catalog if catalog is not None else FakeCatalog()
    page, page_loader = make_page(SearchPage, catalog=catalog, loader=loader, clock=clock, **kwargs)
    return page, page_loader, catalog, clock


def type_and_wait(page, clock, text: str) -> None:
    page.field.setText(text)
    clock.advance(0.31)
    page.tick()


def test_search_debounce_two_quick_inputs_one_request(make_page) -> None:
    loader = ManualLoader()
    page, loader, catalog, clock = make_search(make_page, loader)
    page.field.setText("a")
    clock.advance(0.1)
    page.tick()
    page.field.setText("ab")
    clock.advance(0.2)
    page.tick()  # с последнего ввода прошло 0.2 с
    assert loader.requests == []
    clock.advance(0.2)
    page.tick()
    assert loader.requests == [("search", 1)]


def test_search_ready_empty_and_idle(make_page) -> None:
    page, loader, catalog, clock = make_search(make_page, ManualLoader())
    assert page.area.status is PageStatus.EMPTY  # до ввода — подсказка
    catalog.search_results["abc"] = SearchResults(tracks=tuple(tracks(3)), playlists=(NamedRef("p1", "Плейлист"),))
    type_and_wait(page, clock, "abc")
    assert page.area.status is PageStatus.LOADING
    loader.flush()
    pump(page, loader)
    assert page.area.status is PageStatus.READY
    assert page.tracks.model().rowCount() == 3
    # Пустые вкладки выключены, непустые включены.
    assert [page.tabs.isTabEnabled(i) for i in range(4)] == [True, False, False, True]
    type_and_wait(page, clock, "zzz")
    loader.flush()
    pump(page, loader)
    assert page.area.status is PageStatus.EMPTY
    assert "zzz" in page.area.state.message
    assert page.tracks.model().rowCount() == 0


@pytest.mark.parametrize(("error", "status", "retry"), ERROR_CASES)
def test_search_error_states_hide_secret(make_page, error, status, retry) -> None:
    page, loader, catalog, clock = make_search(make_page, ManualLoader())
    catalog.errors["search"] = error
    type_and_wait(page, clock, "abc")
    loader.flush()
    pump(page, loader)
    assert page.area.status is status
    assert (not page.area.status_view.retry_button.isHidden()) is retry
    assert not any("SECRET" in text for text in texts_of(page.widget))


def test_search_without_catalog_is_unsupported(make_page) -> None:
    from neurowave.ui.pages.search import SearchPage

    page, _ = make_page(SearchPage, catalog=None)
    assert page.area.status is PageStatus.UNSUPPORTED
    assert "недоступен" in page.area.state.message


def test_search_retry_repeats_same_query(make_page) -> None:
    page, loader, catalog, clock = make_search(make_page, ManualLoader())
    catalog.errors["search"] = NetworkError("x")
    type_and_wait(page, clock, "abc")
    loader.flush()
    pump(page, loader)
    assert page.area.status is PageStatus.OFFLINE
    del catalog.errors["search"]
    catalog.search_results["abc"] = SearchResults(tracks=tuple(tracks(1)))
    page.area.status_view.retry_button.click()
    loader.flush()
    pump(page, loader)
    assert page.area.status is PageStatus.READY


@pytest.mark.parametrize("reverse", [False, True])
def test_search_stale_answer_is_dropped(make_page, reverse: bool) -> None:
    """«ab», затем «abc»: ответ на «ab» не перетирает «abc» в любом порядке прихода."""
    page, loader, catalog, clock = make_search(make_page, ManualLoader())
    catalog.search_results["ab"] = SearchResults(tracks=tuple(tracks(2)))
    catalog.search_results["abc"] = SearchResults(tracks=tuple(tracks(5, start=100)))
    type_and_wait(page, clock, "ab")
    type_and_wait(page, clock, "abc")
    assert loader.requests == [("search", 1), ("search", 2)]
    loader.flush(reverse=reverse)  # reverse: ответ на «ab» приходит позже «abc»
    pump(page, loader)
    assert page.tracks.model().rowCount() == 5
    assert page.tracks.model().index(0, 1).data() == "Song 100"
    # Второй рубеж: даже если результат старого поколения дошёл до страницы, он игнорируется.
    from neurowave.ui.data.loader import LoadResult

    page.apply(LoadResult("search", 1, PageState.ready(tracks(2))))
    assert page.tracks.model().rowCount() == 5


def test_search_stale_answer_with_real_threads(core) -> None:
    from neurowave.ui.pages.search import SearchPage

    _, model = core
    clock = Clock()
    catalog = FakeCatalog()
    catalog.search_results["ab"] = SearchResults(tracks=tuple(tracks(2)))
    catalog.search_results["abc"] = SearchResults(tracks=tuple(tracks(4, start=50)))
    gate = threading.Event()
    done_ab = threading.Event()
    original = catalog.search

    def slow_search(text: str, limit: int = 30) -> SearchResults:
        if text == "ab":
            assert gate.wait(5)
        try:
            return original(text, limit)
        finally:
            if text == "ab":
                done_ab.set()

    catalog.search = slow_search  # type: ignore[method-assign]
    loader = Loader(max_workers=2)
    page = SearchPage(model, guarded_direct, catalog, loader, clock=clock)  # type: ignore[arg-type]
    try:
        type_and_wait(page, clock, "ab")
        type_and_wait(page, clock, "abc")
        deadline = time.monotonic() + 5
        while page.area.status is PageStatus.LOADING and time.monotonic() < deadline:
            pump(page, loader)
            time.sleep(0.005)
        assert page.tracks.model().rowCount() == 4
        gate.set()
        assert done_ab.wait(5)
        deadline = time.monotonic() + 0.3
        while time.monotonic() < deadline:
            pump(page, loader)
            time.sleep(0.005)
        assert page.tracks.model().rowCount() == 4  # поздний «ab» отброшен
    finally:
        gate.set()
        loader.close()
        page.widget.deleteLater()


def test_search_empty_query_clears_and_drops_inflight(make_page) -> None:
    page, loader, catalog, clock = make_search(make_page, ManualLoader())
    catalog.search_results["abc"] = SearchResults(tracks=tuple(tracks(3)))
    type_and_wait(page, clock, "abc")
    loader.flush()
    pump(page, loader)
    assert page.tracks.model().rowCount() == 3
    type_and_wait(page, clock, "abc ")  # пробелы нормализуются: тот же запрос не повторяется
    assert loader.requests == [("search", 1)]
    type_and_wait(page, clock, "abd")
    type_and_wait(page, clock, "   ")  # пустой запрос, пока «abd» в полёте
    assert page.tracks.model().rowCount() == 0
    assert page.area.status is PageStatus.EMPTY
    loader.flush()
    pump(page, loader)
    assert page.area.status is PageStatus.EMPTY
    assert page.tracks.model().rowCount() == 0


def test_search_playlist_opens_in_playlists_and_artists_have_hint(make_page) -> None:
    opened: list[NamedRef] = []
    page, loader, catalog, clock = make_search(make_page, ManualLoader(auto=True), open_playlist=opened.append)
    ref = NamedRef("p1", "Плейлист", "3 трека")
    catalog.search_results["abc"] = SearchResults(
        tracks=tuple(tracks(1)), artists=(NamedRef("a1", "Исполнитель"),), playlists=(ref,)
    )
    type_and_wait(page, clock, "abc")
    pump(page, loader)
    page.playlists.itemClicked.emit(page.playlists.item(0))
    assert opened == [ref]
    assert "позже" in page.artists.item(0).toolTip()


# --- окно: Ctrl+F, верхняя панель ----------------------------------------
def test_ctrl_f_focuses_page_search_field(make_window) -> None:
    from PySide6.QtGui import QKeySequence
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    window = make_window(FakeCatalog())
    window.resize(1200, 800)
    window.show()
    window.activateWindow()
    QApplication.processEvents()
    page = window._music_pages["search"]
    QTest.keySequence(window, QKeySequence(QKeySequence.StandardKey.Find))
    QApplication.processEvents()
    assert window._nav_buttons["search"].isChecked()
    assert QApplication.focusWidget() is page.field


def test_topbar_search_opens_search_page_with_text(make_window) -> None:
    window = make_window(FakeCatalog())
    topbar_search = window._topbar.search
    assert topbar_search.isEnabled()
    assert "UI-02" not in topbar_search.placeholderText()
    topbar_search.setText("queen")
    page = window._music_pages["search"]
    assert page.field.text() == "queen"
    assert window._nav_buttons["search"].isChecked()
    page.field.setText("queen b")
    assert topbar_search.text() == "queen b"  # поля связаны в обе стороны


# --- медиатека ------------------------------------------------------------
def make_library(make_page, loader=None, catalog=None):
    from neurowave.ui.pages.library import LibraryPage

    catalog = catalog if catalog is not None else FakeCatalog()
    page, page_loader = make_page(LibraryPage, catalog=catalog, loader=loader)
    return page, page_loader, catalog


def test_library_loading_ready_empty(make_page) -> None:
    page, loader, catalog = make_library(make_page, ManualLoader())
    assert page.area.status is PageStatus.LOADING
    page.on_show()
    assert page.area.status is PageStatus.LOADING
    catalog.values["liked"] = tracks(4)
    loader.flush()
    pump(page, loader)
    assert page.area.status is PageStatus.READY
    assert page.table.model().rowCount() == 4
    catalog.values["liked"] = []
    page.refresh_button.click()
    loader.flush()
    pump(page, loader)
    assert page.area.status is PageStatus.EMPTY
    assert "медиатеке" in page.area.state.message


@pytest.mark.parametrize(("error", "status", "retry"), ERROR_CASES)
def test_library_error_states_hide_secret(make_page, error, status, retry) -> None:
    page, loader, catalog = make_library(make_page, ManualLoader(auto=True))
    catalog.errors["liked"] = error
    page.on_show()
    pump(page, loader)
    assert page.area.status is status
    assert (not page.area.status_view.retry_button.isHidden()) is retry
    assert not any("SECRET" in text for text in texts_of(page.widget))


def test_library_requests_once_on_first_show(make_page) -> None:
    page, loader, catalog = make_library(make_page, ManualLoader())
    page.on_show()
    page.on_show()
    assert len(loader.requests) == 1
    page.refresh_button.click()
    assert len(loader.requests) == 2


def test_library_without_catalog_is_unsupported_with_disabled_refresh(make_page) -> None:
    from neurowave.ui.pages.library import LibraryPage

    page, _ = make_page(LibraryPage, catalog=None)
    assert page.area.status is PageStatus.UNSUPPORTED
    assert page.refresh_button.isEnabled() is False
    assert page.refresh_button.toolTip()


def test_library_retry_button_reloads(make_page) -> None:
    page, loader, catalog = make_library(make_page, ManualLoader(auto=True))
    catalog.errors["liked"] = NetworkError("x")
    page.on_show()
    pump(page, loader)
    assert page.area.status is PageStatus.OFFLINE
    del catalog.errors["liked"]
    catalog.values["liked"] = tracks(2)
    page.area.status_view.retry_button.click()
    pump(page, loader)
    assert page.area.status is PageStatus.READY


def test_library_filter_and_sort(make_page) -> None:
    from neurowave.ui.components.track_table import COL_ARTIST
    from PySide6.QtCore import Qt

    page, loader, catalog = make_library(make_page, ManualLoader(auto=True))
    catalog.values["liked"] = [
        make_track(1, title="Alpha", artists=("Zed",), album="One"),
        make_track(2, title="Beta", artists=("Abba",), album="Two"),
        make_track(3, title="Gamma", artists=("Moby",), album="Alpha Land"),
    ]
    page.on_show()
    pump(page, loader)
    assert page.table.horizontalHeader().sectionsClickable()
    page.filter.setText("alpha")  # название или альбом, без учёта регистра
    assert [t.id for t in page.table.displayed_tracks()] == ["1", "3"]
    page.filter.setText("abba")  # исполнитель
    assert [t.id for t in page.table.displayed_tracks()] == ["2"]
    page.filter.setText("нет такого")
    assert page.table.displayed_tracks() == ()
    assert not page.no_match.isHidden()
    page.filter.setText("")
    assert page.no_match.isHidden()
    page.table.sortByColumn(COL_ARTIST, Qt.SortOrder.AscendingOrder)
    assert [t.artists[0] for t in page.table.displayed_tracks()] == ["Abba", "Moby", "Zed"]
    page.table.sortByColumn(COL_ARTIST, Qt.SortOrder.DescendingOrder)
    assert [t.artists[0] for t in page.table.displayed_tracks()] == ["Zed", "Moby", "Abba"]


def test_library_play_here_uses_displayed_order(make_page, core) -> None:
    from neurowave.ui.components.track_table import COL_ARTIST
    from PySide6.QtCore import Qt

    player, model = core
    page, loader, catalog = make_library(make_page, ManualLoader(auto=True))
    catalog.values["liked"] = [make_track(1, artists=("Zed",)), make_track(2, artists=("Abba",))]
    page.on_show()
    pump(page, loader)
    page.table.sortByColumn(COL_ARTIST, Qt.SortOrder.AscendingOrder)
    page.table.doubleClicked.emit(page.table.model().index(0, 0))
    assert model.dispatcher.wait_idle(3)
    assert [t.id for t in player.queue.items] == ["2", "1"]
    assert player.queue.position == 0


# --- главная --------------------------------------------------------------
def test_home_recent_states(make_page) -> None:
    from neurowave.ui.pages.home import RECENT_EMPTY, HomePage

    catalog = FakeCatalog()
    loader = ManualLoader()
    page, loader = make_page(HomePage, catalog=catalog, loader=loader)
    assert page.recent_area.status is PageStatus.LOADING
    page.on_show()
    catalog.values["recent"] = tracks(3)
    loader.flush()
    pump(page, loader)
    assert page.recent_area.status is PageStatus.READY
    assert page.recent.model().rowCount() == 3
    catalog.values["recent"] = []
    page.on_show()
    loader.flush()
    pump(page, loader)
    assert page.recent_area.status is PageStatus.EMPTY
    assert page.recent_area.state.message == RECENT_EMPTY
    catalog.errors["recent"] = RuntimeError(SECRET)
    page.on_show()
    loader.flush()
    pump(page, loader)
    assert page.recent_area.status is PageStatus.ERROR
    assert not any("SECRET" in text for text in texts_of(page.widget))


def test_home_without_catalog_is_unsupported_and_keeps_hero(make_page) -> None:
    from neurowave.ui.pages.home import HomePage

    page, _ = make_page(HomePage, catalog=None)
    assert page.recent_area.status is PageStatus.UNSUPPORTED
    assert "Волна ещё не запущена" in texts_of(page.widget)


@pytest.mark.parametrize(("error", "status", "retry"), ERROR_CASES)
def test_home_error_mapping(make_page, error, status, retry) -> None:
    from neurowave.ui.pages.home import HomePage

    catalog = FakeCatalog()
    catalog.errors["recent"] = error
    page, loader = make_page(HomePage, catalog=catalog, loader=ManualLoader(auto=True))
    page.on_show()
    pump(page, loader)
    assert page.recent_area.status is status


# --- волна ----------------------------------------------------------------
def make_wave(make_page, loader=None, catalog=None):
    from neurowave.ui.pages.wave import WavePage

    catalog = catalog if catalog is not None else FakeCatalog()
    page, page_loader = make_page(WavePage, catalog=catalog, loader=loader)
    return page, page_loader, catalog


def test_wave_ready_follows_wave_active(make_page, core) -> None:
    from neurowave.ui.pages.wave import WAVE_OFF, WAVE_ON

    _, model = core
    page, loader, catalog = make_wave(make_page, ManualLoader(auto=True))
    assert page.page_state.status is PageStatus.LOADING
    assert page.start_button.isEnabled() is False
    page.on_show()
    pump(page, loader)
    assert page.page_state.status is PageStatus.READY
    assert "Тестовый сервис" in page.source.text()
    page.update_state(UiState(wave_active=False))
    assert page.status.text() == WAVE_OFF
    assert page.start_button.isEnabled() and not page.skip_button.isEnabled()
    page.update_state(UiState(wave_active=True))
    assert page.status.text() == WAVE_ON
    assert page.skip_button.isEnabled()


def test_wave_buttons_reach_core(make_page, core) -> None:
    player, model = core
    page, loader, catalog = make_wave(make_page, ManualLoader(auto=True))
    page.on_show()
    pump(page, loader)
    page.start_button.click()
    assert model.dispatcher.wait_idle(3)
    assert player.wave_active is True
    page.update_state(model.snapshot())
    assert page.skip_button.isEnabled()
    before = player.current_track
    page.skip_button.click()
    assert model.dispatcher.wait_idle(3)
    assert player.current_track != before


def test_wave_empty_error_unsupported(make_page) -> None:
    page, loader, catalog = make_wave(make_page, ManualLoader(auto=True))
    catalog.values["wave_source"] = ""
    page.on_show()
    pump(page, loader)
    assert page.page_state.status is PageStatus.EMPTY
    catalog.errors["wave_source"] = RuntimeError(SECRET)
    page.reload()
    pump(page, loader)
    assert page.page_state.status is PageStatus.ERROR
    assert not any("SECRET" in text for text in texts_of(page.widget))
    catalog.errors["wave_source"] = CapabilityMissing("«Тестовый сервис» не даёт персональный поток")
    page.reload()
    pump(page, loader)
    assert page.page_state.status is PageStatus.UNSUPPORTED
    # Кнопки не прячутся: они на месте, выключены, причина в подсказке.
    assert page.start_button.isEnabled() is False
    assert "персональный" in page.start_button.toolTip()
    assert page.note.text().startswith("Рекомендации подбирает сервис")


def test_wave_without_catalog_is_unsupported(make_page) -> None:
    from neurowave.ui.pages.wave import WavePage

    page, _ = make_page(WavePage, catalog=None)
    assert page.page_state.status is PageStatus.UNSUPPORTED


def test_gateway_wave_source_needs_capability() -> None:
    from tests.test_ui_catalog import BareAdapter

    assert CatalogGateway(FakeAdapter()).wave_source() == "Сервис"
    with pytest.raises(CapabilityMissing):
        CatalogGateway(BareAdapter()).wave_source()


# --- плейлисты ------------------------------------------------------------
def make_playlists(make_page, loader=None, catalog=None):
    from neurowave.ui.pages.playlists import PlaylistsPage

    catalog = catalog if catalog is not None else FakeCatalog()
    page, page_loader = make_page(PlaylistsPage, catalog=catalog, loader=loader)
    return page, page_loader, catalog


def test_playlists_ready_tracks_and_play_all(make_page, core) -> None:
    player, model = core
    page, loader, catalog = make_playlists(make_page, ManualLoader(auto=True))
    ref = NamedRef("p1", "Дорога", "3 трека")
    catalog.values["playlists"] = [ref, NamedRef("p2", "Работа")]
    catalog.playlist_tracks_by_id["p1"] = tracks(3, start=20)
    page.on_show()
    pump(page, loader)
    assert page.list_area.status is PageStatus.READY
    assert page.refs.count() == 2
    assert page.tracks_area.status is PageStatus.EMPTY  # «Выберите плейлист слева»
    assert page.play_all.isEnabled() is False
    page.refs.itemClicked.emit(page.refs.item(0))
    pump(page, loader)
    assert page.tracks_area.status is PageStatus.READY
    assert page.title.full_text() == "Дорога"
    assert page.play_all.isEnabled()
    page.play_all.click()
    assert model.dispatcher.wait_idle(3)
    assert [t.id for t in player.queue.items] == ["20", "21", "22"]


def test_playlists_edit_buttons_disabled_with_hint(make_page) -> None:
    page, loader, catalog = make_playlists(make_page, ManualLoader(auto=True))
    assert [b.text() for b in page.edit_buttons] == ["Создать", "Переименовать", "Удалить"]
    for button in page.edit_buttons:
        assert button.isEnabled() is False
        assert "не поддерживается" in button.toolTip()


def test_playlists_empty_list_and_empty_playlist(make_page) -> None:
    page, loader, catalog = make_playlists(make_page, ManualLoader(auto=True))
    page.on_show()
    pump(page, loader)
    assert page.list_area.status is PageStatus.EMPTY
    page.open_ref(NamedRef("p9", "Пустой"))
    pump(page, loader)
    assert page.tracks_area.status is PageStatus.EMPTY
    assert page.play_all.isEnabled() is False


@pytest.mark.parametrize(("error", "status", "retry"), ERROR_CASES)
def test_playlists_error_states(make_page, error, status, retry) -> None:
    page, loader, catalog = make_playlists(make_page, ManualLoader(auto=True))
    catalog.errors["playlists"] = error
    catalog.errors["playlist_tracks"] = error
    page.on_show()
    pump(page, loader)
    assert page.list_area.status is status
    page.open_ref(NamedRef("p1", "X"))
    pump(page, loader)
    assert page.tracks_area.status is status
    assert not any("SECRET" in text for text in texts_of(page.widget))


def test_playlists_without_catalog_unsupported(make_page) -> None:
    from neurowave.ui.pages.playlists import PlaylistsPage

    page, _ = make_page(PlaylistsPage, catalog=None)
    assert page.list_area.status is PageStatus.UNSUPPORTED
    assert page.tracks_area.status is PageStatus.UNSUPPORTED


def test_playlists_late_answer_for_previous_playlist_is_dropped(make_page) -> None:
    page, loader, catalog = make_playlists(make_page, ManualLoader())
    catalog.playlist_tracks_by_id["a"] = tracks(2)
    catalog.playlist_tracks_by_id["b"] = tracks(4, start=40)
    page.open_ref(NamedRef("a", "A"))
    page.open_ref(NamedRef("b", "B"))
    loader.flush(reverse=True)  # ответ на «A» приходит после «B»
    pump(page, loader)
    assert page.table.model().rowCount() == 4
    assert page.title.full_text() == "B"


# --- очередь --------------------------------------------------------------
def open_queue(make_window, core, count: int = 5):
    player, model = core
    player.play_tracks(tracks(count))
    window = make_window(FakeCatalog())
    window._nav_buttons["queue"].click()
    window._refresh()
    return window, window._music_pages["queue"], player, model


def select_row(page, row: int) -> None:
    page.list.setCurrentRow(row)


def test_queue_ready_marks_past_current_next(make_window, core) -> None:
    from neurowave.ui.theme import DEEP_SPACE

    player, model = core
    player.play_tracks(tracks(4), start=1)
    window = make_window(FakeCatalog())
    window._nav_buttons["queue"].click()
    window._refresh()
    page = window._music_pages["queue"]
    assert page.area.status is PageStatus.READY
    assert page.list.count() == 4
    muted = page.list.item(0).foreground().color().name().lower()
    current = page.list.item(1).foreground().color().name().lower()
    upcoming = page.list.item(2).foreground().style().name
    assert current == DEEP_SPACE.mint.lower()
    assert muted == DEEP_SPACE.muted.lower()
    assert current != muted
    assert upcoming == "NoBrush"  # следующие — обычным цветом
    assert page.list.item(1).font().bold()


def test_queue_empty_error_unsupported(core, qapp) -> None:
    from neurowave.ui.pages.queue import QueuePage

    class Stub:
        def __init__(self, behaviour: Any) -> None:
            self.behaviour = behaviour

        def queue_view(self):
            if isinstance(self.behaviour, BaseException):
                raise self.behaviour
            return self.behaviour

    from neurowave.player import QueueView

    page = QueuePage(Stub(QueueView((), -1, False)), guarded_direct)  # type: ignore[arg-type]
    page.render()
    assert page.area.status is PageStatus.EMPTY
    page._vm = Stub(RuntimeError(SECRET))  # type: ignore[assignment]
    page.render()
    assert page.area.status is PageStatus.ERROR
    assert not any("SECRET" in text for text in texts_of(page.widget))
    page._vm = Stub(AttributeError("queue_snapshot"))  # type: ignore[assignment]
    page.render()
    assert page.area.status is PageStatus.UNSUPPORTED
    page._vm = Stub(QueueView(tuple(tracks(2)), 0, True))  # type: ignore[assignment]
    page.render()
    assert page.area.status is PageStatus.READY
    assert not page.wave_note.isHidden()
    page.widget.deleteLater()


def test_queue_remove_and_move_change_core(make_window, core) -> None:
    window, page, player, model = open_queue(make_window, core, 5)
    select_row(page, 3)
    assert page.remove_button.isEnabled()
    page.remove_button.click()
    assert model.dispatcher.wait_idle(3)
    assert [t.id for t in player.queue.items] == ["1", "2", "3", "5"]
    window._refresh()
    select_row(page, 3)
    page.up_button.click()
    assert model.dispatcher.wait_idle(3)
    assert [t.id for t in player.queue.items] == ["1", "2", "5", "3"]
    window._refresh()
    assert page.list.currentRow() == 2  # выделение следует за треком
    page.down_button.click()
    assert model.dispatcher.wait_idle(3)
    assert [t.id for t in player.queue.items] == ["1", "2", "3", "5"]


def test_queue_current_cannot_be_removed_and_clear_upcoming(make_window, core,monkeypatch) -> None:
    from PySide6.QtWidgets import QMessageBox
    monkeypatch.setattr(QMessageBox,"question",lambda *a:QMessageBox.StandardButton.Yes)
    window, page, player, model = open_queue(make_window, core, 4)
    select_row(page, 0)  # играет первый
    assert page.remove_button.isEnabled() is False
    assert "Текущий" in page.remove_button.toolTip()
    page.clear_button.click()
    assert model.dispatcher.wait_idle(3)
    assert [t.id for t in player.queue.items] == ["1"]
    window._refresh()
    assert page.clear_button.isEnabled() is False


def test_queue_play_and_double_click(make_window, core) -> None:
    window, page, player, model = open_queue(make_window, core, 5)
    select_row(page, 2)
    page.play_button.click()
    assert model.dispatcher.wait_idle(3)
    assert player.queue.position == 2
    window._refresh()
    page.list.itemDoubleClicked.emit(page.list.item(4))
    assert model.dispatcher.wait_idle(3)
    assert player.queue.position == 4


def test_queue_stale_key_error_is_visible_and_queue_intact(make_window, core) -> None:
    window, page, player, model = open_queue(make_window, core, 5)
    select_row(page, 3)
    player.move(3, 1, player.queue.items[3].key)  # очередь изменилась за спиной у страницы
    before = [t.id for t in player.queue.items]
    page.remove_button.click()
    assert model.dispatcher.wait_idle(3)
    window._refresh()
    assert "Очередь изменилась" in window._status.text()
    assert [t.id for t in player.queue.items] == before


def test_queue_render_skips_unchanged_snapshot(make_window, core) -> None:
    window, page, player, model = open_queue(make_window, core, 5)
    select_row(page, 2)
    item = page.list.item(2)
    window._refresh()
    window._refresh()
    assert page.list.item(2) is item  # список не перестраивался
    assert page.list.currentRow() == 2


def test_queue_not_polled_when_page_closed(make_window, core) -> None:
    player, model = core
    player.play_tracks(tracks(3))
    window = make_window(FakeCatalog())
    calls: list[int] = []
    original = model.queue_view
    model.queue_view = lambda: (calls.append(1), original())[1]  # type: ignore[method-assign]
    window._refresh()
    assert calls == []
    window._nav_buttons["queue"].click()
    assert calls != []


def test_refresh_with_500_track_queue_is_fast(make_window, core) -> None:
    window, page, player, model = open_queue(make_window, core, 500)
    assert page.list.count() == 500
    start = time.perf_counter()
    for _ in range(50):
        window._refresh()
    assert time.perf_counter() - start < 1.0


# --- окно и данные --------------------------------------------------------
def test_catalog_runs_only_in_loader_threads(make_window) -> None:
    from PySide6.QtWidgets import QApplication

    catalog = FakeCatalog()
    catalog.values["liked"] = tracks(3)
    catalog.values["recent"] = tracks(2)
    loader = Loader(max_workers=2)
    try:
        # Окно с настоящими потоками загрузчика (не ручным).
        window = make_window(catalog, loader)
        window._nav_buttons["library"].click()
        deadline = time.monotonic() + 5
        library = window._music_pages["library"]
        while library.area.status is PageStatus.LOADING and time.monotonic() < deadline:
            window._drain_pages()
            QApplication.processEvents()
            time.sleep(0.005)
        assert library.area.status is PageStatus.READY
        assert catalog.calls
        assert all(thread.startswith("neurowave-ui-load") for _, thread in catalog.calls)
    finally:
        loader.close()


def test_sections_ready_and_stages() -> None:
    from neurowave.ui.navigation import SECTIONS, section

    ready = {item.id for item in SECTIONS if item.ready}
    assert {"home", "wave", "search", "library", "playlists", "queue", "soundlab"} <= ready
    assert section("favorites").ready is True  # UI-02c: страница «Избранное» готова
    assert section("podcasts").stage == "после беты"
    ids = [item.id for item in SECTIONS]
    assert ids.index("queue") == ids.index("playlists") + 1
    assert section("queue").group == "music" and section("queue").icon == "≡"


def test_placeholder_texts_for_stub_sections(make_window) -> None:
    window = make_window(FakeCatalog())
    window._nav_buttons["usb"].click()
    page = window._pages.currentWidget()
    assert window._nav_buttons["usb"].isHidden()
    assert all("UI-06" not in text for text in texts_of(page))
    window._nav_buttons["podcasts"].click()
    page = window._pages.currentWidget()
    assert window._nav_buttons["podcasts"].isHidden()
    assert all("после беты" not in text for text in texts_of(page))


def test_no_secret_in_any_label_after_failures(make_window) -> None:
    catalog = FakeCatalog()
    for name in ("recent", "liked", "playlists", "search", "wave_source"):
        catalog.errors[name] = ApiError(SECRET)
    window = make_window(catalog)
    for section_id in ("wave", "library", "playlists", "home"):
        window._nav_buttons[section_id].click()
        window._drain_pages()
    window._music_pages["search"].set_query("x")
    window._refresh()
    assert not any("SECRET" in text for text in texts_of(window))


# --- архитектура ----------------------------------------------------------
def _catalog_access_outside_loader(path: Path) -> list[int]:
    """Строки, где к ``catalog``/``vm.player`` обращаются не из лямбды ``loader.request``."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    allowed: set[int] = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "request"
            and isinstance(node.func.value, (ast.Name, ast.Attribute))
        ):
            for arg in [*node.args, *(kw.value for kw in node.keywords)]:
                if isinstance(arg, ast.Lambda):
                    allowed.update(id(inner) for inner in ast.walk(arg))
    bad: list[int] = []

    def is_gateway(value: ast.AST) -> bool:
        if isinstance(value, ast.Name):
            return value.id == "catalog"
        return isinstance(value, ast.Attribute) and value.attr in ("_catalog", "catalog")

    def is_player(value: ast.AST) -> bool:
        return (
            isinstance(value, ast.Attribute)
            and value.attr == "player"
            and isinstance(value.value, (ast.Name, ast.Attribute))
        )

    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and (is_gateway(node.value) or is_player(node.value) or is_player(node)):
            if id(node) not in allowed:
                bad.append(node.lineno)
    return sorted(set(bad))


def test_pages_and_components_do_not_call_catalog_or_player_in_gui_thread() -> None:
    files = sorted((UI / "pages").glob("*.py")) + sorted((UI / "components").glob("*.py"))
    assert len(files) >= 12
    for path in files:
        assert _catalog_access_outside_loader(path) == [], f"{path.name}: обращение к catalog/player вне loader.request"


def test_architecture_check_catches_violation(tmp_path) -> None:
    bad = tmp_path / "bad.py"
    bad.write_text(
        "class P:\n"
        "    def f(self, catalog, loader):\n"
        "        catalog.liked()\n"
        "        loader.request('k', lambda: catalog.liked(), 'x')\n"
        "        self._vm.player.stop()\n",
        encoding="utf-8",
    )
    assert _catalog_access_outside_loader(bad) == [3, 5]


def test_wave_feedback_targets_clicked_track_once(make_page, qapp) -> None:
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    from neurowave.ui.components.track_table import COL_SOURCE

    sent = []

    class FeedbackCatalog(FakeCatalog):
        def can_dislike_wave(self):
            return True

        def dislike_wave(self, track):
            sent.append(track.key)
            return ["Отзыв отправлен"]

    page, loader, _ = make_wave(make_page, ManualLoader(), FeedbackCatalog())
    page.on_show()
    loader.flush()
    pump(page, loader)
    first, second = tracks(2)
    page.update_state(UiState(wave_active=True, track=first))
    page.update_state(UiState(wave_active=True, track=second))
    page.widget.resize(1100, 650)
    page.widget.show()
    qapp.processEvents()
    table = page.history
    table.selectRow(0)
    cell = table.visualRect(table.model().index(1, COL_SOURCE))
    pos = cell.center() + QPoint(24, 0)
    for _ in range(2):
        QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, pos=pos)
    assert not sent
    loader.flush()
    pump(page, loader)
    assert sent == [first.key]
    assert table.feedback_enabled
    page.update_state(UiState(wave_active=False))
    assert not table.feedback_enabled


def test_shelf_genres_group_filter_and_play(make_page, core):
    from dataclasses import replace

    player, model = core
    page, loader, catalog = make_library(make_page, ManualLoader(auto=True))
    catalog.values["liked"] = [replace(make_track(i), genre=g) for i, g in
                               enumerate(("Рок", "рок", None, "Электроника"), 1)]
    page.on_show()
    pump(page, loader)
    page.group.setCurrentText("Жанры")
    assert sorted(map(len, page.shelf.groups.values())) == [1, 1, 2]
    page.filter.setText("РОК")
    assert [t.id for t in page.table.displayed_tracks()] == ["1", "2"]
    page.shelf.activated.emit(page.table.model().index(0, 0))
    assert model.dispatcher.wait_idle(3)
    assert [t.id for t in player.queue.items] == ["1", "2"]
