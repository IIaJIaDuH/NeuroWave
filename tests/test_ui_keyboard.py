"""Пробел ставит паузу везде, кроме ввода текста; Enter нажимает кнопку в фокусе (Qt offscreen)."""

from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

pytest.importorskip("PySide6.QtWidgets", reason="нет PySide6")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QLineEdit,
    QListWidget,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QTableView,
    QTextEdit,
    QWidget,
)

from neurowave.audio import NullBackend  # noqa: E402
from neurowave.config import Settings  # noqa: E402
from neurowave.dispatcher import CommandDispatcher  # noqa: E402
from neurowave.player import PlayerService  # noqa: E402
from neurowave.ui.viewmodel import PlayerViewModel  # noqa: E402
from tests.conftest import FakeAdapter, make_track  # noqa: E402
from tests.test_ui_music_pages import FakeCatalog  # noqa: E402

SPACE = Qt.Key.Key_Space


@pytest.fixture(scope="module")
def qapp():
    yield QApplication.instance() or QApplication([])


@pytest.fixture
def env(qapp, tmp_path, monkeypatch):
    from neurowave.ui.app import _build_window

    monkeypatch.setenv("NEUROWAVE_HOME", str(tmp_path))
    backend = NullBackend()
    backend.is_running = True
    player = PlayerService(adapter=FakeAdapter(), backend=backend, settings=Settings(), prefetch=False)
    model = PlayerViewModel(player, dispatcher=CommandDispatcher())
    calls: list[int] = []
    model.toggle = lambda: calls.append(1)  # type: ignore[method-assign]
    catalog = FakeCatalog()
    catalog.values["liked"] = [make_track(1), make_track(2), make_track(3)]
    window = _build_window(model, catalog=catalog, tray_factory=lambda: None)
    window.resize(1200, 700)
    window.show()
    window.activateWindow()
    QTest.qWait(30)
    yield window, model, calls
    mini = window._mini_player()
    if mini is not None:
        mini.close_silently()
    window.close()
    model.close()


def _focus(widget: QWidget) -> QWidget:
    widget.setFocus(Qt.FocusReason.TabFocusReason)
    QTest.qWait(10)
    assert QApplication.focusWidget() is widget
    return widget


def _child(window, widget: QWidget) -> QWidget:
    widget.setParent(window.centralWidget())
    widget.setGeometry(10, 10, 200, 80)
    widget.show()
    widget.raise_()
    return _focus(widget)


@pytest.mark.parametrize("name", ["play_button", "stop_button", "mini_button", "pure", "seek", "volume", "profile"])
def test_space_pauses_with_player_bar_control_focused(env, name: str) -> None:
    window, model, calls = env
    model.player.play_tracks([make_track(1)])
    window._refresh()
    widget = _focus(getattr(window._player_bar, name))
    checked = window._player_bar.pure.isChecked()
    QTest.keyClick(widget, SPACE)
    assert calls == [1]
    assert window._player_bar.pure.isChecked() == checked
    assert window._mini_player() is None


def test_space_pauses_on_sidebar_button_without_switching_page(env) -> None:
    window, _model, calls = env
    page = window._pages.currentIndex()
    QTest.keyClick(_focus(window._nav_buttons["settings"]), SPACE)
    assert calls == [1]
    assert window._pages.currentIndex() == page


def test_space_pauses_on_tables_and_lists_without_selecting(env) -> None:
    window, _model, calls = env
    items = QListWidget()
    items.addItems(["a", "b"])
    _child(window, items)
    items.setCurrentRow(0)
    items.clearSelection()
    QTest.keyClick(items, SPACE)
    assert calls == [1] and not items.selectedItems()

    from PySide6.QtGui import QStandardItem, QStandardItemModel

    rows = QStandardItemModel()
    rows.appendRow(QStandardItem("a"))
    table = QTableView()
    table.setModel(rows)
    _child(window, table)
    table.setCurrentIndex(rows.index(0, 0))
    table.clearSelection()
    QTest.keyClick(table, SPACE)
    assert calls == [1, 1] and not table.selectionModel().selectedIndexes()


@pytest.mark.parametrize("factory", [QLineEdit, QTextEdit, QPlainTextEdit])
def test_space_types_into_text_fields(env, factory) -> None:
    window, _model, calls = env
    field = _child(window, factory())
    QTest.keyClick(field, SPACE)
    text = field.text() if isinstance(field, QLineEdit) else field.toPlainText()
    assert text == " " and calls == []


def test_space_belongs_to_editable_spinbox_and_combobox(env) -> None:
    window, _model, calls = env
    spin = _child(window, QSpinBox())
    QTest.keyClick(spin, SPACE)
    combo = QComboBox()
    combo.setEditable(True)
    _child(window, combo)
    QTest.keyClick(combo, SPACE)
    assert combo.currentText() == " " and calls == []


def test_space_stays_with_open_popup_menu_and_dialog(env) -> None:
    window, _model, calls = env
    combo = window._player_bar.profile
    combo.showPopup()
    QTest.qWait(20)
    QTest.keyClick(combo.view(), SPACE)
    combo.hidePopup()
    menu = QMenu(window)
    menu.addAction("x")
    menu.popup(window.mapToGlobal(window.rect().center()))
    QTest.qWait(20)
    QTest.keyClick(menu, SPACE)
    menu.close()
    dialog = QDialog(window)
    button = QPushButton("ok", dialog)
    clicks: list[int] = []
    button.clicked.connect(lambda: clicks.append(1))
    dialog.setModal(True)
    dialog.show()
    QTest.qWait(20)
    button.setFocus()
    QTest.keyClick(button, SPACE)
    dialog.close()
    assert calls == [] and clicks == [1]


def test_modified_and_repeated_space_do_not_toggle(env) -> None:
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QKeyEvent

    window, _model, calls = env
    QTest.keyClick(window, SPACE, Qt.KeyboardModifier.ControlModifier)
    repeat = QKeyEvent(QEvent.Type.KeyPress, SPACE, Qt.KeyboardModifier.NoModifier, " ", True)
    QApplication.sendEvent(window, repeat)
    assert calls == []


@pytest.mark.parametrize("key", [Qt.Key.Key_Return, Qt.Key.Key_Enter])
def test_enter_presses_focused_button_and_checkbox(env, key) -> None:
    window, _model, calls = env
    clicks: list[int] = []
    button = _child(window, QPushButton("x"))
    button.clicked.connect(lambda: clicks.append(1))
    modifier = Qt.KeyboardModifier.KeypadModifier if key == Qt.Key.Key_Enter else Qt.KeyboardModifier.NoModifier
    QTest.keyClick(button, key, modifier)
    box = _child(window, QCheckBox("y"))
    QTest.keyClick(box, key, modifier)
    assert clicks == [1] and box.isChecked() and calls == []


def test_enter_opens_page_from_sidebar(env) -> None:
    window, _model, _calls = env
    button = _focus(window._nav_buttons["settings"])
    page = window._pages.currentIndex()
    QTest.keyClick(button, Qt.Key.Key_Return)
    assert window._pages.currentIndex() != page


def test_enter_in_queue_starts_track(env) -> None:
    window, model, _calls = env
    played: list[int] = []
    model.play_at = lambda position, key: played.append(position)  # type: ignore[method-assign]
    model.player.play_tracks([make_track(1), make_track(2)])
    window._sidebar.select("queue")
    window._refresh()
    page = window._music_pages["queue"]
    page.list.setCurrentRow(1)
    QTest.keyClick(_focus(page.list), Qt.Key.Key_Return)
    assert played == [1]


def test_enter_in_track_table_starts_track(env) -> None:
    from neurowave.ui.components.track_table import TrackTable

    window, model, _calls = env
    started: list[int] = []
    model.play_tracks = lambda tracks, start=0: started.append(start)  # type: ignore[method-assign]
    window._sidebar.select("library")
    table = window._music_pages["library"].widget.findChildren(TrackTable)[0]
    for _ in range(100):
        window._drain_pages()
        if table.model().rowCount():
            break
        QTest.qWait(10)
    assert table.model().rowCount() == 3
    mode = getattr(window._music_pages["library"], "list_mode", None)
    if mode is not None:  # вид с полкой: таблица открывается переключателем «списком»
        mode.setChecked(True)
    table.setCurrentIndex(table.model().index(1, 0))
    QTest.keyClick(_focus(table), Qt.Key.Key_Return)
    assert started == [1]


def test_mini_player_follows_the_same_rules(env) -> None:
    window, _model, calls = env
    window._open_mini()
    mini = window._mini_player()
    mini.activateWindow()
    QTest.qWait(30)
    pinned = mini.pin_button.isChecked()
    mini.pin_button.setFocus()
    QTest.keyClick(mini.pin_button, SPACE)
    assert calls == [1] and mini.pin_button.isChecked() == pinned
    QTest.keyClick(mini.pin_button, Qt.Key.Key_Return)
    assert mini.pin_button.isChecked() != pinned


def test_space_works_after_window_is_hidden_and_shown_again(env) -> None:
    window, _model, calls = env
    window.hide()
    window.show()
    window.activateWindow()
    QTest.qWait(20)
    QTest.keyClick(window, SPACE)
    assert calls == [1]
