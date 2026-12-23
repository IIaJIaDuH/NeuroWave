"""UI-05, часть B: трей окна, close-to-tray, мини-плеер, Now Playing (Qt offscreen).

Системного трея в offscreen нет, поэтому окно получает фейковый значок через
``tray_factory``; ветка «трея нет» проверяется отдельно. Таймеры скрытия
управления работают на инъецируемых часах: реального ожидания секунд нет.
"""

from __future__ import annotations

import ast
import logging
import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

pytest.importorskip("PySide6.QtWidgets", reason="нет PySide6")

from PySide6.QtCore import QObject, Qt, Signal  # noqa: E402
from PySide6.QtWidgets import QSystemTrayIcon  # noqa: E402

from neurowave.audio import NullBackend  # noqa: E402
from neurowave.config import Settings  # noqa: E402
from neurowave.dispatcher import CommandDispatcher  # noqa: E402
from neurowave.errors import AuthError, PlayerError  # noqa: E402
from neurowave.integrations.tray import TrayController  # noqa: E402
from neurowave.player import PlayerService  # noqa: E402
from neurowave.ui.navigation import SECTIONS, section  # noqa: E402
from neurowave.ui.state import UiPreferences, load_preferences  # noqa: E402
from neurowave.ui.viewmodel import PlayerViewModel, UiState  # noqa: E402
from tests.conftest import FakeAdapter, make_track  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
UI = ROOT / "src" / "neurowave" / "ui"
NEW_MODULES = [
    UI / "components" / "app_tray.py",
    UI / "components" / "transport.py",
    UI / "mini.py",
    UI / "pages" / "nowplaying.py",
]
SECRET = "SECRET-TOKEN-8431"
WAIT = 3.0


class FakeTrayIcon(QObject):
    """Двойник ``QSystemTrayIcon``: запоминает сообщения, подсказку и меню."""

    activated = Signal(object)

    def __init__(self) -> None:
        super().__init__()
        self.messages: list[str] = []
        self.tooltip = ""
        self.menu: Any = None
        self.visible = False

    def setToolTip(self, text: str) -> None:  # noqa: N802
        self.tooltip = text

    def setContextMenu(self, menu: Any) -> None:  # noqa: N802
        self.menu = menu

    def show(self) -> None:
        self.visible = True

    def hide(self) -> None:
        self.visible = False

    def showMessage(self, title: str, text: str, *_rest: Any) -> None:  # noqa: N802
        self.messages.append(text)


class Clock:
    """Ручные часы в миллисекундах."""

    def __init__(self) -> None:
        self.now = 1_000

    def __call__(self) -> int:
        return self.now


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication

    yield QApplication.instance() or QApplication([])


@pytest.fixture
def make(qapp, tmp_path, monkeypatch):
    """Фабрика окон; всё закрывается по завершении теста (ResourceWarning — ошибка)."""
    from neurowave.ui.app import _build_window

    monkeypatch.setenv("NEUROWAVE_HOME", str(tmp_path))
    rigs: list[SimpleNamespace] = []

    def build(*, tray: bool = True, prefs: UiPreferences | None = None, **kwargs: Any) -> SimpleNamespace:
        backend = NullBackend()
        backend.is_running = True
        player = PlayerService(adapter=FakeAdapter(), backend=backend, settings=Settings(), prefetch=False)
        model = PlayerViewModel(player, dispatcher=CommandDispatcher())
        icon = FakeTrayIcon() if tray else None
        exits: list[int] = []
        window = _build_window(
            model, prefs, tray_factory=lambda: icon, on_exit=lambda: exits.append(1), **kwargs
        )
        rig = SimpleNamespace(window=window, player=player, model=model, icon=icon, exits=exits, backend=backend)
        rigs.append(rig)
        return rig

    yield build
    for rig in rigs:
        mini = rig.window._mini_player()
        if mini is not None:
            mini.close_silently()
        rig.window._request_quit()
        rig.model.close()


def _process() -> None:
    from PySide6.QtWidgets import QApplication

    QApplication.processEvents()


def _show(window: Any, width: int = 1000, height: int = 700) -> None:
    window.resize(width, height)
    window.show()
    _process()


def _actions(rig: SimpleNamespace) -> dict[str, Any]:
    tray = rig.window._tray
    return {
        "play": tray.play_action,
        "next": tray.next_action,
        "previous": tray.previous_action,
        "like": tray.like_action,
        "show": tray.show_action,
        "mini": tray.mini_action,
        "close": tray.close_action,
        "quit": tray.quit_action,
    }


def _fail(player: Any, name: str, error: BaseException) -> None:
    def boom(*_a: Any, **_k: Any) -> None:
        raise error

    setattr(player, name, boom)


def _settle(rig: SimpleNamespace) -> None:
    assert rig.model.dispatcher.wait_idle(WAIT)
    rig.window._refresh()


def _texts(widget: Any) -> list[str]:
    from PySide6.QtWidgets import QAbstractButton, QLabel

    found: list[str] = []
    for node in [widget, *widget.findChildren(QLabel), *widget.findChildren(QAbstractButton)]:
        if isinstance(node, (QLabel, QAbstractButton)):
            found.append(node.text())
        found.append(node.toolTip())
        found.append(node.accessibleName())
    return found


# --- B1: утечка текста исключения в TrayController --------------------------
class _Player:
    def __init__(self, error: BaseException) -> None:
        self.error = error
        self.current_track = None
        self.current_quality = None
        self.state = SimpleNamespace(status=None)

    def toggle_pause(self) -> None:
        raise self.error

    def next_track(self) -> None:
        raise self.error


def test_tray_controller_hides_unknown_exception_text(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    controller = TrayController(_Player(RuntimeError(f"Authorization: Bearer {SECRET}")))
    try:
        controller.toggle_pause()
        assert controller._dispatcher.wait_idle(WAIT)
        controller.next_track()
        assert controller._dispatcher.wait_idle(WAIT)
        messages = controller.drain_errors()
    finally:
        controller.shutdown()
    assert messages == ["Пауза: не выполнено", "Следующий: не выполнено"]
    assert SECRET not in "".join(messages)
    assert SECRET not in caplog.text
    assert "RuntimeError" in caplog.text  # в журнал уходит только тип


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (AuthError(f"token={SECRET}"), "Пауза: нужно войти в аккаунт"),
        (PlayerError(f"plain {SECRET}"), "Пауза: не выполнено"),
    ],
)
def test_tray_controller_known_errors_have_fixed_russian_text(error: BaseException, expected: str) -> None:
    controller = TrayController(_Player(error))
    try:
        controller.toggle_pause()
        assert controller._dispatcher.wait_idle(WAIT)
        assert controller.drain_errors() == [expected]
    finally:
        controller.shutdown()


# --- Гейт 1: один PlayerService, один диспетчер -----------------------------
def _core_access(path: Path) -> list[int]:
    """Строки с импортом ядра (player, mpv, dispatcher) или обращением к ``.player``/``.dispatcher``."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    bad: list[int] = []
    banned_names = {"PlayerService", "CommandDispatcher"}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            parts = (node.module or "").split(".")
            if any(part in ("player", "dispatcher") or "mpv" in part for part in parts):
                bad.append(node.lineno)
            if any(alias.name in banned_names or "mpv" in alias.name for alias in node.names):
                bad.append(node.lineno)
        elif isinstance(node, ast.Import):
            if any(
                part in ("player", "dispatcher") or "mpv" in part
                for alias in node.names
                for part in alias.name.split(".")
            ):
                bad.append(node.lineno)
        elif isinstance(node, ast.Attribute) and node.attr in ("player", "dispatcher"):
            bad.append(node.lineno)
        elif isinstance(node, ast.Name) and node.id in banned_names:
            bad.append(node.lineno)
    return sorted(set(bad))


def test_new_modules_do_not_touch_core() -> None:
    for path in NEW_MODULES:
        assert path.exists(), path.name
        assert _core_access(path) == [], f"{path.name}: прямой доступ к ядру"


def test_core_access_check_catches_violation(tmp_path: Path) -> None:
    bad = tmp_path / "bad.py"
    bad.write_text(
        "from neurowave.player import PlayerService\n"
        "from ..dispatcher import CommandDispatcher\n"
        "import mpv\n"
        "def f(vm):\n"
        "    vm.player.stop()\n"
        "    vm.dispatcher.submit()\n",
        encoding="utf-8",
    )
    assert _core_access(bad) == [1, 2, 3, 5, 6]


def test_progress_and_seek_code_is_shared() -> None:
    """D-01/D-06: путь seek живёт в одном месте (transport.py), а не в трёх копиях."""
    owners = [path.name for path in sorted((UI).rglob("*.py")) if ".seek(" in path.read_text(encoding="utf-8")]
    assert "transport.py" in owners
    for name in ("mini.py", "nowplaying.py", "app_tray.py", "player_bar.py"):
        assert name not in owners, f"{name}: свой путь seek"


def test_widgets_reach_only_view_model_methods(make) -> None:
    rig = make()
    window, model = rig.window, rig.model
    calls: list[str] = []
    model.toggle = lambda: calls.append("toggle")  # type: ignore[method-assign]
    model.next = lambda: calls.append("next")  # type: ignore[method-assign]
    model.previous = lambda: calls.append("previous")  # type: ignore[method-assign]
    model.seek = lambda ms: calls.append(f"seek:{ms}")  # type: ignore[method-assign]
    rig.player.play_tracks([make_track(1)])
    window._refresh()
    window._open_mini()
    mini = window._mini_player()
    page = window._nowplaying
    actions = _actions(rig)

    actions["play"].trigger()
    actions["next"].trigger()
    actions["previous"].trigger()
    mini.play_button.click()
    mini.next_button.click()
    mini.prev_button.click()
    page.play_button.click()
    page.next_button.click()
    page.prev_button.click()
    for bar in (mini.progress, page.progress):
        bar.seek.setValue(int(bar.seek.maximum() / 2))
        bar.seek.sliderReleased.emit()

    assert calls[:3] == ["toggle", "next", "previous"]
    assert calls[3:6] == ["toggle", "next", "previous"]
    assert calls[6:9] == ["toggle", "next", "previous"]
    assert calls[9:] == ["seek:90000", "seek:90000"]
    assert window._tray._vm is model and mini._vm is model and page._vm is model


# --- B2: трей окна ---------------------------------------------------------
def test_window_without_tray_has_none(make) -> None:
    rig = make(tray=False)
    assert rig.window._tray is None


def test_default_availability_check(qapp, tmp_path, monkeypatch) -> None:
    from neurowave.ui.app import _build_window

    monkeypatch.setenv("NEUROWAVE_HOME", str(tmp_path))
    backend = NullBackend()
    backend.is_running = True
    player = PlayerService(adapter=FakeAdapter(), backend=backend, settings=Settings(), prefetch=False)
    model = PlayerViewModel(player, dispatcher=CommandDispatcher())
    window = _build_window(model)
    try:
        assert (window._tray is not None) == QSystemTrayIcon.isSystemTrayAvailable()
    finally:
        window._request_quit()
        model.close()


def test_tray_menu_items(make) -> None:
    rig = make()
    actions = _actions(rig)
    assert rig.icon.menu is rig.window._tray.menu
    assert rig.icon.visible
    assert actions["play"].text() == "Играть"
    assert actions["show"].text() == "Открыть окно"
    assert actions["mini"].text() == "Мини-плеер"
    assert actions["close"].text() == "Сворачивать в трей при закрытии"
    assert actions["close"].isCheckable() and not actions["close"].isChecked()
    assert actions["quit"].text() == "Выход"
    assert rig.window._tray.title_action.isEnabled() is False


def test_tray_refresh_updates_tooltip_labels_and_title(make) -> None:
    rig = make()
    actions = _actions(rig)
    assert rig.icon.tooltip == "NeuroWave"
    rig.player.play_tracks([make_track(1)])
    rig.window._refresh()
    assert rig.icon.tooltip == "NeuroWave — Artist 1 — Test Album — Song 1"
    assert actions["play"].text() == "Пауза"
    assert "Song 1" in rig.window._tray.title_action.text()
    actions["play"].trigger()
    _settle(rig)
    assert actions["play"].text() == "Играть"


def test_tray_title_escapes_mnemonics(make) -> None:
    rig = make()
    rig.player.play_tracks([make_track(1, title="Rock & Roll")])
    rig.window._refresh()
    assert "Rock && Roll" in rig.window._tray.title_action.text()


def test_tray_show_and_mini_actions(make) -> None:
    rig = make()
    window = rig.window
    _show(window)
    window.hide()
    _actions(rig)["show"].trigger()
    assert window.isVisible()
    _actions(rig)["mini"].trigger()
    mini = window._mini_player()
    assert mini is not None and mini.isVisible()
    assert window.isHidden()  # трей есть — главное окно прячется
    rig.icon.activated.emit(QSystemTrayIcon.ActivationReason.Trigger)  # щелчок по значку
    assert window.isVisible() and not mini.isVisible()


def test_tray_like_action_reflects_state_and_calls_controller(make) -> None:
    rig = make()
    window = rig.window
    likes = window._likes
    like = _actions(rig)["like"]
    window._refresh()
    assert like.isEnabled() is False  # трека нет
    rig.player.play_tracks([make_track(1)])
    window._refresh()
    assert like.isEnabled() is False  # каталога нет: причина в подсказке
    assert like.toolTip()
    toggled: list[str] = []
    likes.can_like = lambda track: (True, "")  # type: ignore[method-assign]
    likes.toggle = lambda track: toggled.append(track.title)  # type: ignore[method-assign]
    window._refresh()
    assert like.isEnabled() is True
    like.trigger()
    assert toggled == ["Song 1"]


# --- D-05 в трее ------------------------------------------------------------
def test_tray_error_notification_only_when_window_hidden(make) -> None:
    rig = make()
    window = rig.window
    _show(window)
    rig.player.play_tracks([make_track(1)])
    _fail(rig.player, "toggle_pause", PlayerError("сбой"))
    _actions(rig)["play"].trigger()
    _settle(rig)
    assert rig.icon.messages == []  # окно видно: ошибка в строке статуса
    assert "Ошибка:" in window._status.text()

    window.hide()
    _actions(rig)["play"].trigger()
    _settle(rig)
    assert len(rig.icon.messages) == 1
    assert "не удалось переключить воспроизведение" in rig.icon.messages[0]
    window._refresh()
    assert len(rig.icon.messages) == 1  # то же сообщение второй раз не показывается


# --- Гейт 3: текст исключения нигде не виден ---------------------------------
def test_secret_exception_never_reaches_tray_mini_or_status(make, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    rig = make()
    window = rig.window
    rig.player.play_tracks([make_track(1)])
    window._refresh()
    window._open_mini()
    mini = window._mini_player()
    _fail(rig.player, "toggle_pause", RuntimeError(f"Authorization: Bearer {SECRET} https://u:{SECRET}@host"))
    mini.play_button.click()
    _settle(rig)
    _fail(rig.player, "next_track", PlayerError(f"Bearer {SECRET}"))
    _actions(rig)["next"].trigger()
    _settle(rig)

    shown = [
        *rig.icon.messages,
        rig.icon.tooltip,
        *(action.text() + action.toolTip() for action in rig.window._tray.menu.actions()),
        *_texts(mini),
        *_texts(window._nowplaying),
        window._status.text(),
    ]
    assert not any(SECRET in text for text in shown)
    assert SECRET not in caplog.text
    assert mini.error_badge.isHidden() is False  # а сама ошибка видна


# --- B3 / гейт 2: close-to-tray и выход ---------------------------------------
def test_close_quits_by_default(make) -> None:
    rig = make(prefs=UiPreferences())
    assert rig.window._prefs.close_to_tray is False
    rig.window.close()
    assert rig.exits == [1]
    assert rig.window._loader._closed is True
    assert not rig.icon.visible
    assert list((Path(os.environ["NEUROWAVE_HOME"])).rglob("ui-state.json"))


def test_close_hides_to_tray_when_enabled(make) -> None:
    from PySide6.QtGui import QCloseEvent

    rig = make(prefs=UiPreferences(close_to_tray=True))
    window = rig.window
    _show(window)
    event = QCloseEvent()
    window.closeEvent(event)
    assert event.isAccepted() is False
    assert window.isHidden()
    assert rig.exits == []
    assert window._loader._closed is False
    assert rig.icon.messages == ["NeuroWave продолжает играть в трее"]
    window.show()
    window.closeEvent(QCloseEvent())
    assert rig.icon.messages == ["NeuroWave продолжает играть в трее"]  # уведомление один раз


def test_quit_from_tray_saves_state_closes_loader_and_exits(make) -> None:
    rig = make(prefs=UiPreferences(close_to_tray=True))
    window = rig.window
    _show(window)
    window.close()  # спрятали в трей
    assert window.isHidden() and rig.exits == []
    _actions(rig)["quit"].trigger()
    assert rig.exits == [1]
    assert window._loader._closed is True
    assert not rig.icon.visible
    saved = load_preferences(next(Path(os.environ["NEUROWAVE_HOME"]).rglob("ui-state.json")))
    assert saved.close_to_tray is True


def test_close_without_tray_always_quits(make) -> None:
    rig = make(tray=False, prefs=UiPreferences(close_to_tray=True))
    rig.window.close()
    assert rig.exits == [1]
    assert rig.window._loader._closed is True


def test_close_option_checkbox_with_and_without_tray(make) -> None:
    rig = make(prefs=UiPreferences())
    option = rig.window._close_option
    assert option.checkbox.isEnabled() and not option.checkbox.isChecked()
    option.checkbox.setChecked(True)
    assert rig.window._prefs.close_to_tray is True
    assert _actions(rig)["close"].isChecked()
    _actions(rig)["close"].setChecked(False)
    assert rig.window._prefs.close_to_tray is False
    assert not option.checkbox.isChecked()

    bare = make(tray=False, prefs=UiPreferences(close_to_tray=True))
    option = bare.window._close_option
    assert option.checkbox.isEnabled() is False
    assert not option.checkbox.isChecked()
    assert "трей" in option.note.text() and option.note.text()
    assert bare.window._prefs.close_to_tray is True  # сохранённый выбор не затираем


def test_close_option_is_visible_on_settings_page(make) -> None:
    from PySide6.QtWidgets import QCheckBox

    rig = make()
    rig.window._nav_buttons["settings"].click()
    page = rig.window._pages.currentWidget()
    assert page.findChildren(QCheckBox)


def test_window_state_keeps_new_fields(make) -> None:
    rig = make(prefs=UiPreferences(mini_pinned=True, mini_x=10, mini_y=20, close_to_tray=True))
    rig.window._request_quit()
    saved = load_preferences(next(Path(os.environ["NEUROWAVE_HOME"]).rglob("ui-state.json")))
    assert (saved.mini_pinned, saved.mini_x, saved.mini_y, saved.close_to_tray) == (True, 10, 20, True)


# --- B4: мини-плеер -------------------------------------------------------------
def test_mini_size_and_flags(make) -> None:
    rig = make()
    rig.window._open_mini()
    mini = rig.window._mini_player()
    assert (mini.width(), mini.height()) == (420, 160)
    assert mini.windowFlags() & Qt.WindowType.Tool
    assert mini.cover.text() == "♪"
    assert mini.like_button.objectName() == "IconButton"


def test_mini_long_text_is_elided_with_tooltip(make) -> None:
    rig = make()
    window = rig.window
    long_title = "Очень длинное название " * 14
    rig.player.play_tracks([make_track(1, title=long_title, artists=("Исполнитель " * 30,))])
    window._open_mini()
    mini = window._mini_player()
    _process()
    window._refresh()
    _process()
    assert "…" in mini.title.text() and mini.title.toolTip() == long_title
    assert "…" in mini.subtitle.text()
    assert (mini.width(), mini.height()) == (420, 160)
    assert mini.minimumSizeHint().width() <= 420


def test_mini_unknown_duration_shows_placeholder_and_disables_seek(make) -> None:
    rig = make()
    window = rig.window
    rig.player.play_tracks([make_track(1, duration_ms=None)])
    rig.model.set_position(5_000)
    window._open_mini()
    mini = window._mini_player()
    window._refresh()
    assert mini.progress.time_label.text() == "0:05 / --:--"
    assert mini.progress.seek.isEnabled() is False
    calls: list[int] = []
    rig.model.seek = lambda ms: calls.append(ms)  # type: ignore[method-assign]
    mini.progress.seek.setValue(500)
    mini.progress.seek.sliderReleased.emit()
    assert calls == []
    rig.player.play_tracks([make_track(2)])
    window._refresh()
    assert mini.progress.seek.isEnabled() is True
    assert mini.progress.time_label.text().endswith("3:00")


def test_progress_control_is_shared_between_bar_mini_and_page(make) -> None:
    from neurowave.ui.components.transport import ProgressControl

    rig = make()
    rig.window._open_mini()
    assert isinstance(rig.window._player_bar.progress, ProgressControl)
    assert isinstance(rig.window._mini_player().progress, ProgressControl)
    assert isinstance(rig.window._nowplaying.progress, ProgressControl)
    assert rig.window._player_bar.seek is rig.window._player_bar.progress.seek


def test_mini_heart_uses_like_controller(make) -> None:
    rig = make()
    window = rig.window
    rig.player.play_tracks([make_track(1)])
    window._open_mini()
    mini = window._mini_player()
    window._refresh()
    assert mini.like_button.isEnabled() is False and mini.like_button.text() == "♡"
    assert mini.like_button.toolTip()  # причина: каталога нет
    toggled: list[str] = []
    window._likes.can_like = lambda track: (True, "")  # type: ignore[method-assign]
    window._likes.toggle = lambda track: toggled.append(track.title)  # type: ignore[method-assign]
    window._refresh()
    assert mini.like_button.isEnabled() is True
    mini.like_button.click()
    assert toggled == ["Song 1"]


def test_mini_pin_sets_flag_and_is_remembered(make) -> None:
    rig = make(prefs=UiPreferences())
    window = rig.window
    window._open_mini()
    mini = window._mini_player()
    assert not mini.windowFlags() & Qt.WindowType.WindowStaysOnTopHint
    mini.pin_button.click()
    assert mini.windowFlags() & Qt.WindowType.WindowStaysOnTopHint
    assert mini.isVisible()  # смена флага не прячет окно
    assert window._prefs.mini_pinned is True
    mini.pin_button.click()
    assert not mini.windowFlags() & Qt.WindowType.WindowStaysOnTopHint
    mini.pin_button.click()
    window._request_quit()
    saved = load_preferences(next(Path(os.environ["NEUROWAVE_HOME"]).rglob("ui-state.json")))
    assert saved.mini_pinned is True


def test_mini_pinned_from_saved_state(make) -> None:
    rig = make(prefs=UiPreferences(mini_pinned=True))
    rig.window._open_mini()
    mini = rig.window._mini_player()
    assert mini.windowFlags() & Qt.WindowType.WindowStaysOnTopHint
    assert mini.pin_button.isChecked()


def test_mini_position_is_remembered_and_clamped(make) -> None:
    rig = make(prefs=UiPreferences())
    window = rig.window
    window._open_mini()
    mini = window._mini_player()
    mini.move(120, 90)
    _process()
    assert (window._prefs.mini_x, window._prefs.mini_y) == (120, 90)
    mini.close_silently()
    window._open_mini()
    assert (mini.x(), mini.y()) == (120, 90)

    far = make(prefs=UiPreferences(mini_x=90_000, mini_y=90_000))
    far.window._open_mini()
    _process()
    assert far.window._prefs.mini_x is None  # вне экрана: положение сброшено
    assert far.window._mini_player().x() < 800


def test_player_bar_button_opens_mini_and_hides_main_with_tray(make) -> None:
    rig = make()
    window = rig.window
    _show(window)
    button = window._player_bar.mini_button
    assert button.objectName() == "IconButton" and button.toolTip() == "Мини-плеер"
    button.click()
    mini = window._mini_player()
    assert mini.isVisible() and window.isHidden()


def test_mini_without_tray_minimizes_main(make) -> None:
    rig = make(tray=False)
    window = rig.window
    _show(window)
    window._open_mini()
    assert window.isMinimized()
    assert window._mini_player().isVisible()


def test_mini_restore_button_returns_main_window(make) -> None:
    rig = make()
    window = rig.window
    _show(window)
    window._open_mini()
    mini = window._mini_player()
    mini.restore_button.click()
    assert window.isVisible() and not mini.isVisible()
    assert rig.exits == []  # закрытие мини — не выход


def test_closing_mini_with_window_manager_restores_main(make) -> None:
    rig = make()
    window = rig.window
    _show(window)
    window._open_mini()
    window._mini_player().close()
    assert window.isVisible()


def test_quit_closes_mini_without_restoring_main(make) -> None:
    rig = make(prefs=UiPreferences())
    window = rig.window
    _show(window)
    window._open_mini()
    mini = window._mini_player()
    _actions(rig)["quit"].trigger()
    assert not mini.isVisible() and window.isHidden()
    assert rig.exits == [1]


def test_mini_error_badge_and_status_d05(make) -> None:
    rig = make()
    window = rig.window
    rig.player.play_tracks([make_track(1)])
    window._open_mini()
    mini = window._mini_player()
    assert mini.error_badge.isHidden()
    _fail(rig.player, "toggle_pause", PlayerError("mpv не отвечает"))
    mini.play_button.click()
    _settle(rig)
    assert "не удалось переключить воспроизведение" in window._status.text()
    assert mini.error_badge.isHidden() is False
    assert mini.error_badge.text() == "⚠"
    assert "не удалось переключить воспроизведение" in mini.error_badge.toolTip()
    assert "не удалось переключить воспроизведение" in window._nowplaying.status.text()
    del rig.player.toggle_pause  # снять подмену: дальше работает настоящий метод
    mini.play_button.click()
    _settle(rig)
    assert mini.error_badge.isHidden()
    assert "Ошибка" not in window._status.text()


# --- B5: Now Playing ------------------------------------------------------------
def test_nowplaying_section_follows_queue() -> None:
    ids = [item.id for item in SECTIONS]
    assert ids.index("nowplaying") == ids.index("queue") + 1
    item = section("nowplaying")
    assert item.title == "Сейчас играет" and item.ready and item.group == "music"


def test_nowplaying_page_is_selectable_and_restored(make) -> None:
    rig = make()
    window = rig.window
    window._nav_buttons["nowplaying"].click()
    assert window._pages.currentWidget() is window._nowplaying
    restored = make(prefs=UiPreferences(section="nowplaying"))
    assert restored.window._pages.currentWidget() is restored.window._nowplaying
    assert restored.window._nav_buttons["nowplaying"].isChecked()


def test_nowplaying_shows_track_with_u01_and_d06(make) -> None:
    rig = make()
    window = rig.window
    page = window._nowplaying
    long_title = "Очень длинное название " * 14
    rig.player.play_tracks([make_track(1, title=long_title, duration_ms=None)])
    rig.model.set_position(7_000)
    window._nav_buttons["nowplaying"].click()
    _show(window, 900, 600)
    window._refresh()
    _process()
    assert "…" in page.title.text() and page.title.toolTip() == long_title
    assert page.progress.time_label.text() == "0:07 / --:--"
    assert page.progress.seek.isEnabled() is False
    assert window.minimumSizeHint().width() <= 900 and window.width() == 900
    assert page.play_button.text() == "⏸"


def test_nowplaying_mode_switches_are_visible_and_disabled_with_reason(make) -> None:
    page = make().window._nowplaying
    assert set(page.mode_buttons) == {"minimal", "album", "spectrum", "franky"}
    assert page.mode_buttons["minimal"].isChecked() and page.mode_buttons["minimal"].isEnabled()
    # Album Focus и Franky доступны. Spectrum пока отключён.
    assert page.mode_buttons["album"].isEnabled()
    assert "обложк" in page.mode_buttons["album"].toolTip()
    assert not page.mode_buttons["spectrum"].isEnabled()
    assert "появ" in page.mode_buttons["spectrum"].toolTip().lower()
    assert "UI-07" in page.mode_buttons["spectrum"].toolTip()
    assert page.mode_buttons["franky"].isEnabled()
    assert "Franky 2.0" in page.mode_buttons["franky"].toolTip()
    assert page.mode_note.text()


def test_nowplaying_mode_pref_unknown_falls_back_to_minimal(make) -> None:
    page = make(prefs=UiPreferences(nowplaying_mode="spectrum")).window._nowplaying
    assert page.mode_buttons["minimal"].isChecked()
    assert not page.mode_buttons["spectrum"].isChecked()


def test_nowplaying_shows_command_error(make) -> None:
    rig = make()
    rig.player.play_tracks([make_track(1)])
    _fail(rig.player, "next_track", PlayerError("очередь пуста"))
    rig.window._nowplaying.next_button.click()
    _settle(rig)
    assert "не удалось переключить трек" in rig.window._nowplaying.status.text()


# --- B5 / гейт 5: полный экран ------------------------------------------------------
def test_fullscreen_hides_chrome_and_escape_exits(make) -> None:
    from PySide6.QtTest import QTest

    rig = make()
    window = rig.window
    _show(window)
    window._enter_fullscreen()
    _process()
    assert window._is_fullscreen() and window.isFullScreen()
    assert window._pages.currentWidget() is window._nowplaying
    assert window._sidebar.isHidden() and window._topbar.isHidden() and window._player_bar.isHidden()
    assert window._nowplaying.fullscreen_button.text() != "⛶ Полный экран"

    QTest.keyClick(window, Qt.Key.Key_Escape)
    _process()
    assert not window._is_fullscreen() and not window.isFullScreen()
    assert not window._sidebar.isHidden() and not window._topbar.isHidden() and not window._player_bar.isHidden()
    assert window._nowplaying.fullscreen_button.text() == "⛶ Полный экран"


def test_escape_outside_fullscreen_does_nothing(make) -> None:
    from PySide6.QtTest import QTest

    rig = make()
    window = rig.window
    _show(window)
    QTest.keyClick(window, Qt.Key.Key_Escape)
    assert window.isVisible() and not window._is_fullscreen()


def test_f11_and_button_toggle_fullscreen(make) -> None:
    from PySide6.QtTest import QTest

    rig = make()
    window = rig.window
    _show(window)
    QTest.keyClick(window, Qt.Key.Key_F11)
    assert window._is_fullscreen()
    QTest.keyClick(window, Qt.Key.Key_F11)
    assert not window._is_fullscreen()
    window._nav_buttons["nowplaying"].click()
    window._nowplaying.fullscreen_button.click()
    assert window._is_fullscreen()
    window._nowplaying.fullscreen_button.click()
    assert not window._is_fullscreen()


def test_fullscreen_restores_maximized_window(make) -> None:
    rig = make(prefs=UiPreferences(maximized=True))
    window = rig.window
    _show(window)
    window._enter_fullscreen()
    window._exit_fullscreen()
    _process()
    assert window.isMaximized()


def test_opening_mini_leaves_fullscreen(make) -> None:
    rig = make()
    window = rig.window
    _show(window)
    window._enter_fullscreen()
    window._open_mini()
    assert not window._is_fullscreen()
    assert not window._sidebar.isHidden()


def test_idle_hider_hides_controls_and_motion_restores_them(make) -> None:
    from PySide6.QtCore import QEvent, QPointF
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication

    clock = Clock()
    rig = make(clock=clock, idle_tick_ms=7)
    window = rig.window
    page = window._nowplaying
    assert page._timer.interval() == 7  # интервал инъецируется
    _show(window)
    window._enter_fullscreen()
    assert page._timer.isActive() and not page.controls.isHidden()

    clock.now += 2_999
    page.tick()
    assert not page.controls.isHidden()
    clock.now += 1
    page.tick()
    assert page.controls.isHidden() and page.header.isHidden()

    move = QMouseEvent(
        QEvent.Type.MouseMove,
        QPointF(5, 5),
        QPointF(5, 5),
        Qt.MouseButton.NoButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    QApplication.sendEvent(page, move)
    assert not page.controls.isHidden() and not page.header.isHidden()
    clock.now += 3_000
    page.tick()
    assert page.controls.isHidden()


def test_key_press_returns_controls(make) -> None:
    from PySide6.QtTest import QTest

    clock = Clock()
    rig = make(clock=clock)
    window = rig.window
    page = window._nowplaying
    _show(window)
    window._enter_fullscreen()
    clock.now += 5_000
    page.tick()
    assert page.controls.isHidden()
    QTest.keyClick(page, Qt.Key.Key_Shift)
    assert not page.controls.isHidden()


def test_idle_timer_fires_by_itself_with_short_interval(make) -> None:
    from PySide6.QtTest import QTest

    clock = Clock()
    rig = make(clock=clock, idle_tick_ms=1)
    window = rig.window
    _show(window)
    window._enter_fullscreen()
    clock.now += 10_000
    QTest.qWait(30)  # миллисекунды: сам QTimer вызывает tick()
    assert window._nowplaying.controls.isHidden()


def test_idle_timer_stops_outside_fullscreen(make) -> None:
    rig = make()
    page = rig.window._nowplaying
    assert not page._timer.isActive()
    _show(rig.window)
    rig.window._enter_fullscreen()
    assert page._timer.isActive()
    rig.window._exit_fullscreen()
    assert not page._timer.isActive() and page.controls.isHidden()
    assert rig.window._player_bar.isVisible()


def test_external_controls_remain_hidden_outside_fullscreen(make) -> None:
    clock = Clock()
    rig = make(clock=clock)
    page = rig.window._nowplaying
    clock.now += 60_000
    page.tick()
    assert page.controls.isHidden()
    assert not rig.window._player_bar.isHidden()


def test_state_update_works_with_plain_ui_state(make) -> None:
    """Страницы принимают готовый ``UiState`` (так их кормит ``refresh``)."""
    rig = make()
    page = rig.window._nowplaying
    page.update_state(UiState(title="Тест", subtitle="Кто-то", duration_ms=60_000, position_ms=30_000))
    assert page.title.full_text() == "Тест" and page.subtitle.full_text() == "Кто-то"
    assert page.progress.seek.value() == page.progress.seek.maximum() // 2


def test_quit_still_exits_when_a_cleanup_step_fails(make, caplog) -> None:
    """Сбой при уборке не оставляет процесс без окна: on_exit вызывается всё равно."""
    rig = make()
    _show(rig.window)

    def broken() -> None:
        raise RuntimeError("token=SECRET-QUIT-1")

    rig.window._loader.close = broken
    rig.window._request_quit()
    _process()
    assert rig.exits == [1]
    assert "SECRET-QUIT-1" not in caplog.text


def test_franky_v2_lifecycle_skip_seek_and_like(make) -> None:
    rig = make(prefs=UiPreferences(nowplaying_mode="franky", franky_auto=True))
    win = rig.window
    _show(win)
    win._sidebar.select("nowplaying")
    _process()
    panel = win._nowplaying.franky
    assert panel.isVisible() and panel._timer.isActive()
    rig.player.play_tracks([make_track(i) for i in range(1, 9)])
    panel.advance()
    assert panel.engine.playing
    for _ in range(5):
        rig.model.next()
        assert rig.model.dispatcher.wait_idle(3)
        panel.advance()
    assert panel.pose.emotion == "skips"
    epoch = panel.engine.generation
    rig.model.seek(3200)
    assert rig.model.dispatcher.wait_idle(3)
    panel.advance()
    assert panel.engine.generation == epoch + 1
    assert panel.pose.emotion == "neutral"
    panel.snapshot(rig.model.snapshot())
    track = rig.player.current_track
    win._likes.book.begin(track, "like")
    panel._like_changed()
    assert panel.pose.emotion == "neutral"
    win._likes.book.confirm(track.key, "like", True)
    panel._like_changed()
    panel.advance()
    assert panel.pose.emotion == "wink-left"
    panel.reduce.setChecked(True)
    assert panel.engine.reduced and not panel.audio.isEnabled()
    rig.player.toggle_pause()
    panel.advance()
    assert not panel.engine.playing
    win._nowplaying.mode_buttons["minimal"].click()
    _process()
    assert not panel._timer.isActive()
    assert not panel._unsubscribe and not panel.engine.visible
    assert not panel.portrait._process
    win._nowplaying.mode_buttons["franky"].click()
    _process()
    assert len(panel._unsubscribe) == 2
    assert not panel.engine.playing


def test_franky_reports_final_failure_after_queue_finished(make):
    rig = make(prefs=UiPreferences(nowplaying_mode="franky", franky_auto=True))
    win = rig.window
    _show(win)
    win._sidebar.select("nowplaying")
    _process()
    panel = win._nowplaying.franky
    rig.player.adapter.fail_ids.update(str(i) for i in range(10))
    from neurowave.errors import TrackUnavailable
    with pytest.raises(TrackUnavailable):
        rig.player.play_tracks([make_track(i) for i in range(1, 9)])
    panel.advance()
    assert not panel.engine.playing and panel.pose.emotion == "failed"
    win._nowplaying._show_controls(False)
    assert panel._options_row.isHidden()
    win._nowplaying._show_controls(True)
    assert not panel._options_row.isHidden()


def test_franky_small_window_and_global_motion_preference(make) -> None:
    settings = UiPreferences(nowplaying_mode="franky", franky_auto=True, franky_audio=True)
    rig = make(prefs=settings)
    rig.player.settings.reduced_motion = True
    win = rig.window
    _show(win)
    win.resize(900, 600)
    win._sidebar.select("nowplaying")
    _process()
    page = win._nowplaying
    panel = page.franky
    assert panel.engine.reduced and panel.reduce.isChecked() and not panel.reduce.isEnabled()
    assert not panel.audio.isEnabled() and not panel.auto.isEnabled()
    assert not settings.franky_reduced
    assert panel.portrait.height() > 0
    assert panel.portrait.geometry().bottom() < panel._options_row.geometry().top()
    rig.player.settings.reduced_motion = False
    panel.advance()
    assert not panel.engine.reduced and panel.reduce.isEnabled() and not panel.reduce.isChecked()
    assert panel.audio.isEnabled() and panel.audio.isChecked()
    page._show_controls(False)
    assert panel._options_row.isHidden() and not panel.portrait.isHidden()
    page._show_controls(True)
    assert panel.auto.isVisible() and not page.mode_note.isVisible()


def test_franky_navigation_reuses_nowplaying_and_fullscreen_controls(make) -> None:
    rig = make()
    window = rig.window
    _show(window, 900, 600)
    page = window._nowplaying
    window._sidebar.select("franky")
    _process()
    panel = page.franky
    assert panel is not None and panel.isVisible()
    assert page.mode_buttons["franky"].isChecked()
    assert page.controls.isHidden() and window._player_bar.isVisible()
    assert page.rect().contains(panel.mapTo(page, panel.rect().center()))
    window._sidebar.select("home")
    _process()
    assert not panel._timer.isActive()
    window._sidebar.select("franky")
    _process()
    assert page.franky is panel and panel._timer.isActive()
    page.mode_buttons["album"].click()
    assert window._sidebar.buttons["nowplaying"].isChecked()
    assert panel.isHidden() and page.mode_buttons["album"].isChecked()
    window._sidebar.select("franky")
    assert page.franky is panel and panel.isVisible()
    window._enter_fullscreen()
    _process()
    assert page.controls.isVisible() and window._player_bar.isHidden()
    window._exit_fullscreen()
    _process()
    assert page.controls.isHidden() and window._player_bar.isVisible()


def test_franky_checkbox_draws_checkmark_and_disabled_state(make) -> None:
    rig = make(prefs=UiPreferences(nowplaying_mode="franky"))
    window = rig.window
    _show(window)
    window._sidebar.select("nowplaying")
    _process()
    check = window._nowplaying.franky.auto
    check.setChecked(True)
    _process()
    checked = check.grab().toImage()
    # The indicator has both a lime surface and a dark checkmark inside it.
    scale = checked.devicePixelRatio()
    colors = [checked.pixelColor(int(x * scale), int(y * scale)) for x in range(3, 13) for y in range(3, 13)]
    assert any(c.green() > 220 and c.red() > 140 and c.blue() < 130 for c in colors)
    assert any(c.red() < 80 and c.green() < 100 and c.blue() < 80 for c in colors)
    # Disabled — только через настоящий путь панели: «Меньше движения»
    # выключает auto в _sync_motion. Ручной setEnabled(False) панель
    # возвращает обратно при ближайшем снимке состояния, и тест зависел
    # от того, успеет ли таймер/снимок между setEnabled и grab().
    window._nowplaying.franky.reduce.setChecked(True)
    _process()
    assert not check.isEnabled()
    disabled = check.grab().toImage()
    assert disabled != checked


def test_startup_focus_preserves_space_and_search_is_keyboard_accessible(make) -> None:
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    rig = make()
    window = rig.window
    calls = []
    rig.model.toggle = lambda: calls.append("toggle")
    _show(window)
    window.activateWindow()
    _process()
    assert QApplication.focusWidget() is window
    QTest.keyClick(window, Qt.Key.Key_Space)
    assert calls == ["toggle"]
    search = window._topbar.search
    search.setFocus()
    _process()
    assert QApplication.focusWidget() is search
    QTest.keyClick(search, Qt.Key.Key_Space)
    assert calls == ["toggle"]


def test_nowplaying_suppresses_duplicate_playing_status_only(make) -> None:
    page = make().window._nowplaying
    page.show_status("Играет · Rammstein — Sonne")
    assert page.status.full_text() == ""
    page.show_status("Играет")
    assert page.status.full_text() == ""
    for text in ("Пауза · Rammstein — Sonne", "Загрузка", "Аудиовыход · Наушники", "Ошибка: недоступно"):
        page.show_status(text, error=text.startswith("Ошибка"))
        assert page.status.full_text() == text
    page.show_status("Играет · ошибка", error=True)
    assert page.status.full_text() == "Играет · ошибка"
    assert "F11" in page.mode_note.text() and "UI-07" not in page.mode_note.text()
    spectrum = page.mode_buttons["spectrum"]
    assert not spectrum.isEnabled() and "скоро" in spectrum.text().lower()
    assert "UI-07" in spectrum.toolTip()
