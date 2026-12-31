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


# --- ручки и колесо ---------------------------------------------------------
def test_double_click_reset_values(make):
    window, player, tracks, _ = make()
    player.play_tracks(tracks, 0)
    settle(window)
    volume = window._player_bar.volume
    before = volume.value()
    QTest.mouseDClick(volume, Qt.MouseButton.LeftButton)
    assert volume.value() == before
    page = open_page(window, "wave")
    knob = page.knobs[0]
    knob.setValue(80)
    QTest.mouseDClick(knob, Qt.MouseButton.LeftButton)
    assert knob.value() == 50


def test_knob_wheel_collects_touchpad_steps(qapp):
    knob = Knob("Проба")
    knob.setValue(50)
    for _ in range(20):
        wheel(knob, -3)
    assert knob.value() == 50
    for _ in range(20):
        wheel(knob, -3)
    assert knob.value() == 49
    wheel(knob, 240)
    assert knob.value() == 51


def test_volume_wheel_works_without_focus(make):
    window, *_ = make()
    volume = window._player_bar.volume
    before = volume.value()
    wheel(volume)
    assert volume.value() == before - 1


@pytest.mark.parametrize("section", ["wave", "soundlab"])
def test_wheel_without_focus_scrolls_the_page(make, section):
    window, player, tracks, _ = make(900, 600)
    player.start_wave()
    open_page(window, section)
    if section == "wave":
        area, controls = window._music_pages["wave"].widget, [window._music_pages["wave"].knobs[1]]
    else:
        rack = window._soundlab.rack
        area, controls = window._soundlab.widget, [rack.channels[0][1], rack.channels[0][2], rack.preamp]
    assert isinstance(area, QScrollArea) and area.verticalScrollBar().maximum() > 0
    window.setFocus()
    for control in controls:
        area.verticalScrollBar().setValue(0)
        area.ensureWidgetVisible(control, 0, 0)
        QApplication.processEvents()
        value, scrolled = control.value(), area.verticalScrollBar().value()
        # Синтетический sendEvent не всплывает к странице: нужно событие, как от мыши.
        at = control.mapTo(window, control.rect().center())
        QTest.wheelEvent(window.windowHandle(), QPointF(at), QPoint(0, -120))
        QApplication.processEvents()
        assert control.value() == value
        assert area.verticalScrollBar().value() > scrolled
        control.setFocus()
        for _ in range(4):
            wheel(control)
        assert control.value() < value


# --- узкое окно -------------------------------------------------------------
def test_settings_fit_narrow_window(make):
    window, *_ = make(900, 600)
    window._sidebar.select("settings")
    settle(window)
    page = window._settings
    for row in range(page.nav.count()):
        page.nav.setCurrentRow(row)
        settle(window, 30)
        assert not page.help_panel.isVisible()
        assert page.stack.currentWidget().horizontalScrollBar().maximum() == 0, page.section_id
    window.resize(1366, 768)
    settle(window)
    assert page.help_panel.isVisible()


def test_player_bar_choices_are_readable(make):
    window, *_ = make(900, 600)
    settle(window)
    bar = window._player_bar
    bar.set_outputs([("auto", "Авто")])
    assert _text_room(bar.profile) >= bar.profile.fontMetrics().horizontalAdvance("Без обработки")
    assert _text_room(bar.output) >= bar.output.fontMetrics().horizontalAdvance("Авто")
    # Выход и Pure стоят в верхней панели, профиль остался в пульте.
    assert window._topbar.isAncestorOf(bar.output) and window._topbar.isAncestorOf(bar.pure)
    assert bar.output.isVisible() and bar.pure.isVisible() and bar.isAncestorOf(bar.profile)
    long_name = "Наушники Bluetooth с очень длинным названием"
    bar.set_outputs([("bt", long_name)])
    assert bar.output.toolTip() == long_name
    window.resize(1366, 768)
    settle(window)
    assert bar.output_name.isVisible()


def _text_room(combo) -> int:
    option = QStyleOptionComboBox()
    combo.initStyleOption(option)
    control = QStyle.ComplexControl.CC_ComboBox
    field = combo.style().subControlRect(control, option, QStyle.SubControl.SC_ComboBoxEditField, combo)
    return field.width()


# --- моя волна --------------------------------------------------------------
def test_wave_applies_only_changed_knobs(make):
    window, player, _, catalog = make()
    player.start_wave()
    page = open_page(window, "wave")
    assert not page.apply_knobs.isEnabled()
    assert [v.text() for v in page.values] == ["не менять"] * 4
    page.knobs[2].setValue(90)
    assert [v.text() for v in page.values] == ["не менять", "не менять", "открытия", "открытия"]
    page.apply_knobs.click()
    settle(window)
    assert catalog.tuned == [(None, None, 90, None)]
    assert not page.apply_knobs.isEnabled()
    page.knobs[0].setValue(70)
    page.knobs[1].setValue(95)
    assert [v.text() for v in page.values][:2] == ["не уйдёт", "бодрое"]


def test_dislike_of_current_track_goes_to_next(make, monkeypatch):
    window, player, _, catalog = make()
    player.start_wave()
    page = open_page(window, "wave")
    skipped = []
    monkeypatch.setattr(window._viewmodel, "next", lambda: skipped.append(1))
    current = player.current_track
    catalog.accept = False
    page._dislike(current)
    settle(window)
    assert not skipped
    catalog.accept = True
    page._dislike(make_track(7))
    settle(window)
    assert not skipped
    page._dislike(current)
    settle(window)
    assert skipped == [1]


def test_disliked_track_loses_its_heart(make):
    window, player, _, _ = make()
    liked = Track(id="9", title="Любимый", artists=("А",), liked=True)
    player.adapter.tracks = [liked]
    player.start_wave()
    page = open_page(window, "wave")
    assert window._likes.view(liked).liked
    page._dislike(liked)
    settle(window)
    window._likes.seed([liked])  # старый ответ волны не возвращает сердце
    assert window._likes.view(liked).liked is False


# --- мелочи -----------------------------------------------------------------
def test_rack_names_and_tab_order(make):
    window, *_ = make()
    window._sidebar.select("soundlab")
    settle(window)
    page = window._soundlab
    _, fader, knob, _ = page.rack.channels[0]
    assert fader.accessibleName() != knob.accessibleName()
    order = []
    widget = page.rack.channels[0][1].nextInFocusChain()
    for _ in range(500):
        order.append(widget)
        widget = widget.nextInFocusChain()
    combo = order.index(page.analyzer.findChildren(QAbstractButton)[0])
    assert order.index(page.rack.preview) < order.index(page.a_button) < combo


def test_spectrum_segments_stay_above_labels(qapp):
    scope = Scope(spectrum=True)
    scope.resize(900, 480)
    image = scope.grab().toImage()
    background = image.pixelColor(36, 40)
    lit = [y for y in range(480 - 29, 480 - 13) if image.pixelColor(36, y).green() > background.green() + 60]
    assert lit == []


def test_memory_status_says_state_once(qapp, tmp_path, player):
    from neurowave.franky.memory_control import MemoryControl
    from neurowave.ui.pages.franky_memory import MemoryPanel

    panel = MemoryPanel(MemoryControl(player, tmp_path), ManualLoader())
    for active, message in [(True, "Сбор включён. Начнём со следующего трека."), (False, "Сбор выключен.")]:
        view = MemoryView("personal", active, message=message)
        panel.apply(LoadResult("settings-franky-memory", 1, PageState.ready((view,))))
        assert panel.status.text() == message
    panel.close()



def test_deck_queue_follows_playback_and_collapses(make, monkeypatch):
    window, player, tracks, _ = make()
    player.play_tracks(tracks, 1)
    open_page(window, "nowplaying")
    page = window._nowplaying
    rail = page.upcoming
    assert rail.isVisible()
    assert rail.slots == [(i, tracks[i].key) for i in (2, 3, 4)]
    calls = []
    monkeypatch.setattr(rail.vm, "play_at", lambda pos, key: calls.append((pos, key)))
    rail.rows[1][0].click()
    assert calls == [(3, tracks[3].key)]
    player.play_tracks(tracks, len(tracks)-1)
    settle(window)
    assert not rail.slots
    assert all(row[0].isHidden() for row in rail.rows)
    window.resize(900,600)
    settle(window)
    assert not rail.isVisible() and page.vinyl.isVisible()
    assert not page.title.contentsMargins().right()


def test_console_pages_fit_and_share_franky_stage(make):
    window, *_ = make()
    settle(window)
    home = window._music_pages["home"]
    assert home.widget.verticalScrollBar().maximum() == 0
    assert home.shelf.gridSize().width() * 6 <= home.shelf.viewport().width()
    open_page(window, "franky")
    panel = window._nowplaying.franky
    assert panel.width() >= window._nowplaying.width() * 0.9
    assert panel.portrait.height() > 400
    assert panel.auto.geometry().right() < panel.audio.geometry().left()


def test_shelves_leave_no_empty_slot_after_resizing(make):
    window, *_ = make(count=12)
    shelf = open_page(window, "library").shelf
    for width in (1366, 1440, 1536, 1920, 900):
        window.resize(width, 864)
        settle(window)
        first_row = [
            shelf.visualRect(shelf.model().index(i, 0)) for i in range(12)
        ]
        used = max(rect.right() for rect in first_row if rect.top() == first_row[0].top())
        assert 0 <= shelf.viewport().width() - used <= 36, width
