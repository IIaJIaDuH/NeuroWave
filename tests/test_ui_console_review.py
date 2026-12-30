"""Находки ревью пульта: меню очереди, два поля поиска, колесо, узкое окно (Qt offscreen)."""

from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

pytest.importorskip("PySide6.QtWidgets", reason="нет PySide6")

from PySide6.QtCore import QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QContextMenuEvent, QWheelEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QAbstractButton,
    QApplication,
    QMenu,
    QScrollArea,
    QStyle,
    QStyleOptionComboBox,
)

import neurowave.ui.pages.queue as queue_module  # noqa: E402
from neurowave.audio import NullBackend  # noqa: E402
from neurowave.config import Settings  # noqa: E402
from neurowave.domain import Track  # noqa: E402
from neurowave.franky.memory_control import MemoryView  # noqa: E402
from neurowave.player import PlayerService  # noqa: E402
from neurowave.providers.yandex.adapter import YandexMusicAdapter  # noqa: E402
from neurowave.ui.components.knob import Knob  # noqa: E402
from neurowave.ui.components.scope import Scope  # noqa: E402
from neurowave.ui.data.page_state import PageState  # noqa: E402
from neurowave.ui.data.loader import LoadResult  # noqa: E402
from neurowave.ui.viewmodel import PlayerViewModel  # noqa: E402
from tests.conftest import FakeAdapter, make_track  # noqa: E402
from tests.test_ui_music_pages import FakeCatalog, ManualLoader  # noqa: E402


class TuningCatalog(FakeCatalog):
    def __init__(self) -> None:
        super().__init__()
        self.tuned: list[tuple] = []
        self.disliked: list[str] = []
        self.accept = True

    def can_tune_wave(self) -> bool:
        return True

    def describe_wave(self, values):
        return YandexMusicAdapter.describe_wave(*values)

    def tune_wave(self, values):
        self.tuned.append(values)
        return ["Сохранено в сервисе"]

    def can_dislike_wave(self) -> bool:
        return True

    def dislike_wave(self, track: Track):
        self.disliked.append(track.key)
        return ["Отмечено"] if self.accept else []


@pytest.fixture(scope="module")
def qapp():
    yield QApplication.instance() or QApplication([])


@pytest.fixture
def make(qapp, tmp_path, monkeypatch):
    from neurowave.ui.app import _build_window

    monkeypatch.setenv("NEUROWAVE_HOME", str(tmp_path))
    made = []

    def build(width=1366, height=768, count=8):
        tracks = [make_track(i + 1) for i in range(count)]
        backend = NullBackend()
        backend.is_running = True
        player = PlayerService(adapter=FakeAdapter(tracks), backend=backend, settings=Settings(), prefetch=False)
        model = PlayerViewModel(player)
        catalog = TuningCatalog()
        catalog.values.update(recent=tracks, liked=tracks)
        loader = ManualLoader(auto=True)
        window = _build_window(model, catalog=catalog, loader=loader, tray_factory=lambda: None)
        window.resize(width, height)
        window.show()
        window.activateWindow()
        made.append((window, model, loader))
        return window, player, tracks, catalog

    yield build
    for window, model, loader in made:
        window.close()
        model.close()
        loader.close()
    qapp.processEvents()


def settle(window, ms=120):
    QTest.qWait(ms)
    window._drain_pages()
    window._refresh()
    QApplication.processEvents()


def open_page(window, name):
    window._sidebar.select(name)
    settle(window)
    return window._music_pages.get(name)


def open_queue(make):
    window, player, tracks, _ = make()
    player.play_tracks(tracks, 0)
    page = open_page(window, "queue")
    page.list.setFocus()
    return window, player, tracks, page


def wheel(widget, delta=-120):
    center = QPointF(widget.width() / 2, widget.height() / 2)
    event = QWheelEvent(
        center,
        QPointF(widget.mapToGlobal(center.toPoint())),
        QPoint(),
        QPoint(0, delta),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    QApplication.sendEvent(widget, event)


# --- очередь ----------------------------------------------------------------
@pytest.mark.parametrize("label", ["Играть", "Удалить", "Выше", "Ниже"])
def test_menu_action_keeps_the_row_it_was_opened_on(make, monkeypatch, label):
    window, player, tracks, page = open_queue(make)
    sent = []
    vm = window._viewmodel
    monkeypatch.setattr(vm, "play_at", lambda *a: sent.append(a))
    monkeypatch.setattr(vm, "remove_at", lambda *a: sent.append(a))
    monkeypatch.setattr(vm, "move", lambda *a: sent.append(a))

    class Menu(QMenu):
        def exec(self, *args):
            page.list.setCurrentRow(5)  # выделение ушло, пока меню открыто
            next(a for a in self.actions() if a.text() == label).trigger()

    monkeypatch.setattr(queue_module, "QMenu", Menu)
    page._menu(page.list.visualItemRect(page.list.item(2)).center())
    key = tracks[2].key
    expected = {"Играть": (2, key), "Удалить": (2, key), "Выше": (2, 1, key), "Ниже": (2, 3, key)}
    assert sent == [expected[label]]


def test_queue_keyboard(make, monkeypatch):
    window, player, tracks, page = open_queue(make)
    sent = []
    vm = window._viewmodel
    monkeypatch.setattr(vm, "play_at", lambda *a: sent.append(("play", *a)))
    monkeypatch.setattr(vm, "remove_at", lambda *a: sent.append(("remove", *a)))
    monkeypatch.setattr(vm, "move", lambda *a: sent.append(("move", *a)))
    page.list.setCurrentRow(2)
    key = tracks[2].key
    QTest.keyClick(page.list, Qt.Key.Key_Return)
    QTest.keyClick(page.list, Qt.Key.Key_Delete)
    QTest.keyClick(page.list, Qt.Key.Key_Up, Qt.KeyboardModifier.AltModifier)
    QTest.keyClick(page.list, Qt.Key.Key_Down, Qt.KeyboardModifier.AltModifier)
    assert sent == [("play", 2, key), ("remove", 2, key), ("move", 2, 1, key), ("move", 2, 3, key)]


def test_queue_delete_key_keeps_current_track(make, monkeypatch):
    window, player, tracks, page = open_queue(make)
    sent = []
    monkeypatch.setattr(window._viewmodel, "remove_at", lambda *a: sent.append(a))
    page.next_only.click()
    page.list.setCurrentRow(0)
    QTest.keyClick(page.list, Qt.Key.Key_Delete)
    assert sent == []


def test_queue_menu_key_opens_menu_for_selected_row(make, monkeypatch):
    window, player, tracks, page = open_queue(make)
    rows = []

    class Menu(QMenu):
        def exec(self, *args):
            rows.append(page.list.currentRow())

    monkeypatch.setattr(queue_module, "QMenu", Menu)
    page.list.setCurrentRow(3)
    center = page.list.rect().center()
    event = QContextMenuEvent(QContextMenuEvent.Reason.Keyboard, center, page.list.mapToGlobal(center))
    QApplication.sendEvent(page.list, event)
    assert rows == [3]


# --- поиск ------------------------------------------------------------------
@pytest.mark.parametrize("edited", ["scan", "field"])
def test_search_fields_keep_the_cursor(make, edited):
    window, *_ = make()
    page = open_page(window, "search")
    field, other = getattr(page, edited), page.field if edited == "scan" else page.scan
    field.setFocus()
    QTest.keyClicks(field, "abcd")
    field.setCursorPosition(1)
    QTest.keyClick(field, "X")
    assert (field.text(), field.cursorPosition(), other.text()) == ("aXbcd", 2, "aXbcd")
    field.insert("ЖЖ")  # вставка и подтверждённый ввод IME идут тем же путём
    assert (field.text(), field.cursorPosition(), other.text()) == ("aXЖЖbcd", 4, "aXЖЖbcd")
