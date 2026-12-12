"""Диспетчер: липкие команды и слушатели отмены.

Липкая команда (`sticky=True`) переживает смену поколения: навигация не
должна молча отменять громкость, выход или сохранение настройки. Обычная
отменённая команда обязана стать видимой подписчикам через слушатель отмены.
"""

from __future__ import annotations

import threading

import pytest

from neurowave.dispatcher import Command, CommandDispatcher


@pytest.fixture
def dispatcher():
    instance = CommandDispatcher()
    yield instance
    instance.shutdown()


def _blocker(dispatcher: CommandDispatcher) -> tuple[threading.Event, threading.Event]:
    """Занять рабочий поток, чтобы следующие команды остались в очереди."""
    started = threading.Event()
    release = threading.Event()

    def hold() -> None:
        started.set()
        release.wait(5)

    dispatcher.submit("hold", hold)
    assert started.wait(5)
    return started, release


def test_sticky_command_survives_generation_bump(dispatcher) -> None:
    _, release = _blocker(dispatcher)
    ran: list[str] = []
    command = dispatcher.submit("set_volume", lambda: ran.append("volume"), sticky=True)
    dispatcher.bump_generation()
    release.set()
    assert dispatcher.result(command, timeout=5) is None
    assert ran == ["volume"]
    assert command.cancelled is False


def test_plain_command_is_cancelled_and_listener_sees_it(dispatcher) -> None:
    _, release = _blocker(dispatcher)
    seen: list[tuple[int, str]] = []
    dispatcher.add_cancel_listener(lambda c: seen.append((c.id, c.name)))
    ran: list[str] = []
    command = dispatcher.submit("seek", lambda: ran.append("seek"))
    dispatcher.bump_generation()
    release.set()
    assert command.done.wait(5)
    assert command.cancelled is True
    assert ran == []
    assert seen == [(command.id, "seek")]


def test_cancel_pending_skips_sticky_command(dispatcher) -> None:
    _, release = _blocker(dispatcher)
    ran: list[str] = []
    sticky = dispatcher.submit("save_setting", lambda: ran.append("save"), sticky=True)
    plain = dispatcher.submit("toggle", lambda: ran.append("toggle"))
    cancelled_names: list[str] = []
    dispatcher.add_cancel_listener(lambda c: cancelled_names.append(c.name))
    dispatcher.bump_generation()
    count = dispatcher.cancel_pending()
    release.set()
    assert dispatcher.result(sticky, timeout=5) is None
    assert plain.done.wait(5)
    assert plain.cancelled is True
    assert sticky.cancelled is False
    assert count == 1
    assert cancelled_names == ["toggle"]
    assert ran == ["save"]


def test_failing_cancel_listener_does_not_break_worker(dispatcher) -> None:
    _, release = _blocker(dispatcher)

    def broken(command: Command) -> None:
        raise RuntimeError("boom")

    dispatcher.add_cancel_listener(broken)
    dispatcher.submit("seek", lambda: None)
    dispatcher.bump_generation()
    release.set()
    # Следующая команда текущего поколения обязана выполниться.
    assert dispatcher.run("next", lambda: 42, timeout=5) == 42


def test_remove_cancel_listener_stops_notifications(dispatcher) -> None:
    _, release = _blocker(dispatcher)
    seen: list[str] = []

    def listener(command: Command) -> None:
        seen.append(command.name)

    dispatcher.add_cancel_listener(listener)
    dispatcher.remove_cancel_listener(listener)
    command = dispatcher.submit("seek", lambda: None)
    dispatcher.bump_generation()
    release.set()
    assert command.done.wait(5)
    assert seen == []


def test_cancelled_stat_counts_only_really_cancelled(dispatcher) -> None:
    _, release = _blocker(dispatcher)
    dispatcher.submit("volume", lambda: None, sticky=True)
    dispatcher.submit("seek", lambda: None)
    dispatcher.bump_generation()
    release.set()
    assert dispatcher.run("after", lambda: "ok", timeout=5) == "ok"
    assert dispatcher.stats["cancelled"] == 1
