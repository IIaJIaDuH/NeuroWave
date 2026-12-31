"""UI-02d, часть B: обложки в окне (Qt offscreen, без сети и без настоящих картинок).

Картинки синтетические: их рисует ``QImage`` (заливка и градиент). Загрузка идёт
через настоящий ``Loader`` или его ручной двойник, сеть заменена фейковым
``fetch``.
"""

from __future__ import annotations

import ast
import os
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

pytest.importorskip("PySide6.QtWidgets", reason="нет PySide6")

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QSize, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from neurowave.audio import NullBackend  # noqa: E402
from neurowave.config import Settings  # noqa: E402
from neurowave.dispatcher import CommandDispatcher  # noqa: E402
from neurowave.player import PlayerService  # noqa: E402
from neurowave.ui.data.loader import THREAD_PREFIX, Loader  # noqa: E402
from neurowave.ui.state import UiPreferences  # noqa: E402
from neurowave.ui.viewmodel import PlayerViewModel  # noqa: E402
from tests.conftest import FakeAdapter, make_track  # noqa: E402
from tests.test_ui_music_pages import ManualLoader, guarded_direct  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
UI = ROOT / "src" / "neurowave" / "ui"


def png(color: str, side: int = 64, gradient: bool = False) -> bytes:
    """Синтетическая картинка: заливка или вертикальный градиент."""
    image = QImage(side, side, QImage.Format.Format_RGB32)
    image.fill(QColor(color))
    if gradient:
        painter = QPainter(image)
        shade = QLinearGradient(0, 0, 0, side)
        shade.setColorAt(0, QColor(color))
        shade.setColorAt(1, QColor("#000000"))
        painter.fillRect(0, 0, side, side, shade)
        painter.end()
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    buffer.close()
    return bytes(data.data())


def marker(number: int) -> str:
    return f"https://avatars.yandex.net/get/c{number}/%%"


def small(number: int) -> str:
    return f"https://avatars.yandex.net/get/c{number}/200x200"


def large(number: int) -> str:
    return f"https://avatars.yandex.net/get/c{number}/400x400"


class FakeFetcher:
    """Двойник ``CoverFetcher``: считает вызовы, помнит поток, не ходит в сеть."""

    def __init__(self, images: dict[str, bytes | None] | None = None, default: bytes | None = None) -> None:
        self.images = images or {}
        self.default = default
        self.calls: list[str] = []
        self.threads: list[str] = []
        self.gate: threading.Event | None = None

    def fetch(self, url: str) -> bytes | None:
        self.calls.append(url)
        self.threads.append(threading.current_thread().name)
        if self.gate is not None:
            self.gate.wait(5)
        return self.images.get(url, self.default)


def drain_into(service: Any, loader: Loader) -> None:
    for result in loader.drain():
        if service.handles(result.key):
            service.apply(result)


def run_one(loader: ManualLoader, index: int) -> None:
    key, generation, fn, action, empty = loader.pending.pop(index)
    loader._run(key, generation, fn, action, empty)


def process() -> None:
    QApplication.processEvents()


@pytest.fixture(scope="module")
def qapp():
    yield QApplication.instance() or QApplication([])


@pytest.fixture
def loader(qapp):
    made = ManualLoader()
    yield made
    made.close()


def make_service(loader: Loader, fetcher: Any, **kwargs: Any) -> Any:
    from neurowave.ui.components.cover import CoverService

    return CoverService(loader, fetcher, **kwargs)


# --- сервис: загрузка, повторы, декодирование -----------------------------------------
def test_service_decodes_in_gui_thread_and_caches(qapp, loader) -> None:
    fetcher = FakeFetcher({small(1): png("#ff0000")})
    service = make_service(loader, fetcher)
    ready: list[str] = []
    service.ready.connect(ready.append)
    assert service.peek(small(1)) is None
    assert service.request(small(1)) is True
    loader.flush()
    drain_into(service, loader)
    assert ready == [small(1)]
    pixmap = service.peek(small(1))
    assert pixmap is not None and not pixmap.isNull()
    assert service.request(small(1)) is False  # уже в памяти: загрузки нет
    assert fetcher.calls == [small(1)]


def test_service_duplicate_request_is_one_load(qapp, loader) -> None:
    service = make_service(loader, FakeFetcher({small(1): png("#00ff00")}))
    assert service.request(small(1)) is True
    assert service.request(small(1)) is False
    assert service.request(small(1)) is False
    assert loader.requests == [(f"cover:{small(1)}", 1)]
    assert service.pending_count == 1


@pytest.mark.parametrize("payload", [b"", b"<html>not an image</html>", b"\x89PNG\r\n\x1a\ntruncated"])
def test_service_broken_or_empty_image_is_placeholder(qapp, loader, payload) -> None:
    service = make_service(loader, FakeFetcher({small(1): payload}))
    ready: list[str] = []
    service.ready.connect(ready.append)
    service.request(small(1))
    loader.flush()
    drain_into(service, loader)
    assert ready == [small(1)]  # закончилось, но картинки нет
    assert service.peek(small(1)) is None


def test_service_failure_is_not_retried_at_once_but_later(qapp, loader) -> None:
    now = {"t": 100.0}
    fetcher = FakeFetcher(default=None)
    service = make_service(loader, fetcher, clock=lambda: now["t"])
    service.request(small(1))
    loader.flush()
    drain_into(service, loader)
    assert service.request(small(1)) is False  # недавний отказ: без нового запроса
    now["t"] += 120
    assert service.request(small(1)) is True  # через минуту сеть могла вернуться
    assert len(loader.requests) == 2


def test_service_without_fetcher_never_requests(qapp, loader) -> None:
    service = make_service(loader, None)
    assert service.request(small(1)) is False
    assert loader.requests == []
    assert service.peek(small(1)) is None


def test_service_lru_evicts_oldest(qapp, loader) -> None:
    service = make_service(loader, FakeFetcher(default=png("#123456")), limit=3)
    for number in (1, 2, 3):
        service.request(small(number))
    loader.flush()
    drain_into(service, loader)
    assert service.peek(small(1)) is not None  # обращение освежает запись
    service.request(small(4))
    loader.flush()
    drain_into(service, loader)
    assert service.peek(small(2)) is None  # самая давняя
    assert service.peek(small(1)) is not None and service.peek(small(4)) is not None


def test_service_downscales_huge_image(qapp, loader) -> None:
    service = make_service(loader, FakeFetcher({small(1): png("#abcdef", side=2000)}))
    service.request(small(1))
    loader.flush()
    drain_into(service, loader)
    pixmap = service.peek(small(1))
    assert pixmap is not None and max(pixmap.width(), pixmap.height()) <= 512


def test_gui_does_not_wait_for_fetch_and_fetch_runs_in_loader_thread(qapp) -> None:
    real = Loader(max_workers=1)
    fetcher = FakeFetcher({small(1): png("#ff00ff")})
    fetcher.gate = threading.Event()
    service = make_service(real, fetcher)
    try:
        started = time.perf_counter()
        service.request(small(1))
        assert time.perf_counter() - started < 0.2  # fetch заблокирован, а request вернулся
        fetcher.gate.set()
        deadline = time.monotonic() + 5
        while service.peek(small(1)) is None and time.monotonic() < deadline:
            drain_into(service, real)
            time.sleep(0.01)
        assert service.peek(small(1)) is not None
        assert fetcher.threads and all(name.startswith(THREAD_PREFIX) for name in fetcher.threads)
        assert threading.current_thread().name not in fetcher.threads
    finally:
        fetcher.gate.set()
        real.close()


# --- CoverView ------------------------------------------------------------------------------
def center(view: Any) -> QColor:
    image = view.pixmap().toImage()
    return image.pixelColor(image.width() // 2, image.height() // 2)


def test_view_placeholder_then_image_same_size(qapp, loader) -> None:
    from neurowave.ui.components.cover import CoverView

    service = make_service(loader, FakeFetcher({small(1): png("#ff0000", gradient=True)}))
    view = CoverView(56, service=service)
    assert view.text() == "♪" and view.state == "empty"
    assert (view.width(), view.height()) == (56, 56)
    view.show_track(make_track(1, cover_url=marker(1)))
    assert view.state == "loading" and view.text() == "♪"
    loader.flush()
    drain_into(service, loader)
    process()
    assert view.state == "image" and view.text() == ""
    assert (view.width(), view.height()) == (56, 56)  # размер не прыгает
    assert view.pixmap().deviceIndependentSize().toSize() == QSize(56, 56)
    assert center(view).red() > 100


def test_view_track_without_cover_is_placeholder_and_no_request(qapp, loader) -> None:
    from neurowave.ui.components.cover import CoverView

    service = make_service(loader, FakeFetcher())
    view = CoverView(56, service=service)
    view.show_track(make_track(1))
    view.show_track(None)
    assert view.state == "empty" and view.text() == "♪"
    assert loader.requests == []


def test_view_change_track_replaces_cover_and_drops_old_one(qapp, loader) -> None:
    from neurowave.ui.components.cover import CoverView

    service = make_service(loader, FakeFetcher({small(1): png("#ff0000"), small(2): png("#0000ff")}))
    view = CoverView(56, service=service)
    view.show_track(make_track(1, cover_url=marker(1)))
    loader.flush()
    drain_into(service, loader)
    assert center(view).red() > 200
    view.show_track(make_track(2, cover_url=marker(2)))
    assert view.state == "loading"  # старая обложка не висит под новым треком
    loader.flush()
    drain_into(service, loader)
    assert center(view).blue() > 200 and center(view).red() < 50
    view.show_track(make_track(1, cover_url=marker(1)))  # уже в памяти: сразу
    assert view.state == "image" and center(view).red() > 200


def test_late_reply_for_previous_track_does_not_overwrite_new(qapp, loader) -> None:
    from neurowave.ui.components.cover import CoverView

    service = make_service(loader, FakeFetcher({small(1): png("#ff0000"), small(2): png("#0000ff")}))
    view = CoverView(56, service=service)
    view.show_track(make_track(1, cover_url=marker(1)))
    view.show_track(make_track(2, cover_url=marker(2)))
    assert len(loader.pending) == 2
    run_one(loader, 0)  # пришёл ответ для трека 1, а на экране уже трек 2
    drain_into(service, loader)
    assert view.state == "loading" and view.text() == "♪"
    run_one(loader, 0)
    drain_into(service, loader)
    assert view.state == "image" and center(view).blue() > 200


def test_late_reply_reverse_order(qapp, loader) -> None:
    from neurowave.ui.components.cover import CoverView

    service = make_service(loader, FakeFetcher({small(1): png("#ff0000"), small(2): png("#0000ff")}))
    view = CoverView(56, service=service)
    view.show_track(make_track(1, cover_url=marker(1)))
    view.show_track(make_track(2, cover_url=marker(2)))
    loader.flush(reverse=True)  # трек 2 отвечает первым, трек 1 — последним
    drain_into(service, loader)
    assert center(view).blue() > 200 and center(view).red() < 50


def test_view_without_network_stays_placeholder(qapp, loader) -> None:
    from neurowave.ui.components.cover import CoverView

    service = make_service(loader, FakeFetcher(default=None))
    view = CoverView(56, service=service)
    view.show_track(make_track(1, cover_url=marker(1)))
    loader.flush()
    drain_into(service, loader)
    assert view.state == "failed" and view.text() == "♪"
    assert (view.width(), view.height()) == (56, 56)


def test_view_large_requests_large_url(qapp, loader) -> None:
    from neurowave.ui.components.cover import COVER_SIZE_LARGE, CoverView

    service = make_service(loader, FakeFetcher({large(1): png("#00ffff")}))
    view = CoverView(400, request_size=COVER_SIZE_LARGE, service=service)
    view.show_track(make_track(1, cover_url=marker(1)))
    assert loader.requests == [(f"cover:{large(1)}", 1)]
    loader.flush()
    drain_into(service, loader)
    assert view.state == "image" and (view.width(), view.height()) == (400, 400)


def test_view_local_file_url_is_shared_between_sizes(qapp, loader) -> None:
    from neurowave.ui.components.cover import COVER_SIZE_LARGE, CoverView

    url = "file:///music/Album/cover.jpg"
    service = make_service(loader, FakeFetcher({url: png("#336699")}))
    first = CoverView(56, service=service)
    second = CoverView(400, request_size=COVER_SIZE_LARGE, service=service)
    track = make_track(1, cover_url=url)
    first.show_track(track)
    second.show_track(track)
    assert len(loader.requests) == 1  # без маркера «%%» адрес один и тот же
    loader.flush()
    drain_into(service, loader)
    assert first.state == "image" and second.state == "image"


# --- таблица -----------------------------------------------------------------------------------
def covered_tracks(count: int, shared: int | None = None) -> list[Any]:
    return [
        make_track(number, cover_url=marker(shared if shared is not None else number))
        for number in range(1, count + 1)
    ]


@pytest.fixture
def table_rig(qapp, tmp_path, monkeypatch):
    from neurowave.ui.components.track_table import TrackTable

    monkeypatch.setenv("NEUROWAVE_HOME", str(tmp_path))
    backend = NullBackend()
    backend.is_running = True
    player = PlayerService(adapter=FakeAdapter(), backend=backend, settings=Settings(), prefetch=False)
    model = PlayerViewModel(player, dispatcher=CommandDispatcher())
    made: list[Any] = []

    def build(tracks: list[Any], fetcher: Any | None = None, service_on: bool = True) -> SimpleNamespace:
        loader = ManualLoader()
        fetcher = fetcher if fetcher is not None else FakeFetcher(default=png("#22aa22", gradient=True))
        service = make_service(loader, fetcher)
        table = TrackTable(model, guarded_direct, sortable=True)
        if service_on:
            table.set_covers(service)
        table.resize(700, 400)
        table.show()
        table.set_tracks(tracks)
        process()
        rig = SimpleNamespace(table=table, loader=loader, service=service, fetcher=fetcher)
        made.append(rig)
        return rig

    yield build
    for rig in made:
        rig.table.close()
        rig.table.deleteLater()
        rig.loader.close()
    process()
    model.close()


def visible_rows(table: Any) -> tuple[int, int]:
    top = table.rowAt(0)
    bottom = table.rowAt(table.viewport().height() - 1)
    return top, bottom


def requested_urls(loader: ManualLoader) -> list[str]:
    return [key.removeprefix("cover:") for key, _gen in loader.requests]


def test_table_requests_only_visible_rows(table_rig) -> None:
    rig = table_rig(covered_tracks(5000))
    rig.table.request_visible_covers()
    top, bottom = visible_rows(rig.table)
    assert top == 0 and bottom > 0
    expected = [small(number) for number in range(1, bottom + 2)]
    assert requested_urls(rig.loader) == expected
    assert len(expected) < 40  # из 5000 строк — только то, что на экране
    assert len(rig.loader.requests) < 5000 // 50


def test_table_scroll_requests_new_rows_without_duplicates(table_rig) -> None:
    rig = table_rig(covered_tracks(5000))
    rig.table.request_visible_covers()
    first_batch = requested_urls(rig.loader)
    rig.table.request_visible_covers()  # то же место: ничего нового
    assert requested_urls(rig.loader) == first_batch
    rig.table.verticalScrollBar().setValue(rig.table.verticalScrollBar().maximum() // 2)
    rig.table.request_visible_covers()
    after = requested_urls(rig.loader)
    assert len(after) == len(set(after))  # ни одного повторного запроса
    assert len(after) > len(first_batch)
    top, bottom = visible_rows(rig.table)
    assert set(after[len(first_batch) :]) == {small(number) for number in range(top + 1, bottom + 2)}
    # Вернулись наверх: эти обложки уже запрошены или загружены.
    rig.table.verticalScrollBar().setValue(0)
    rig.table.request_visible_covers()
    assert requested_urls(rig.loader) == after


def test_table_scroll_timer_requests_after_debounce(table_rig) -> None:
    rig = table_rig(covered_tracks(500))
    QTest.qWait(150)
    before = len(rig.loader.requests)
    assert before > 0  # показ и загрузка списка сами запросили видимые строки
    rig.table.verticalScrollBar().setValue(2000)
    QTest.qWait(150)
    assert len(rig.loader.requests) > before
    urls = requested_urls(rig.loader)
    assert len(urls) == len(set(urls))


def test_table_shared_cover_is_one_request(table_rig) -> None:
    rig = table_rig(covered_tracks(30, shared=7))
    rig.table.request_visible_covers()
    assert requested_urls(rig.loader) == [small(7)]


def test_table_cover_arrives_without_changing_row_size(table_rig) -> None:
    from neurowave.ui.components.track_table import COL_TITLE

    rig = table_rig(covered_tracks(50))
    table = rig.table
    rig.table.request_visible_covers()
    index = table.model().index(0, COL_TITLE)
    height_before = table.rowHeight(0)
    hint_before = table.sizeHintForRow(0)
    placeholder = table.model().data(index, Qt.ItemDataRole.DecorationRole)
    assert placeholder is not None
    assert placeholder.deviceIndependentSize().toSize() == QSize(40, 40)
    rig.loader.flush()
    drain_into(rig.service, rig.loader)
    process()
    real = table.model().data(index, Qt.ItemDataRole.DecorationRole)
    assert real is not None and real.cacheKey() != placeholder.cacheKey()
    assert real.deviceIndependentSize().toSize() == QSize(40, 40)
    assert table.rowHeight(0) == height_before == 50
    assert table.sizeHintForRow(0) == hint_before
    assert table.iconSize() == QSize(40, 40)


def test_table_no_cover_and_failed_cover_keep_placeholder(table_rig) -> None:
    from neurowave.ui.components.track_table import COL_TITLE

    tracks = [make_track(1), make_track(2, cover_url=marker(2))]
    rig = table_rig(tracks, fetcher=FakeFetcher(default=None))
    rig.table.request_visible_covers()
    assert requested_urls(rig.loader) == [small(2)]  # у первого трека обложки нет, запроса тоже
    rig.loader.flush()
    drain_into(rig.service, rig.loader)
    process()
    model = rig.table.model()
    first = model.data(model.index(0, COL_TITLE), Qt.ItemDataRole.DecorationRole)
    second = model.data(model.index(1, COL_TITLE), Qt.ItemDataRole.DecorationRole)
    assert first.cacheKey() == second.cacheKey()  # обе строки — одна и та же заглушка


def test_table_without_service_has_no_decoration_and_no_requests(table_rig) -> None:
    from neurowave.ui.components.track_table import COL_TITLE

    rig = table_rig(covered_tracks(10), service_on=False)
    rig.table.request_visible_covers()
    assert rig.loader.requests == []
    assert rig.table.model().data(rig.table.model().index(0, COL_TITLE), Qt.ItemDataRole.DecorationRole) is None


def test_table_5000_rows_with_covers_is_fast(table_rig) -> None:
    start = time.perf_counter()
    rig = table_rig(covered_tracks(5000))
    rig.table.request_visible_covers()
    assert time.perf_counter() - start < 1.0


def test_table_filter_requests_rows_that_became_visible(table_rig) -> None:
    tracks = [make_track(n, title=f"{'A' if n < 200 else 'B'}{n}", cover_url=marker(n)) for n in range(1, 400)]
    rig = table_rig(tracks)
    rig.table.request_visible_covers()
    before = set(requested_urls(rig.loader))
    rig.table.set_filter("B3")
    rig.table.request_visible_covers()
    after = requested_urls(rig.loader)
    assert len(after) == len(set(after))
    assert set(after) - before  # у отфильтрованных строк появились свои запросы


# --- окно ----------------------------------------------------------------------------------------
@pytest.fixture
def make_window(qapp, tmp_path, monkeypatch):
    from neurowave.ui.app import _build_window

    monkeypatch.setenv("NEUROWAVE_HOME", str(tmp_path))
    rigs: list[SimpleNamespace] = []

    def build(fetcher: Any | None = None, prefs: UiPreferences | None = None, **kwargs: Any) -> SimpleNamespace:
        backend = NullBackend()
        backend.is_running = True
        player = PlayerService(adapter=FakeAdapter(), backend=backend, settings=Settings(), prefetch=False)
        model = PlayerViewModel(player, dispatcher=CommandDispatcher())
        page_loader = ManualLoader(auto=True)
        window = _build_window(
            model,
            prefs,
            loader=page_loader,
            tray_factory=lambda: None,
            cover_fetcher=fetcher,
            **kwargs,
        )
        rig = SimpleNamespace(window=window, player=player, model=model, loader=page_loader, fetcher=fetcher)
        rigs.append(rig)
        return rig

    yield build
    for rig in rigs:
        mini = rig.window._mini_player()
        if mini is not None:
            mini.close_silently()
        rig.window._request_quit()
        rig.model.close()
        rig.loader.close()


def play(rig: SimpleNamespace, *tracks: Any) -> None:
    rig.player.play_tracks(list(tracks))
    rig.window._refresh()
    rig.window._drain_pages()
    rig.window._refresh()


def test_window_player_bar_cover_follows_track(make_window) -> None:
    fetcher = FakeFetcher({small(1): png("#ff0000"), small(2): png("#0000ff")}, default=None)
    rig = make_window(fetcher)
    bar = rig.window._player_bar
    assert bar.cover.state == "empty" and bar.cover.text() == "♪"
    play(rig, make_track(1, cover_url=marker(1)))
    assert bar.cover.state == "image" and center(bar.cover).red() > 200
    rig.player.play_tracks([make_track(2, cover_url=marker(2))])
    rig.window._refresh()
    rig.window._drain_pages()
    assert center(bar.cover).blue() > 200
    rig.player.play_tracks([make_track(3)])
    rig.window._refresh()
    assert bar.cover.state == "empty" and bar.cover.text() == "♪"
    assert (bar.cover.width(), bar.cover.height()) == (72, 72)


def test_window_without_network_is_placeholder(make_window) -> None:
    rig = make_window(FakeFetcher(default=None))
    play(rig, make_track(1, cover_url=marker(1)))
    assert rig.window._player_bar.cover.state == "failed"
    assert rig.window._player_bar.cover.text() == "♪"


def test_window_without_catalog_has_only_placeholders(make_window) -> None:
    rig = make_window(None)
    play(rig, make_track(1, cover_url=marker(1)))
    assert [r for r in rig.loader.requests if r[0] != "outputs"] == []
    assert rig.window._player_bar.cover.state == "loading" or rig.window._player_bar.cover.state == "empty"
    assert rig.window._player_bar.cover.text() == "♪"


def test_window_mini_player_shows_cover(make_window) -> None:
    rig = make_window(FakeFetcher({small(1): png("#00ff00")}))
    play(rig, make_track(1, cover_url=marker(1)))
    rig.window._open_mini()
    mini = rig.window._mini_player()
    rig.window._refresh()
    rig.window._drain_pages()
    assert mini.cover.state == "image" and center(mini.cover).green() > 200
    assert (mini.cover.width(), mini.cover.height()) == (56, 56)


def test_window_tables_get_cover_service(make_window) -> None:
    from neurowave.ui.components.track_table import TrackTable

    rig = make_window(FakeFetcher())
    tables = rig.window.findChildren(TrackTable)
    assert len(tables) >= 4
    assert all(table.has_covers for table in tables)


def test_album_focus_enabled_and_switches(make_window) -> None:
    rig = make_window(FakeFetcher({large(1): png("#ff8800", gradient=True)}))
    page = rig.window._nowplaying
    album = page.mode_buttons["album"]
    assert album.isEnabled() and album.toolTip()
    assert page.mode_buttons["franky"].isEnabled()
    assert page.mode_buttons["spectrum"].isEnabled()
    assert page.mode_buttons["minimal"].isChecked() and page.album_cover.isHidden()
    album.click()
    assert album.isChecked() and not page.mode_buttons["minimal"].isChecked()
    assert rig.window._prefs.nowplaying_mode == "album"
    assert not page.album_cover.isHidden()
    page.mode_buttons["minimal"].click()
    assert page.album_cover.isHidden() and rig.window._prefs.nowplaying_mode == "minimal"


def test_album_focus_without_cover_shows_placeholder_and_note(make_window) -> None:
    rig = make_window(FakeFetcher(default=None))
    page = rig.window._nowplaying
    page.mode_buttons["album"].click()
    play(rig, make_track(1))
    assert page.album_cover.state == "empty" and page.album_cover.text() == "♪"
    assert page.no_cover_note.text() == "нет обложки" and not page.no_cover_note.isHidden()
    assert page.title.full_text() == "Song 1" or page.title.text()  # страница жива без обложки
    page.play_button.click()  # управление работает


def test_album_focus_with_cover_uses_large_url_and_dims_background(make_window) -> None:
    fetcher = FakeFetcher({large(1): png("#ff0000"), small(1): png("#ff0000")})
    rig = make_window(fetcher)
    page = rig.window._nowplaying
    page.mode_buttons["album"].click()
    play(rig, make_track(1, cover_url=marker(1)))
    assert large(1) in fetcher.calls
    assert page.album_cover.state == "image" and page.no_cover_note.isHidden()
    style = page.styleSheet()
    assert "background-color" in style
    # Фон приглушён: заметно темнее, чем сама обложка (чистый красный).
    color = page.backdrop_color
    assert color is not None and color.red() < 120 and color.red() > color.green()


def test_album_focus_backdrop_resets_on_track_without_cover(make_window) -> None:
    rig = make_window(FakeFetcher({large(1): png("#00ff00")}))
    page = rig.window._nowplaying
    page.mode_buttons["album"].click()
    play(rig, make_track(1, cover_url=marker(1)))
    assert page.backdrop_color is not None
    play(rig, make_track(2))
    assert page.backdrop_color is None and page.styleSheet() == ""


def test_album_focus_cover_side_fits_window(make_window) -> None:
    from neurowave.ui.pages.nowplaying import ALBUM_SIDE

    rig = make_window(FakeFetcher())
    window = rig.window
    page = window._nowplaying
    page.mode_buttons["album"].click()
    window._nav_buttons["nowplaying"].click()
    window.resize(1100, 1000)
    window.show()
    process()
    assert page.album_cover.width() == ALBUM_SIDE
    window.resize(900, 600)
    process()
    assert 160 <= page.album_cover.width() < 400
    assert page.album_cover.width() == page.album_cover.height()


# --- архитектура -------------------------------------------------------------------------------------
def fetch_calls_outside_loader(path: Path) -> list[int]:
    """Строки с вызовом ``.fetch(...)`` не из лямбды, переданной в ``.request(...)``."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    allowed: set[int] = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "request"
        ):
            for arg in [*node.args, *(kw.value for kw in node.keywords)]:
                if isinstance(arg, ast.Lambda):
                    allowed.update(id(inner) for inner in ast.walk(arg))
    return sorted(
        {
            node.lineno
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "fetch"
            and id(node) not in allowed
        }
    )


def test_cover_fetch_only_inside_loader_request_lambda() -> None:
    files = sorted(UI.rglob("*.py"))
    assert any(path.name == "cover.py" for path in files)
    for path in files:
        assert fetch_calls_outside_loader(path) == [], f"{path.name}: fetch вне лямбды loader.request"


def test_fetch_check_catches_violation(tmp_path: Path) -> None:
    bad = tmp_path / "bad.py"
    bad.write_text(
        "def f(fetcher, loader, url):\n"
        "    fetcher.fetch(url)\n"
        "    loader.request('k', lambda: fetcher.fetch(url), 'x')\n"
        "    g = lambda: fetcher.fetch(url)\n",
        encoding="utf-8",
    )
    assert fetch_calls_outside_loader(bad) == [2, 4]


def test_data_layer_covers_module_has_no_qt() -> None:
    tree = ast.parse((UI / "data" / "covers.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            assert not (node.module or "").startswith("PySide6")
        elif isinstance(node, ast.Import):
            assert not any(alias.name.startswith("PySide6") for alias in node.names)


def test_pixmap_is_built_only_from_bytes_in_cover_module() -> None:
    """QPixmap создаётся только в GUI-коде (components/cover.py и таблице), не в слое данных."""
    for path in sorted((UI / "data").glob("*.py")):
        assert "QPixmap" not in path.read_text(encoding="utf-8"), path.name
