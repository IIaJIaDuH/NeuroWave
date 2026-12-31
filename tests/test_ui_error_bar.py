"""Полоса ошибки в окне: полный текст, действие по виду ошибки, снятие по успеху (Qt offscreen)."""

from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

pytest.importorskip("PySide6.QtWidgets", reason="нет PySide6")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from neurowave.audio import NullBackend  # noqa: E402
from neurowave.audio.dsp_profiles import DspError  # noqa: E402
from neurowave.config import Settings  # noqa: E402
from neurowave.dispatcher import CommandDispatcher  # noqa: E402
from neurowave.errors import (  # noqa: E402
    AuthError,
    NetworkError,
    PlayerError,
    SubscriptionRequired,
    TrackUnavailable,
    error_kind,
)
from neurowave.player import PlayerService  # noqa: E402
from neurowave.ui.data.error_notice import DIAGNOSTICS, LOGIN, RETRY, SOUND_LAB, RETRY_WAVE, action_for  # noqa: E402
from neurowave.ui.viewmodel import PlayerViewModel  # noqa: E402
from tests.conftest import FakeAdapter, make_track  # noqa: E402


@pytest.mark.parametrize(
    ("error", "command", "expected"),
    [
        (TrackUnavailable("x"), "play-tracks", RETRY),
        (NetworkError("x"), "next", RETRY),
        (NetworkError("x"), "wave", RETRY_WAVE),
        (PlayerError("x"), "", RETRY),
        (AuthError("x"), "toggle", LOGIN),
        (AuthError("x"), "", LOGIN),
        (DspError("x"), "toggle", SOUND_LAB),
        (PlayerError("x"), "apply-profile", SOUND_LAB),
        (PlayerError("x"), "remove-at", DIAGNOSTICS),
        (TrackUnavailable("x"), "play-next", DIAGNOSTICS),
        (SubscriptionRequired("x"), "play-tracks", DIAGNOSTICS),
        (ValueError("x"), "next", DIAGNOSTICS),
    ],
)
def test_action_is_chosen_by_error_type_and_command(error, command, expected) -> None:
    assert action_for(error_kind(error), command) == expected


@pytest.fixture(scope="module")
def qapp():
    yield QApplication.instance() or QApplication([])


@pytest.fixture
def env(qapp, tmp_path, monkeypatch):
    from neurowave.ui.app import _build_window

    monkeypatch.setenv("NEUROWAVE_HOME", str(tmp_path))
    backend = NullBackend()
    backend.is_running = True
    adapter = FakeAdapter()
    player = PlayerService(adapter=adapter, backend=backend, settings=Settings(), prefetch=False)
    model = PlayerViewModel(player, dispatcher=CommandDispatcher())
    window = _build_window(model, tray_factory=lambda: None)
    window.resize(900, 600)
    window.show()
    yield window, model, player, adapter
    window.close()
    model.close()


def _settle(window, model) -> None:
    assert model.dispatcher.wait_idle(3)
    window._refresh()
    QTest.qWait(10)


def _fail_all(adapter) -> None:
    adapter.fail_ids = {"1", "2", "3"}


def test_failed_start_shows_full_text_and_retry_plays(env) -> None:
    window, model, player, adapter = env
    bar = window._error_bar
    assert not bar.isVisible()
    _fail_all(adapter)
    model.play_tracks([make_track(1), make_track(2), make_track(3)])
    _settle(window, model)
    assert bar.isVisible()
    assert "Не удалось запустить ни один трек" in bar.text()
    assert "track 1 unavailable" in bar.text()  # причина, а не только итог
    assert bar.action_button.text() == "Повторить"
    assert window._status.text().startswith("Ошибка:")  # строка статуса остаётся
    adapter.fail_ids = set()
    bar.action_button.click()
    _settle(window, model)
    assert player.state.status.value == "playing"
    assert not bar.isVisible()


def test_automatic_failure_opens_bar_and_next_track_clears_it(env) -> None:
    window, model, player, adapter = env
    bar = window._error_bar
    player.play_tracks([make_track(1), make_track(2), make_track(3)])
    _settle(window, model)
    _fail_all(adapter)
    player._handle_end("eof", player._load_token)
    _settle(window, model)
    assert bar.isVisible() and "Воспроизведение остановлено" in bar.text()
    assert bar.action_button.text() == "Повторить"
    adapter.fail_ids = set()
    player.play_current()
    _settle(window, model)
    assert not bar.isVisible()


def test_single_last_track_failure_is_shown(env) -> None:
    window, model, player, adapter = env
    player.play_tracks([make_track(1), make_track(2)])
    _settle(window, model)
    _fail_all(adapter)
    player._handle_end("eof", player._load_token)  # один отказ, очередь кончилась
    _settle(window, model)
    assert window._error_bar.isVisible() and "track 2 unavailable" in window._error_bar.text()


def test_skipped_track_does_not_open_bar(env) -> None:
    window, model, player, adapter = env
    adapter.fail_ids = {"1"}
    model.play_tracks([make_track(1), make_track(2)])
    _settle(window, model)
    assert player.current_track.id == "2" and not window._error_bar.isVisible()


@pytest.mark.parametrize(
    ("error", "command", "label", "page", "section"),
    [
        (AuthError("Нужен вход"), "toggle", "Как войти", "settings", "sources"),
        (DspError("плохой профиль"), "profile", "Открыть Sound Lab", "soundlab", None),
        (SubscriptionRequired("нужна подписка"), "toggle", "Диагностика", "settings", "diagnostics"),
    ],
)
def test_action_opens_the_right_page(env, error, command, label, page, section) -> None:
    window, model, _player, _adapter = env
    model.dispatcher.submit(command, lambda: (_ for _ in ()).throw(error))
    _settle(window, model)
    bar = window._error_bar
    assert bar.action_button.text() == label
    bar.action_button.click()
    opened = "nowplaying" if page == "franky" else page
    assert window._nav_buttons[opened].isChecked()
    if section:
        assert window._settings.section_id == section


def test_close_hides_until_new_error_and_success_clears(env) -> None:
    window, model, _player, _adapter = env
    bar = window._error_bar

    def fail() -> None:
        raise NetworkError("нет сети")

    model.dispatcher.submit("next", fail)
    _settle(window, model)
    bar.close_button.click()
    window._refresh()
    assert not bar.isVisible()
    model.dispatcher.submit("next", fail)
    _settle(window, model)
    assert bar.isVisible()
    model.dispatcher.submit("volume", lambda: None)
    _settle(window, model)
    assert not bar.isVisible()


def test_secrets_are_hidden_in_command_and_player_errors(env) -> None:
    window, model, player, _adapter = env

    def fail() -> None:
        raise NetworkError("Authorization: Bearer SECRET1 token=SECRET2")

    model.dispatcher.submit("next", fail)
    _settle(window, model)
    assert window._error_bar.isVisible() and "SECRET" not in window._error_bar.text()
    model.on_event("failed", {"error": "cookie: SECRET3", "kind": "network"})
    window._refresh()
    assert "SECRET" not in window._error_bar.text()


def test_long_text_wraps_inside_900_and_buttons_stay(env) -> None:
    window, model, _player, _adapter = env
    bar = window._error_bar

    def fail() -> None:
        raise NetworkError("очень длинное объяснение " * 8 + "/каталог" * 20)

    model.dispatcher.submit("next", fail)
    _settle(window, model)
    assert window.width() == 900
    assert bar.message.height() >= bar.message.heightForWidth(bar.message.width())
    for button in (bar.action_button, bar.close_button):
        assert button.isVisible() and bar.rect().contains(button.geometry())
    assert bar.geometry().bottom() < window._player_bar.geometry().top()
    assert window._player_bar.geometry().bottom() < window.centralWidget().height()


def test_bar_is_keyboard_accessible_and_named(env) -> None:
    window, model, _player, _adapter = env
    bar = window._error_bar

    def fail() -> None:
        raise SubscriptionRequired("нужна подписка")

    model.dispatcher.submit("next", fail)
    _settle(window, model)
    assert bar.accessibleName() == "Ошибка"
    assert "нужна подписка" in bar.message.accessibleName()
    assert bar.close_button.accessibleName() == "Закрыть сообщение об ошибке"
    for button in (bar.action_button, bar.close_button):
        assert button.focusPolicy() & Qt.FocusPolicy.TabFocus
    window.activateWindow()
    bar.close_button.setFocus()
    QTest.keyClick(bar.close_button, Qt.Key.Key_Return)
    assert not bar.isVisible()


def test_fullscreen_hides_bar_and_returns_it(env) -> None:
    window, model, _player, _adapter = env

    def fail() -> None:
        raise NetworkError("нет сети")

    model.dispatcher.submit("next", fail)
    _settle(window, model)
    window._enter_fullscreen()
    window._refresh()
    assert not window._error_bar.isVisible()
    window._exit_fullscreen()
    assert window._error_bar.isVisible()
