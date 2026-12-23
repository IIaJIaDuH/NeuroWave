"""Неделя 2 аудита: mpv-сирота, тихие ошибки запуска, лимитер при усилении.

* Аварийно завершённый NeuroWave оставлял mpv играть без окна: сокет мёртвого
  pid просто удалялся, и остановить музыку было уже нельзя.
* Запуск из ярлыка не имеет терминала: необработанная ошибка уходила
  traceback'ом в невидимый stderr — ни журнала с понятной записью для
  пользователя, ни окна с сообщением.
* Свой DSP-профиль с усилением и выключенным лимитером обходил защиту
  от клиппинга.
"""

from __future__ import annotations

import json
import os
import socket
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from neurowave import cli
from neurowave.audio.dsp_graph import build_filter_graph, filter_chain, summarize
from neurowave.audio.dsp_profiles import AudioProfile, DspMode, EqBand, Limiter
from neurowave.audio.mpv import MpvBackend, cleanup_stale_sockets
from neurowave.errors import NeuroWaveError

DEAD_PID = 999999


def _dead_pid() -> int:
    try:
        os.kill(DEAD_PID, 0)
    except ProcessLookupError:
        return DEAD_PID
    except PermissionError:  # pragma: no cover - pid занят чужим процессом
        pytest.skip("pid 999999 неожиданно жив")
    pytest.skip("pid 999999 неожиданно жив")  # pragma: no cover


class _OrphanServer:
    """Слушатель на месте mpv-сироты: записывает команды, отвечает как mpv."""

    def __init__(self, path: Path, *, answer_as_mpv: bool = True):
        self.path = path
        self.answer_as_mpv = answer_as_mpv
        self.commands: list[list] = []
        self._stop = threading.Event()
        self._listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._listener.bind(str(path))
        self._listener.listen(1)
        self._listener.settimeout(0.1)
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self) -> None:
        conn = None
        while not self._stop.is_set():
            try:
                conn, _ = self._listener.accept()
                break
            except (TimeoutError, socket.timeout):
                continue
            except OSError:
                return
        if conn is None:
            return
        with conn:
            conn.settimeout(2.0)
            buffer = b""
            try:
                while not self._stop.is_set():
                    chunk = conn.recv(65536)
                    if not chunk:
                        break
                    buffer += chunk
                    while b"\n" in buffer:
                        line, buffer = buffer.split(b"\n", 1)
                        if not line.strip():
                            continue
                        message = json.loads(line.decode("utf-8"))
                        command = message.get("command") or []
                        self.commands.append(command)
                        if command[:1] == ["get_property"]:
                            if self.answer_as_mpv:
                                reply = {
                                    "request_id": message.get("request_id"),
                                    "error": "success",
                                    "data": "mpv 0.38.0",
                                }
                            else:
                                reply = {
                                    "request_id": message.get("request_id"),
                                    "error": "property not found",
                                }
                            conn.sendall((json.dumps(reply) + "\n").encode())
                        elif command[:1] == ["quit"]:
                            return  # mpv завершается и закрывает IPC
            except OSError:
                pass

    def close(self) -> None:
        self._stop.set()
        self._thread.join(timeout=2.0)
        self._listener.close()


# --- 3. Брошенный mpv ----------------------------------------------------


def test_orphan_mpv_gets_quit_before_socket_removal(tmp_path) -> None:
    """Сокет мёртвого NeuroWave, а mpv жив и играет: сначала quit, потом уборка."""
    path = tmp_path / f"neurowave-mpv-{_dead_pid()}.sock"
    orphan = _OrphanServer(path)
    try:
        removed = cleanup_stale_sockets(tmp_path)
    finally:
        orphan.close()
    assert removed == 1
    assert not path.exists()
    assert ["quit"] in orphan.commands, "осиротевший mpv не получил команду выхода"


def test_live_process_socket_is_never_quit(tmp_path) -> None:
    """Чужой живой NeuroWave (или переиспользованный pid) не трогаем вообще."""
    path = tmp_path / f"neurowave-mpv-{os.getppid()}.sock"
    other = _OrphanServer(path)
    try:
        removed = cleanup_stale_sockets(tmp_path)
        assert removed == 0
        assert path.exists()
        assert other.commands == [], "живому процессу отправили команды в его mpv"
    finally:
        other.close()


def test_non_mpv_listener_is_not_quit(tmp_path) -> None:
    """Слушатель, который не отвечает как mpv, quit не получает."""
    path = tmp_path / f"neurowave-mpv-{_dead_pid()}.sock"
    stranger = _OrphanServer(path, answer_as_mpv=False)
    try:
        cleanup_stale_sockets(tmp_path)
    finally:
        stranger.close()
    assert ["quit"] not in stranger.commands


def test_backend_start_quits_orphan_on_own_socket_path(fake_mpv, tmp_path) -> None:
    """Pid переиспользован нами же: свой сокет нельзя просто unlink'нуть.

    Иначе mpv прошлого запуска останется играть, а сокет, через который его
    можно остановить, исчезнет.
    """
    socket_path = tmp_path / "neurowave-mpv-own.sock"
    orphan = _OrphanServer(socket_path)
    backend = MpvBackend(binary=str(fake_mpv), socket_path=socket_path)
    try:
        backend.start()
        assert backend.is_running
        assert ["quit"] in orphan.commands
    finally:
        backend.shutdown()
        orphan.close()


# --- 6. Ошибки запуска из ярлыка ------------------------------------------


@pytest.fixture
def dialogs(monkeypatch) -> list[str]:
    from neurowave.cli_commands import lifecycle

    shown: list[str] = []
    monkeypatch.setattr(lifecycle, "show_fatal_dialog", shown.append, raising=False)
    return shown


def _log_text(tmp_path: Path) -> str:
    return (tmp_path / "state" / "neurowave.log").read_text(encoding="utf-8")


def test_unhandled_app_error_is_logged_shown_and_returns_1(
    tmp_path, monkeypatch, capsys, dialogs
) -> None:
    def boom(args, parser):
        raise RuntimeError("окно не собралось")

    monkeypatch.setattr(cli, "_dispatch", boom)
    code = cli.main(["--home", str(tmp_path), "app"])

    assert code == 1
    err = capsys.readouterr().err
    assert "окно не собралось" in err
    assert "neurowave.log" in err  # пользователю сказано, где подробности
    assert "RuntimeError" in _log_text(tmp_path)
    assert "окно не собралось" in _log_text(tmp_path)
    assert len(dialogs) == 1 and "neurowave.log" in dialogs[0]


def test_unhandled_terminal_error_has_no_dialog(tmp_path, monkeypatch, capsys, dialogs) -> None:
    def boom(args, parser):
        raise RuntimeError("статус не собрался")

    monkeypatch.setattr(cli, "_dispatch", boom)
    code = cli.main(["--home", str(tmp_path), "status"])

    assert code == 1
    assert "статус не собрался" in capsys.readouterr().err
    assert "RuntimeError" in _log_text(tmp_path)
    assert dialogs == []  # в терминале достаточно stderr, окно не всплывает


def test_excepthooks_log_unhandled_errors_during_app(tmp_path, monkeypatch, dialogs) -> None:
    """Ошибка слота Qt и потока: в журнал, а не только в невидимый stderr."""
    before_sys, before_thread = sys.excepthook, threading.excepthook

    def dispatch(args, parser):
        assert sys.excepthook is not before_sys
        assert threading.excepthook is not before_thread
        sys.excepthook(RuntimeError, RuntimeError("слот упал"), None)
        threading.excepthook(
            SimpleNamespace(
                exc_type=ValueError,
                exc_value=ValueError("поток упал"),
                exc_traceback=None,
                thread=threading.current_thread(),
            )
        )
        return 0

    monkeypatch.setattr(cli, "_dispatch", dispatch)
    assert cli.main(["--home", str(tmp_path), "app"]) == 0

    text = _log_text(tmp_path)
    assert "слот упал" in text and "поток упал" in text
    assert len(dialogs) == 1  # окно — только для главного потока
    # Хуки не остаются висеть после команды (тесты, встраивание).
    assert sys.excepthook is before_sys
    assert threading.excepthook is before_thread


def test_gui_error_exit_is_not_silent(tmp_path, monkeypatch, dialogs) -> None:
    """app вернул ошибку (окно недоступно): из ярлыка это была тишина."""
    monkeypatch.setattr(cli, "_dispatch", lambda args, parser: 1)
    assert cli.main(["--home", str(tmp_path), "app"]) == 1
    assert len(dialogs) == 1 and "neurowave.log" in dialogs[0]


def test_gui_known_error_is_shown_and_keeps_code_2(tmp_path, monkeypatch, dialogs) -> None:
    def boom(args, parser):
        raise NeuroWaveError("mpv не найден")

    monkeypatch.setattr(cli, "_dispatch", boom)
    assert cli.main(["--home", str(tmp_path), "app"]) == 2
    assert len(dialogs) == 1 and "mpv не найден" in dialogs[0]


def test_failure_before_logging_is_still_reported(tmp_path, monkeypatch, capsys, dialogs) -> None:
    """Журнал не поднялся: ошибка всё равно видна, а не traceback в никуда."""

    def broken_logging(*args, **kwargs):
        raise RuntimeError("журнал недоступен")

    monkeypatch.setattr(cli, "configure_logging", broken_logging)
    monkeypatch.setattr(cli, "_dispatch", lambda args, parser: 0)
    code = cli.main(["--home", str(tmp_path), "app"])

    assert code == 1
    assert "журнал недоступен" in capsys.readouterr().err
    assert len(dialogs) == 1


# --- 7b. Лимитер при любом усилении ---------------------------------------


def _profile(**overrides) -> AudioProfile:
    base = {"id": "mine", "name": "Мой", "limiter": Limiter(enabled=False)}
    base.update(overrides)
    return AudioProfile(**base)


@pytest.mark.parametrize(
    "overrides",
    [
        {"preamp_db": 12.0},
        {"preamp_db": 0.5},
        {"preamp_db": -6.0, "bands": (EqBand("peaking", 1000.0, 24.0, 1.0),)},
        {"bands": (EqBand("lowshelf", 100.0, 0.5, 0.707),)},
    ],
)
def test_any_gain_forces_limiter_on(overrides) -> None:
    profile = _profile(**overrides)
    assert profile.limiter.enabled is True
    graph = build_filter_graph(profile)
    assert graph is not None and "alimiter=" in graph
    assert filter_chain(profile)[-1].startswith("alimiter=")  # лимитер последним
    assert profile.to_dict()["limiter"]["enabled"] is True
    assert summarize(profile)["limiter"] is True
    # Старый сохранённый профиль с усилением и выключенным лимитером
    # при чтении тоже становится защищённым.
    restored = AudioProfile.from_dict({**profile.to_dict(), "limiter": {"enabled": False}})
    assert restored.limiter.enabled is True


def test_no_gain_keeps_limiter_choice() -> None:
    profile = _profile(
        preamp_db=-6.0,
        bands=(EqBand("peaking", 1000.0, -3.0, 1.0), EqBand("highshelf", 8000.0, 0.0, 0.707)),
    )
    assert profile.limiter.enabled is False
    graph = build_filter_graph(profile)
    assert graph is not None and "alimiter" not in graph


def test_pure_mode_applies_no_gain_and_no_limiter() -> None:
    profile = _profile(mode=DspMode.PURE, preamp_db=12.0)
    assert build_filter_graph(profile) is None
    assert profile.limiter.enabled is False
    # Включение обработки позже — усиление снова под защитой.
    assert profile.with_changes(mode=DspMode.ENHANCED).limiter.enabled is True


def test_include_limiter_false_cannot_bypass_gain_protection() -> None:
    boosted = _profile(preamp_db=6.0)
    graph = build_filter_graph(boosted, include_limiter=False)
    assert graph is not None and "alimiter=" in graph
    # Без усиления эксперимент без лимитера по-прежнему возможен.
    calm = _profile(preamp_db=-2.0, limiter=Limiter(enabled=True))
    graph = build_filter_graph(calm, include_limiter=False)
    assert graph is not None and "alimiter" not in graph
