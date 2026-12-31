"""Каркас окна UI-01: навигация, адаптивность, U-01, Space, сохранение состояния.

Qt offscreen. Существующие Qt-тесты окна остаются без изменений и проверяют
транспорт; здесь — новая компоновка.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

pytest.importorskip("PySide6.QtWidgets", reason="нет PySide6")

from neurowave.audio import NullBackend  # noqa: E402
from neurowave.config import Settings  # noqa: E402
from neurowave.dispatcher import CommandDispatcher  # noqa: E402
from neurowave.player import PlayerService  # noqa: E402
from neurowave.ui.navigation import SECTIONS, section  # noqa: E402
from neurowave.ui.state import UiPreferences, load_preferences  # noqa: E402
from neurowave.ui.viewmodel import PlayerViewModel  # noqa: E402
from tests.conftest import FakeAdapter, make_track  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
UI = ROOT / "src" / "neurowave" / "ui"


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture
def env(qapp, tmp_path, monkeypatch):
    """Фабрика окон: все окна и view-model закрываются по завершении теста."""
    from neurowave.ui.app import _build_window

    monkeypatch.setenv("NEUROWAVE_HOME", str(tmp_path))
    backend = NullBackend()
    backend.is_running = True
    player = PlayerService(adapter=FakeAdapter(), backend=backend, settings=Settings(), prefetch=False)
    model = PlayerViewModel(player, dispatcher=CommandDispatcher())
    windows = []

    def build(prefs: UiPreferences | None = None, **kwargs):
        window = _build_window(model, prefs, **kwargs)
        windows.append(window)
        return window

    yield build, player, backend, model
    for window in windows:
        window.close()
    model.close()


def _show(window, width: int, height: int) -> None:
    from PySide6.QtWidgets import QApplication

    window.resize(width, height)
    window.show()
    QApplication.processEvents()


def _visible_page_text(window) -> str:
    from PySide6.QtWidgets import QLabel

    page = window._pages.currentWidget()
    return " ".join(label.text() for label in page.findChildren(QLabel))


# --- навигация без Qt ---------------------------------------------------
def test_sections_are_consistent() -> None:
    ids = [item.id for item in SECTIONS]
    assert len(ids) == len(set(ids))
    assert all(item.stage for item in SECTIONS if not item.ready)
    assert section("nonsense").id == "home"
    assert section("soundlab").ready


# --- размеры и адаптивность ----------------------------------------------
def test_minimum_size_and_sidebar_collapse(env) -> None:
    build, *_ = env
    window = build()
    assert (window.minimumWidth(), window.minimumHeight()) == (900, 600)
    _show(window, 900, 600)
    assert window._sidebar.width() <= 64
    _show(window, 1440, 900)
    assert window._sidebar.width() >= 200
    _show(window, 1000, 700)
    assert window._sidebar.width() <= 64


def test_pinned_sidebar_ignores_width(env) -> None:
    build, *_ = env
    window = build(UiPreferences(sidebar_collapsed=False))
    _show(window, 900, 600)
    assert window._sidebar.width() >= 200


# --- U-01 ---------------------------------------------------------------
def test_long_title_is_elided_with_tooltip(env) -> None:
    from PySide6.QtWidgets import QLabel

    build, player, *_ = env
    window = build()
    long_title = "Очень длинное название " * 14
    assert len(long_title) > 300
    player.play_tracks([make_track(1, title=long_title, artists=("Исполнитель " * 30,))])
    _show(window, 900, 600)
    window._refresh()
    from PySide6.QtWidgets import QApplication

    QApplication.processEvents()
    label = window._player_bar.title
    assert isinstance(label, QLabel)
    assert "…" in label.text()
    assert label.toolTip() == long_title
    assert "…" in window._player_bar.subtitle.text()
    assert window.minimumSizeHint().width() <= 900
    assert window.width() == 900


# --- навигация ----------------------------------------------------------
def test_navigation_between_sections(env) -> None:
    build, *_ = env
    window = build()
    assert "Моя волна" in _visible_page_text(window)
    window._nav_buttons["search"].click()
    assert "Каталог недоступен" in _visible_page_text(window)
    window._nav_buttons["home"].click()
    assert "Недавно слушали" in _visible_page_text(window)
    window._topbar.settings_button.click()
    assert "Настройки" in _visible_page_text(window)
    assert "UI-09" not in _visible_page_text(window)  # UI-09a: настоящая страница, не заглушка
    assert window._nav_buttons["settings"].isChecked()


def test_topbar_search_is_enabled_and_has_no_stage_stub(env) -> None:
    build, *_ = env
    window = build()
    search = window._topbar.search
    assert search.isEnabled() is True
    assert "UI-02" not in search.placeholderText()
    assert "UI-02" not in search.toolTip()


def test_search_fields_stay_in_sync_and_submit_once(env) -> None:
    from PySide6.QtGui import QKeySequence
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QLineEdit

    from neurowave.ui.pages.search import IDLE_MESSAGE
    from tests.test_ui_music_pages import FakeCatalog, ManualLoader

    build, *_ = env
    loader = ManualLoader(auto=True)
    window = build(catalog=FakeCatalog(), loader=loader)
    _show(window, 1200, 800)
    window.activateWindow()
    QApplication.processEvents()

    field = window._topbar.search
    page = window._music_pages["search"]
    assert page.field is field
    assert page.widget.findChildren(QLineEdit)==[page.scan]
    assert field.isClearButtonEnabled()

    field.setText("que")
    page.scan.setText("queen")
    assert field.text()=="queen"
    assert window._nav_buttons["search"].isChecked()
    assert window._topbar.heading.accessibleName() == "Поиск"  # название раздела стоит в верхней панели
    for _ in range(30):
        QTest.qWait(40)
        if any(k == "search" for k, _ in loader.requests):
            break
    assert [item for item in loader.requests if item[0] == "search"] == [("search", 1)]

    window._nav_buttons["home"].click()
    QTest.keySequence(window, QKeySequence(QKeySequence.StandardKey.Find))
    assert window._nav_buttons["search"].isChecked()
    assert QApplication.focusWidget() is field
    assert field.selectedText() == "queen"

    window._enter_fullscreen()
    QApplication.processEvents()
    assert not field.isVisible()
    QTest.keySequence(window, QKeySequence(QKeySequence.StandardKey.Find))
    QApplication.processEvents()
    assert not window._is_fullscreen()
    assert window._nav_buttons["search"].isChecked()
    assert QApplication.focusWidget() is field

    field.clear()
    for _ in range(30):
        QTest.qWait(40)
        if page.area.state.message == IDLE_MESSAGE:
            break
    assert page.area.state.message == IDLE_MESSAGE
    assert [item for item in loader.requests if item[0] == "search"] == [("search", 1)]


@pytest.mark.parametrize(("saved", "expected"), [("soundlab", 9), ("nonsense", 0), ("settings", 12)])
def test_section_is_restored(env, saved: str, expected: int) -> None:
    build, *_ = env
    window = build(UiPreferences(section=saved))
    assert window._pages.currentIndex() == expected
    if saved == "soundlab":
        assert window._nav_buttons["soundlab"].isChecked()


def test_soundlab_page_embeds_editor_without_dialog_button(env) -> None:
    from PySide6.QtWidgets import QPushButton

    from neurowave.ui.soundlab import SoundLabEditor

    build, *_ = env
    window = build()
    window._nav_buttons["soundlab"].click()
    page = window._pages.currentWidget()
    assert page.findChildren(SoundLabEditor)
    assert all(b.text() != "Открыть Sound Lab" for b in page.findChildren(QPushButton))


# --- клавиатура ---------------------------------------------------------
def test_space_toggles_unless_typing(env) -> None:
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QLineEdit

    build, _player, _backend, model = env
    calls: list[int] = []
    model.toggle = lambda: calls.append(1)  # type: ignore[method-assign]
    window = build()
    _show(window, 1200, 700)
    window.activateWindow()
    QTest.qWaitForWindowActive(window)

    from PySide6.QtWidgets import QApplication

    focused = QApplication.focusWidget()
    if focused is not None:
        focused.clearFocus()  # фокус «на окне», а не на кнопке меню
    window._toggle_from_keyboard()
    assert calls == [1]

    editor = QLineEdit(window)
    editor.show()
    editor.setFocus()
    window._toggle_from_keyboard()
    if QApplication.focusWidget() is editor:
        assert calls == [1]
    else:  # платформа не передала фокус: проверяем хотя бы само условие
        pytest.skip("offscreen не выдал фокус полю ввода")


# --- «Волна» ------------------------------------------------------------
def test_wave_button_sends_start_wave(env) -> None:
    from PySide6.QtWidgets import QPushButton

    build, player, _backend, model = env
    window = build()
    calls: list[int] = []
    player.start_wave = lambda *a, **k: calls.append(1)  # type: ignore[method-assign]
    home = window._pages.currentWidget()
    button = next(b for b in home.findChildren(QPushButton) if b.text() == "Запустить волну")
    assert button.objectName() == "PrimaryButton"
    button.click()
    assert model.dispatcher.wait_idle(3)
    assert calls == [1]


# --- сохранение состояния -----------------------------------------------
def test_close_saves_state(env, tmp_path) -> None:
    build, *_ = env
    window = build(UiPreferences())
    window._nav_buttons["soundlab"].click()
    _show(window, 1000, 650)
    window.close()
    candidates = list(tmp_path.rglob("ui-state.json"))
    assert candidates, "файл состояния не записан"
    saved = load_preferences(candidates[0])
    assert saved.section == "soundlab"
    assert (saved.width, saved.height) == (1000, 650)


def test_saved_position_is_the_frame_corner(env, tmp_path, monkeypatch) -> None:
    """Оконный менеджер добавляет заголовок. Без поправки окно сползало вниз при каждом запуске."""
    build, *_ = env
    window = build(UiPreferences())
    _show(window, 1000, 650)
    inner = window.geometry()
    monkeypatch.setattr(window, "frameGeometry", lambda: inner.adjusted(-1, -20, 1, 1))
    window.close()
    saved = load_preferences(next(tmp_path.rglob("ui-state.json")))
    assert (saved.x, saved.y) == (inner.x() - 1, inner.y() - 20)


def test_missing_output_is_named_in_words(env) -> None:
    _, _, _, model = env
    model.set_output_labels([("auto", "Авто"), ("pulse/dac", "DAC")])
    assert model._output_name("pulse/dac") == "DAC"
    assert model._output_name("pulse/bt") == "Отключён, звук в системном"


def test_close_without_prefs_writes_nothing(env, tmp_path) -> None:
    build, *_ = env
    window = build()
    window.close()
    assert list(tmp_path.rglob("ui-state.json")) == []


def test_save_error_does_not_block_close(env, monkeypatch) -> None:
    import neurowave.ui.app as app

    def boom(*_a, **_k):
        raise OSError("диск только для чтения")

    monkeypatch.setattr(app, "save_preferences", boom)
    build, *_ = env
    window = build(UiPreferences())
    _show(window, 1000, 650)
    assert window.close() is True
    assert window.isVisible() is False


# --- архитектура --------------------------------------------------------
def test_components_do_not_touch_core() -> None:
    forbidden = re.compile(
        r"^\s*(from|import)\s+(neurowave|\.+)(\.)?(player|providers|storage)\b|\bvm\.player\b|\.player\b\s*\.",
        re.MULTILINE,
    )
    files = [UI / "navigation.py", *sorted((UI / "components").glob("*.py")), *sorted((UI / "pages").glob("*.py"))]
    assert len(files) > 5
    for path in files:
        text = path.read_text(encoding="utf-8")
        assert not forbidden.search(text), f"{path.name}: прямой доступ к ядру"


def test_tab_order_starts_in_sidebar(env) -> None:
    build, *_ = env
    window = build()
    first = window._nav_buttons["home"]
    assert first.nextInFocusChain() is window._nav_buttons["wave"]
    assert window._player_bar.prev_button.nextInFocusChain() is window._player_bar.play_button


def test_status_event_labels_cover_all_core_events() -> None:
    """Каждое событие ядра имеет русскую подпись: служебных имён в статусе нет."""
    from neurowave.events import EventName
    from neurowave.ui.app import EVENT_LABELS, event_label

    assert set(EVENT_LABELS) == {name.value for name in EventName}
    assert event_label("track") == "Играет"
    assert event_label("нечто") == "нечто"
    # Слово «Ошибка» зарезервировано за ошибками команд (D-05).
    assert not any("Ошибка" in label for label in EVENT_LABELS.values())


def test_output_popup_is_dark_and_every_row_is_readable(env, qapp) -> None:
    build, *_ = env
    window = build()
    _show(window, 1280, 800)
    combo = window._player_bar.output
    window._player_bar.set_outputs([("auto", "Авто"), ("pulse/dac", "DAC USB"), ("pulse/bt", "Наушники BT")])
    combo.showPopup()
    qapp.processEvents()
    popup = combo.view().window().grab().toImage()
    top = combo.view().mapTo(combo.view().window(), combo.view().viewport().pos())
    assert popup.pixelColor(popup.width() // 2, 2).lightness() < 60, "рамка списка не должна быть белой"
    for row in range(3):
        rect = combo.view().visualRect(combo.model().index(row, 0)).translated(top)
        shades = {popup.pixelColor(x, rect.center().y()).lightness() // 16 for x in range(rect.left(), rect.right())}
        assert len(shades) > 2, f"в строке {row} не видно текста"
    combo.hidePopup()
