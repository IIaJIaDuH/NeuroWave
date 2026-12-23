"""Неделя 2 аудита: падение и зависание mpv, кеш без звукового сервера.

Падение mpv — не отказ трека: тот же трек возвращается с той же позиции один
раз, профиль звука применяется заново в новом процессе, а статус DSP не врёт
«применён», пока фильтров в mpv нет. Зависший mpv по таймауту завершается, а
плеер не застревает в ``buffering``. Исправный файл кеша не удаляется, пока
нет доказательств, что виноват именно файл.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest

from neurowave.audio import NullBackend
from neurowave.audio.dsp_controller import DspController
from neurowave.audio.dsp_profiles import AudioProfile, EqBand
from neurowave.audio.mpv import MpvBackend
from neurowave.config import Settings
from neurowave.errors import PlayerError
from neurowave.player import PlayerService
from neurowave.state import PlayerStatus
from neurowave.storage.cache import MediaCache
from tests.conftest import FakeAdapter, make_track


def _player(adapter=None, backend=None, settings=None, cache=None):
    backend = backend or NullBackend()
    player = PlayerService(
        adapter=adapter or FakeAdapter(),
        backend=backend,
        settings=settings or Settings(volume=55),
        cache=cache,
        prefetch=False,
    )
    return player, backend


def _wait(predicate, timeout: float = 3.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return predicate()


# --- 1. Падение mpv: тот же трек, та же позиция, профиль заново -----------
def test_crash_retries_same_track_at_same_position_with_night_profile():
    adapter = FakeAdapter()
    player, backend = _player(adapter, settings=Settings(volume=55, dsp_profile="night"))
    events: list[tuple[str, dict]] = []
    player.add_listener(lambda name, payload: events.append((name, payload)))
    try:
        player.start_wave()
        assert player.dsp.status.confirmed is True
        assert "volume=volume=-6dB" in (backend.audio_filter_value or "")
        player.seek(42_000)

        # mpv умер: фильтров в новом процессе нет, позиция из IPC недоступна.
        backend.audio_filter_value = None
        player._handle_end("crash")

        assert player.state.status is PlayerStatus.PLAYING
        assert player.current_track is not None and player.current_track.id == "1"
        assert backend.loaded_url == "https://audio.test/1.mp3"
        assert backend.position_ms() == 42_000
        # Профиль «ночь» и его −6 дБ применены заново, а не потеряны молча.
        assert "volume=volume=-6dB" in (backend.audio_filter_value or "")
        assert player.dsp.status.confirmed is True
        assert player.dsp.status.profile is not None
        assert player.dsp.status.profile.id == "night"
        # Трек не пропущен: волне не уходит skip, ошибка видна пользователю.
        assert ("skip", "1") not in adapter.feedback
        assert any("mpv" in payload.get("error", "") for name, payload in events if name == "error")
    finally:
        player.close()


def test_crash_retry_happens_only_once():
    player, backend = _player()
    try:
        player.play_tracks([make_track(1), make_track(2), make_track(3)])
        player._handle_end("crash")  # один повтор того же трека
        assert player.state.status is PlayerStatus.PLAYING
        assert player.current_track is not None and player.current_track.id == "1"

        player._handle_end("crash")  # второй раз подряд — уже отказ, не цикл
        assert player.state.status is PlayerStatus.STOPPED
        loads = [url for name, url in backend.calls if name == "load"]
        assert loads == ["https://audio.test/1.mp3", "https://audio.test/1.mp3"]
    finally:
        player.close()


def test_crash_while_paused_resumes_paused_at_same_position():
    player, backend = _player()
    try:
        player.play_tracks([make_track(1), make_track(2)])
        player.seek(15_000)
        player.toggle_pause()
        assert player.state.status is PlayerStatus.PAUSED

        player._handle_end("crash")

        assert player.state.status is PlayerStatus.PAUSED
        assert player.current_track is not None and player.current_track.id == "1"
        assert backend.position_ms() == 15_000
        assert backend.is_playing() is False
    finally:
        player.close()


def test_dsp_invalidate_is_honest_and_sync_reapplies_night():
    backend = NullBackend()
    controller = DspController(backend, settings=Settings(dsp_profile="night"))
    controller.apply("night")
    assert controller.status.confirmed is True

    backend.audio_filter_value = None  # новый mpv: фильтров нет
    controller.invalidate()

    # Не «применён», но и выбор не потерян.
    assert controller.status.confirmed is False
    assert controller.status.graph is None
    assert controller.status.profile is not None
    assert controller.status.profile.id == "night"
    assert controller.verified is False

    status = controller.sync()
    assert status.confirmed is True
    assert "volume=volume=-6dB" in (backend.audio_filter_value or "")


def test_dsp_invalidate_reapplies_preview_draft():
    """Черновик предпросмотра не в настройках, но после падения не теряется."""
    backend = NullBackend()
    controller = DspController(backend, settings=Settings(dsp_profile="flat"))
    draft = AudioProfile(
        id="draft-x",
        name="Черновик",
        bands=(EqBand(kind="peaking", frequency_hz=1000.0, gain_db=3.0, q=1.0),),
    )
    controller.apply(draft, persist=False)
    backend.audio_filter_value = None
    controller.invalidate()
    status = controller.sync()
    assert status.confirmed is True
    assert status.profile == draft
    assert "g=3" in (backend.audio_filter_value or "")


def test_crash_with_fake_mpv_restarts_track_profile_and_position(fake_mpv, tmp_path):
    """Сквозной сценарий на двойнике mpv: процесс убит, плеер восстанавливается."""
    backend = MpvBackend(
        binary=str(fake_mpv),
        socket_path=tmp_path / "mpv-crash.sock",
        extra_args=["--fake-plan=idle"],
    )
    player = PlayerService(
        adapter=FakeAdapter(),
        backend=backend,
        settings=Settings(volume=55, dsp_profile="night"),
        prefetch=False,
    )
    try:
        player.play_tracks([make_track(1), make_track(2)])
        player.seek(5_000)
        assert _wait(lambda: backend.position_ms() == 5_000)
        assert "volume=volume=-6dB" in (backend.audio_filter() or "")

        assert backend._process is not None
        backend._process.kill()  # падение mpv

        assert _wait(
            lambda: backend.is_running
            and player.state.status is PlayerStatus.PLAYING
            and "volume=volume=-6dB" in (backend.audio_filter() or "")
            and backend.position_ms() == 5_000
        ), "трек, позиция или профиль «ночь» не восстановились после падения mpv"
        assert player.current_track is not None and player.current_track.id == "1"
        assert player.dsp.status.confirmed is True
    finally:
        player.close()


def test_mpv_backend_remembers_last_position_after_crash(fake_mpv, tmp_path):
    received: list[str] = []
    crashed = threading.Event()

    def on_end(reason: str) -> None:
        received.append(reason)
        crashed.set()

    backend = MpvBackend(
        binary=str(fake_mpv),
        socket_path=tmp_path / "mpv-pos.sock",
        extra_args=["--fake-plan=idle"],
        on_end=on_end,
    )
    try:
        backend.load("fake://track")
        backend.seek(7_000)
        assert _wait(lambda: backend.position_ms() == 7_000)
        assert backend._process is not None
        backend._process.kill()
        assert crashed.wait(2.0)
        assert received == ["crash"]
        assert backend.position_ms() == 0  # живого mpv нет
        assert backend.last_position_ms == 7_000  # но позиция не потеряна
    finally:
        backend.shutdown()


def test_position_ms_after_crash_before_process_reaped(fake_mpv, tmp_path):
    """Сокет уже закрыт читателем, а процесс ещё не reap-нут poll().

    Опрос позиции в это окно не должен бросать PlayerError: окно и MPRIS
    опрашивают позицию постоянно, в том числе сразу после падения mpv.
    """
    import subprocess
    import sys

    crashed = threading.Event()
    backend = MpvBackend(
        binary=str(fake_mpv),
        socket_path=tmp_path / "mpv-reap.sock",
        extra_args=["--fake-plan=idle"],
        on_end=lambda reason: crashed.set(),
    )
    sleeper = None
    try:
        backend.load("fake://track")
        backend.seek(7_000)
        assert _wait(lambda: backend.position_ms() == 7_000)
        assert backend._process is not None
        dead = backend._process
        dead.kill()
        assert crashed.wait(2.0)
        dead.wait()
        # Имитируем окно гонки: соединение потеряно (_socket уже None),
        # но poll() ещё видит живой процесс.
        sleeper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(5)"])
        backend._process = sleeper
        assert backend.position_ms() == 0
        assert backend.last_position_ms == 7_000
        assert backend.is_playing() is False
    finally:
        if sleeper is not None:
            sleeper.kill()
            sleeper.wait()
        backend._process = None
        backend.shutdown()


def test_load_token_differs_across_mpv_restarts(fake_mpv, tmp_path):
    """playlist_entry_id в новом mpv снова 1: запоздалое событие старого
    процесса не должно совпасть с токеном новой загрузки."""
    crashed = threading.Event()
    backend = MpvBackend(
        binary=str(fake_mpv),
        socket_path=tmp_path / "mpv-token.sock",
        extra_args=["--fake-plan=idle"],
        on_end=lambda reason: crashed.set(),
    )
    try:
        first = backend.load("fake://track")
        assert backend._process is not None
        backend._process.kill()
        assert crashed.wait(2.0)
        second = backend.load("fake://track")
        assert first is not None and second is not None
        assert first != second
    finally:
        backend.shutdown()


# --- 2. Зависший mpv -------------------------------------------------------
_HANGING_MPV = '''#!/usr/bin/env python3
"""Двойник зависшего mpv: loadfile отвечает, дальше молчит (или молчит сразу)."""
import json, os, socket, sys

server = next(a.split("=", 1)[1] for a in sys.argv[1:] if a.startswith("--input-ipc-server="))
hang_on_load = any(a == "--hang-on-load" for a in sys.argv[1:])
try:
    os.unlink(server)
except OSError:
    pass
listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
listener.bind(server)
listener.listen(1)
conn, _ = listener.accept()
buffer = b""
entry = 0
while True:
    try:
        chunk = conn.recv(65536)
    except OSError:
        break
    if not chunk:
        break
    buffer += chunk
    while b"\\n" in buffer:
        line, buffer = buffer.split(b"\\n", 1)
        if not line.strip():
            continue
        message = json.loads(line)
        command = message.get("command") or []
        if command and command[0] == "loadfile" and not hang_on_load:
            entry += 1
            reply = {"request_id": message.get("request_id"), "error": "success",
                     "data": {"playlist_entry_id": entry}}
            conn.sendall((json.dumps(reply) + "\\n").encode())
            conn.sendall((json.dumps({"event": "start-file", "playlist_entry_id": entry}) + "\\n").encode())
            conn.sendall((json.dumps({"event": "file-loaded"}) + "\\n").encode())
        elif command and command[0] == "quit":
            raise SystemExit(0)
        # всё остальное: зависание, ответа нет
'''


def _hanging_backend(tmp_path: Path, monkeypatch, *, hang_on_load: bool = False, on_end=None):
    from neurowave.audio import mpv as mpv_module

    binary = tmp_path / "mpv-hang"
    binary.write_text(_HANGING_MPV, encoding="utf-8")
    binary.chmod(0o755)
    monkeypatch.setattr(mpv_module, "COMMAND_TIMEOUT", 0.3)
    extra = ["--hang-on-load"] if hang_on_load else []
    return MpvBackend(
        binary=str(binary),
        socket_path=tmp_path / "mpv-hang.sock",
        extra_args=extra,
        on_end=on_end,
    )


def test_hung_mpv_is_killed_on_timeout_and_crash_reported(tmp_path, monkeypatch):
    received: list[str] = []
    crashed = threading.Event()

    def on_end(reason: str) -> None:
        received.append(reason)
        crashed.set()

    backend = _hanging_backend(tmp_path, monkeypatch, on_end=on_end)
    try:
        backend.load("fake://track")
        process = backend._process
        assert process is not None

        with pytest.raises(PlayerError):
            backend.position_ms()  # mpv завис и не отвечает

        assert process.poll() is not None, "зависший mpv не завершён по таймауту"
        assert backend.is_running is False
        # Владелец узнаёт о падении сразу, а не остаётся в playing навсегда.
        assert crashed.wait(2.0)
        assert received == ["crash"]

        backend.load("fake://track")  # новый процесс поднимается
        assert backend.is_running is True
    finally:
        backend.shutdown()


def test_hung_loadfile_kills_mpv_without_fake_crash(tmp_path, monkeypatch):
    received: list[str] = []
    backend = _hanging_backend(tmp_path, monkeypatch, hang_on_load=True, on_end=received.append)
    try:
        with pytest.raises(PlayerError):
            backend.load("fake://track")
        assert backend.is_running is False
        time.sleep(0.2)
        # Ошибку уже получил вызывающий load: дублировать её событием нельзя.
        assert received == []
    finally:
        backend.shutdown()


class StopRefusingBackend(NullBackend):
    """mpv завис даже на stop: команда завершается таймаутом."""

    is_running = False

    def stop(self) -> None:
        raise PlayerError("mpv не ответил на команду stop")


def test_player_stop_always_lands_in_stopped():
    player, _ = _player(backend=StopRefusingBackend())
    try:
        player.play_tracks([make_track(1)])
        with pytest.raises(PlayerError):
            player.stop()
        assert player.state.status is PlayerStatus.STOPPED
    finally:
        player.close()


def test_finish_always_lands_in_stopped_even_if_stop_times_out():
    player, _ = _player(backend=StopRefusingBackend())
    try:
        player.play_tracks([make_track(1)])
        player._finish()  # не должен вылетать и оставлять buffering/playing
        assert player.state.status is PlayerStatus.STOPPED
    finally:
        player.close()


class LoadHangingBackend(NullBackend):
    """loadfile зависает, mpv убит по таймауту, stop тоже не отвечает."""

    is_running = False

    def load(self, url: str, start_ms: int = 0) -> None:
        raise PlayerError("mpv не ответил на команду loadfile")

    def stop(self) -> None:
        raise PlayerError("mpv не ответил на команду stop")


def test_hung_load_session_ends_stopped_not_buffering():
    player, _ = _player(backend=LoadHangingBackend())
    try:
        with pytest.raises(PlayerError):
            player.play_tracks([make_track(1), make_track(2), make_track(3)])
        assert player.state.status is PlayerStatus.STOPPED
    finally:
        player.close()


# --- 7a. Кеш без звукового сервера ------------------------------------------
def _cached_player(tmp_path: Path):
    cache = MediaCache(tmp_path / "cache", quota_bytes=10**6)
    first = make_track(1)
    cache.put_bytes(first.key, b"healthy-audio")
    player, backend = _player(cache=cache)
    return player, backend, cache, first


def test_crash_does_not_delete_healthy_cached_file(tmp_path):
    player, backend, cache, first = _cached_player(tmp_path)
    try:
        player.play_tracks([first, make_track(2)])
        assert backend.loaded_url.endswith(".cache")
        player._handle_end("crash")
        assert cache.get(first.key) is not None
        # Повтор того же трека идёт из того же файла кеша.
        assert player.current_track is not None and player.current_track.id == "1"
        assert backend.loaded_url.endswith(".cache")
    finally:
        player.close()


def test_output_error_without_proven_output_keeps_cached_file(tmp_path):
    """Нет звукового сервера: первый же трек падает с error — файл не виноват."""
    player, backend, cache, first = _cached_player(tmp_path)
    try:
        player.play_tracks([first, make_track(2)])
        player._handle_end("error")
        assert cache.get(first.key) is not None
    finally:
        player.close()


def test_error_after_playing_keeps_cached_file(tmp_path):
    """Файл играл, потом выход умер: удалять исправный кеш нельзя."""
    player, backend, cache, first = _cached_player(tmp_path)
    try:
        player.play_tracks([first, make_track(2)])
        player.seek(30_000)
        player._handle_end("error")
        assert cache.get(first.key) is not None
    finally:
        player.close()


def test_broken_cached_file_dropped_once_output_is_proven(tmp_path):
    """Выход доказанно работает, а файл не открывается — вот тогда он битый."""
    cache = MediaCache(tmp_path / "cache", quota_bytes=10**6)
    second = make_track(2)
    cache.put_bytes(second.key, b"broken-audio")
    player, backend = _player(cache=cache)
    try:
        player.play_tracks([make_track(1), second])
        backend.finish()  # первый трек доиграл: звуковой выход исправен
        assert player.current_track is not None and player.current_track.id == "2"
        assert backend.loaded_url.endswith(".cache")
        player._handle_end("error")
        assert cache.get(second.key) is None
    finally:
        player.close()
