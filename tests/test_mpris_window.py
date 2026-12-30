"""MPRIS окна: настоящая приватная шина, внешний клиент и окно offscreen.

Без ``dbus-daemon``, dbus-next или PySide6 тесты пропускаются.
"""

from __future__ import annotations

import gc
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

pytest.importorskip("PySide6.QtWidgets", reason="нет PySide6")
pytest.importorskip("dbus_next", reason="нет dbus-next")

from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from neurowave.audio import NullBackend  # noqa: E402
from neurowave.config import Settings  # noqa: E402
from neurowave.dispatcher import CommandDispatcher  # noqa: E402
from neurowave.integrations.mpris import BUS_NAME, MprisController  # noqa: E402
from neurowave.integrations.mpris_dbus import MprisService  # noqa: E402
from neurowave.player import PlayerService  # noqa: E402
from neurowave.state import PlayerStatus  # noqa: E402
from neurowave.ui.viewmodel import PlayerViewModel  # noqa: E402
from tests.conftest import FakeAdapter, make_track  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]

# Внешний клиент: отдельный процесс, как playerctl или панель.
CLIENT = """
import asyncio, sys
from dbus_next.aio import MessageBus
NAME = "org.mpris.MediaPlayer2.neurowave"
PATH = "/org/mpris/MediaPlayer2"

async def main(action):
    bus = await MessageBus().connect()
    for _ in range(100):
        try:
            node = await bus.introspect(NAME, PATH)
            if node.interfaces and any(i.name == "org.mpris.MediaPlayer2.Player" for i in node.interfaces):
                break
        except Exception:
            pass
        await asyncio.sleep(0.1)
    proxy = bus.get_proxy_object(NAME, PATH, node)
    root = proxy.get_interface("org.mpris.MediaPlayer2")
    player = proxy.get_interface("org.mpris.MediaPlayer2.Player")
    if action == "PlayPause":
        await player.call_play_pause()
    elif action == "Play":
        await player.call_play()
    elif action == "Raise":
        print(await root.get_can_raise(), await root.get_can_quit())
        await root.call_raise()
    else:
        await root.call_quit()
    bus.disconnect()

asyncio.run(main(sys.argv[1]))
"""


@pytest.fixture(scope="module")
def qapp():
    yield QApplication.instance() or QApplication([])


@pytest.fixture
def bus(monkeypatch):
    daemon = shutil.which("dbus-daemon")
    if daemon is None:
        pytest.skip("нет dbus-daemon")
    process = subprocess.Popen(
        [daemon, "--session", "--nofork", "--print-address"], stdout=subprocess.PIPE, text=True
    )
    assert process.stdout is not None
    address = process.stdout.readline().strip()
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", address)
    yield address
    process.terminate()
    process.wait(5)
    process.stdout.close()


def _client(action: str) -> str:
    """Выполнить команду из другого процесса, не останавливая цикл Qt."""
    process = subprocess.Popen(
        [sys.executable, "-c", CLIENT, action], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
    )
    deadline = time.monotonic() + 20
    while process.poll() is None and time.monotonic() < deadline:
        QTest.qWait(20)
    if process.poll() is None:
        process.kill()
    out, err = process.communicate()
    assert process.returncode == 0, err
    return out.strip()


def _wait(condition, seconds: float = 3.0) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return True
        QTest.qWait(20)
    return bool(condition())


@pytest.fixture
def env(qapp, bus, tmp_path, monkeypatch):
    from neurowave.ui.app import _build_window
    from neurowave.ui.mpris_window import attach_mpris

    monkeypatch.setenv("NEUROWAVE_HOME", str(tmp_path))
    backend = NullBackend()
    backend.is_running = True
    player = PlayerService(adapter=FakeAdapter(), backend=backend, settings=Settings(), prefetch=False)
    model = PlayerViewModel(player, dispatcher=CommandDispatcher())
    window = _build_window(model, tray_factory=lambda: None)
    window.show()
    stop = attach_mpris(player, window)
    yield window, player
    stop()
    window.close()
    model.close()


def test_play_pause_from_external_client_changes_window(env) -> None:
    window, player = env
    player.play_tracks([make_track(1)])
    window._refresh()
    button = window._player_bar.play_button
    playing = button.accessibleName()
    _client("PlayPause")
    assert player.state.status is PlayerStatus.PAUSED
    window._refresh()
    assert button.accessibleName() != playing
    _client("PlayPause")
    assert player.state.status is PlayerStatus.PLAYING


def test_command_without_effect_prints_nothing(env, capfd, caplog) -> None:
    """Медиа-клавиша при пустой очереди: ни ошибки клиенту, ни трассировки в терминале."""
    _client("Play")
    assert "Traceback" not in capfd.readouterr().err
    assert not [record for record in caplog.records if record.levelname == "ERROR"]


def test_raise_and_quit_run_in_gui_thread(env) -> None:
    window, _player = env
    calls: list[tuple[str, str]] = []
    window._restore_main = lambda: calls.append(("raise", threading.current_thread().name))
    window._request_quit = lambda: calls.append(("quit", threading.current_thread().name))
    assert _client("Raise") == "True True"
    _client("Quit")
    assert _wait(lambda: len(calls) == 2)
    assert calls == [("raise", "MainThread"), ("quit", "MainThread")]


def test_raise_shows_hidden_window_and_quit_closes_it(env) -> None:
    window, _player = env
    window.hide()
    _client("Raise")
    assert _wait(window.isVisible)
    _client("Quit")
    assert _wait(lambda: not window.isVisible())


def test_second_instance_does_not_fail(env, caplog) -> None:
    first = MprisService(MprisController(object()))  # type: ignore[arg-type]
    assert _wait(lambda: _owns_name())
    started = time.monotonic()
    assert first.start() is False
    assert time.monotonic() - started < 3
    assert "занято" in (first.error or "")
    first.stop()


def _owns_name() -> bool:
    out = subprocess.run(
        ["dbus-send", "--session", "--print-reply", "--dest=org.freedesktop.DBus", "/org/freedesktop/DBus",
         "org.freedesktop.DBus.NameHasOwner", f"string:{BUS_NAME}"],
        capture_output=True, text=True, timeout=5,
    )
    return "boolean true" in out.stdout


# dbus-next не закрывает сокет, если шины нет уже в конструкторе MessageBus.
@pytest.mark.filterwarnings("ignore::ResourceWarning", "ignore::pytest.PytestUnraisableExceptionWarning")
def test_without_bus_start_is_quiet(monkeypatch, caplog) -> None:
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/nonexistent/neurowave-bus")
    service = MprisService(MprisController(object()), failure_level=20)  # type: ignore[arg-type]
    with caplog.at_level("INFO", logger="neurowave"):
        service.start_background()
        assert _wait(lambda: service.error is not None)
    service.stop()
    gc.collect()  # предупреждение о сокете остаётся в этом тесте
    assert not [record for record in caplog.records if record.levelname in ("WARNING", "ERROR")]


def test_silent_bus_does_not_delay_start_or_stop(monkeypatch, tmp_path) -> None:
    """Шина принимает соединение и молчит: ни старт, ни остановка не ждут её."""
    path = str(tmp_path / "bus")
    server = socket.socket(socket.AF_UNIX)
    server.bind(path)
    server.listen(1)
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", f"unix:path={path}")
    service = MprisService(MprisController(object()))  # type: ignore[arg-type]
    try:
        started = time.monotonic()
        service.start_background()
        assert time.monotonic() - started < 0.2
        time.sleep(0.3)
        thread = service._thread
        started = time.monotonic()
        service.stop()
        assert time.monotonic() - started < 1.0
        assert thread is not None and not thread.is_alive()
    finally:
        server.close()


@pytest.mark.parametrize(("extra", "published"), [((), True), (("--no-mpris",), False)])
def test_app_command_publishes_mpris_by_default(bus, tmp_path, extra, published) -> None:
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"), NEUROWAVE_KEYRING="off", HOME=str(tmp_path))
    process = subprocess.Popen(
        [sys.executable, "-m", "neurowave", "--home", str(tmp_path), "--backend", "null",
         "--provider", "local", "app", *extra],
        env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    try:
        if published:
            subprocess.run([sys.executable, "-c", CLIENT, "Quit"], check=True, timeout=30)
        else:
            time.sleep(3)
            assert process.poll() is None and not _owns_name()
            process.terminate()
        _out, err = process.communicate(timeout=15)
    finally:
        if process.poll() is None:
            process.kill()
    assert process.returncode == 0, err
    assert "MPRIS" not in err and "Traceback" not in err, err


def test_missing_bus_does_not_leak_the_socket(monkeypatch, tmp_path):
    """dbus-next открывает сокет в конструкторе и теряет его, если шины нет."""
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", f"unix:path={tmp_path}/absent")
    opened = []
    original = socket.socket.__init__

    def remember(self, *args, **kwargs):
        original(self, *args, **kwargs)
        if threading.current_thread().name == "neurowave-mpris" and self.family == socket.AF_UNIX:
            opened.append(self)

    monkeypatch.setattr(socket.socket, "__init__", remember)
    controller = MprisController(PlayerService(adapter=FakeAdapter(), backend=NullBackend(), prefetch=False))
    service = MprisService(controller)
    assert not service.start(timeout=3)
    service.stop()
    # Пара сокетов цикла asyncio закрывается сама, важен сокет шины.
    assert opened and all(item.fileno() == -1 for item in opened)
