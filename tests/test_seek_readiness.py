"""Перемотка сразу после смены трека (QA D-01, PR #32).

Настоящий mpv отклоняет ``seek``, пока файл не загружен («error running
command»). Двойник mpv (``tests/fake_mpv.py``) воспроизводит это планом
``slow-load``: до ``file-loaded`` он отвечает на ``seek`` ошибкой. Поэтому
тесты ниже падают на коде, который отправляет перемотку немедленно.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest

from neurowave.audio.mpv import MpvBackend
from neurowave.config import Settings
from neurowave.domain import Quality, StreamInfo
from neurowave.errors import PlayerError
from neurowave.player import PlayerService
from tests.conftest import make_track


def make_backend(fake_mpv: Path, tmp_path: Path, plan: str, log: Path | None = None) -> MpvBackend:
    extra = [f"--fake-plan={plan}"]
    if log is not None:
        extra.append(f"--fake-log={log}")
    # Короткое имя сокета: AF_UNIX ограничен ~108 байтами на весь путь.
    socket_name = f"seek-{time.monotonic_ns() % 1_000_000_000}.sock"
    return MpvBackend(
        binary=str(fake_mpv),
        socket_path=tmp_path / socket_name,
        extra_args=extra,
    )


def wait_until(predicate, timeout: float = 3.0, step: float = 0.01) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(step)
    return False


def read_log(path: Path) -> list[str]:
    if not path.exists():
        return []
    return [line for line in path.read_text(encoding="utf-8").splitlines() if line]


def seeks_in(log: Path) -> list[str]:
    return [line for line in read_log(log) if line.startswith("seek ")]


class _Adapter:
    """Локальные «файлы» без сети: id трека превращается в fake:// URL."""

    def __init__(self, ids: tuple[str, ...] = ("1", "2", "3")):
        self._ids = list(ids)

    def wave_tracks(self):
        return [make_track(int(track_id)) for track_id in self._ids]

    def stream_url(self, track_id: str) -> StreamInfo:
        return StreamInfo(url=f"fake://{track_id}", quality=Quality(codec="wav"))

    def wave_feedback(self, kind, track_id=None, total_played_seconds=None) -> bool:
        return True


def make_player(
    fake_mpv: Path, tmp_path: Path, plan: str, log: Path | None = None
) -> tuple[PlayerService, MpvBackend]:
    backend = make_backend(fake_mpv, tmp_path, plan, log)
    player = PlayerService(
        adapter=_Adapter(),
        backend=backend,
        settings=Settings(volume=20),
        prefetch=False,
    )
    return player, backend


# --- бэкенд ---------------------------------------------------------------


def test_seek_right_after_loadfile_is_deferred_until_file_loaded(fake_mpv, tmp_path) -> None:
    """Раньше здесь был PlayerError: «mpv отклонил seek»."""
    log = tmp_path / "mpv.log"
    backend = make_backend(fake_mpv, tmp_path, "slow-load", log)
    try:
        backend.load("fake://first")

        backend.seek(5000)  # файл ещё грузится, но ошибки быть не должно

        assert wait_until(lambda: backend.position_ms() == 5000), "перемотка не применилась"
        assert seeks_in(log) == ["seek 5.0"], "seek ушёл в mpv до готовности файла"
    finally:
        backend.shutdown()


def test_several_seeks_during_load_apply_only_the_last(fake_mpv, tmp_path) -> None:
    log = tmp_path / "mpv.log"
    backend = make_backend(fake_mpv, tmp_path, "slow-load", log)
    try:
        backend.load("fake://first")
        for position in (1000, 2000, 3000):
            backend.seek(position)

        assert wait_until(lambda: backend.position_ms() == 3000)
        assert seeks_in(log) == ["seek 3.0"], "должен примениться только последний запрос"
    finally:
        backend.shutdown()


def test_seek_on_ready_file_is_sent_immediately(fake_mpv, tmp_path) -> None:
    log = tmp_path / "mpv.log"
    backend = make_backend(fake_mpv, tmp_path, "idle", log)
    try:
        backend.load("fake://first")
        assert wait_until(lambda: not backend._loading)

        backend.seek(4000)

        assert backend.position_ms() == 4000
        assert seeks_in(log) == ["seek 4.0"]
    finally:
        backend.shutdown()


def test_pending_seek_is_not_carried_to_the_next_track(fake_mpv, tmp_path) -> None:
    """Next до готовности прошлого файла: перемотка не должна достаться новому."""
    log = tmp_path / "mpv.log"
    backend = make_backend(fake_mpv, tmp_path, "slow-load", log)
    try:
        backend.load("fake://first")
        backend.seek(6000)

        backend.load("fake://second")
        assert wait_until(lambda: not backend._loading)
        time.sleep(0.3)  # прошлый файл успел бы «догрузиться»

        assert backend.position_ms() == 0
        assert seeks_in(log) == [], "отложенный seek прошлого трека ушёл в новый"
    finally:
        backend.shutdown()


def test_stop_cancels_pending_seek(fake_mpv, tmp_path) -> None:
    log = tmp_path / "mpv.log"
    backend = make_backend(fake_mpv, tmp_path, "slow-load", log)
    try:
        backend.load("fake://first")
        backend.seek(7000)

        backend.stop()
        time.sleep(0.5)

        assert seeks_in(log) == []
        assert backend.position_ms() == 0
    finally:
        backend.shutdown()


def test_failed_load_clears_pending_seek(fake_mpv, tmp_path) -> None:
    """end-file/error до готовности: ожидание завершается, а не висит."""
    log = tmp_path / "mpv.log"
    backend = make_backend(fake_mpv, tmp_path, "load-error", log)
    try:
        backend.load("fake://broken")
        backend.seek(5000)

        assert wait_until(lambda: not backend._loading)
        time.sleep(0.3)
        assert seeks_in(log) == []
        assert backend.position_ms() == 0

        # Файла нет: следующий seek не висит и не поднимает старую ошибку.
        backend.seek(1000)
        assert backend.position_ms() == 0
    finally:
        backend.shutdown()


def test_seek_after_stop_is_ignored(fake_mpv, tmp_path) -> None:
    """После stop перематывать нечего: это no-op, а не ошибка IPC (D-01)."""
    log = tmp_path / "mpv.log"
    backend = make_backend(fake_mpv, tmp_path, "idle", log)
    try:
        backend.load("fake://first")
        assert wait_until(lambda: not backend._loading)

        backend.stop()
        backend.seek(2000)

        assert backend.position_ms() == 0
        assert seeks_in(log) == []
    finally:
        backend.shutdown()


def test_seek_after_pause_and_resume_is_immediate(fake_mpv, tmp_path) -> None:
    log = tmp_path / "mpv.log"
    backend = make_backend(fake_mpv, tmp_path, "idle", log)
    try:
        backend.load("fake://first")
        assert wait_until(lambda: not backend._loading)

        backend.pause()
        backend.seek(7000)
        assert backend.position_ms() == 7000

        backend.play()
        backend.seek(8000)
        assert backend.position_ms() == 8000
    finally:
        backend.shutdown()


def test_pending_seek_does_not_wait_forever_without_file_loaded(
    fake_mpv, tmp_path, monkeypatch
) -> None:
    monkeypatch.setattr("neurowave.audio.mpv.SEEK_READY_TIMEOUT", 0.25)
    log = tmp_path / "mpv.log"
    backend = make_backend(fake_mpv, tmp_path, "no-file-loaded", log)
    try:
        backend.load("fake://stuck")
        backend.seek(9000)

        assert wait_until(lambda: backend._pending_seek is None, timeout=2.0), (
            "ожидание готовности файла не завершилось"
        )
        assert seeks_in(log) == ["seek 9.0"], "попытка должна быть ровно одна"
    finally:
        backend.shutdown()


# --- PlayerService --------------------------------------------------------


def test_stale_timer_callback_cannot_take_new_track_pending_seek(
    fake_mpv, tmp_path, monkeypatch
) -> None:
    """Гонка ревью P1-1: callback старого таймера не должен трогать новый seek."""
    monkeypatch.setattr("neurowave.audio.mpv.SEEK_READY_TIMEOUT", 60.0)
    log = tmp_path / "mpv.log"
    backend = make_backend(fake_mpv, tmp_path, "slow-load", log)
    try:
        backend.load("fake://first")
        first_generation = backend._load_gen
        backend.seek(3000)

        backend.load("fake://second")
        backend.seek(5000)

        # Так сработал бы таймер, созданный на первой загрузке (например,
        # уже стоял в очереди за _state_lock, когда началась вторая).
        backend._expire_pending_seek(first_generation)
        backend._apply_pending_seek(None, first_generation)

        assert seeks_in(log) == [], "старый callback отправил seek нового трека"
        assert backend._pending_seek is not None
        assert backend._pending_seek[1] == 5000.0

        assert wait_until(lambda: backend.position_ms() == 5000)
        assert seeks_in(log) == ["seek 5.0"]
    finally:
        backend.shutdown()


def test_stale_timer_callback_after_stop_sends_nothing(fake_mpv, tmp_path, monkeypatch) -> None:
    monkeypatch.setattr("neurowave.audio.mpv.SEEK_READY_TIMEOUT", 60.0)
    log = tmp_path / "mpv.log"
    backend = make_backend(fake_mpv, tmp_path, "slow-load", log)
    try:
        backend.load("fake://first")
        generation = backend._load_gen
        backend.seek(3000)

        backend.stop()
        backend._expire_pending_seek(generation)

        assert seeks_in(log) == []
        assert backend.position_ms() == 0
    finally:
        backend.shutdown()


class _SeekGate:
    """Придерживает отправку seek, чтобы детерминированно поймать гонку."""

    def __init__(self) -> None:
        self.entered = threading.Event()
        self.release = threading.Event()

    def install(self, backend: MpvBackend, monkeypatch: pytest.MonkeyPatch) -> None:
        original = backend._command

        def command(*args, **kwargs):
            if args and args[0] == "seek" and not self.release.is_set():
                self.entered.set()
                assert self.release.wait(5.0), "тест не отпустил seek"
            return original(*args, **kwargs)

        monkeypatch.setattr(backend, "_command", command)


def _call(function, args, errors: list[BaseException]) -> None:
    try:
        function(*args)
    except BaseException as exc:  # noqa: BLE001 — тест должен увидеть любую ошибку
        errors.append(exc)


@pytest.mark.stress
def test_direct_seek_is_not_sent_after_new_load_starts(fake_mpv, tmp_path, monkeypatch) -> None:
    """Гонка ревью P1-2: проверка файла и отправка seek — одна транзакция."""
    log = tmp_path / "mpv.log"
    backend = make_backend(fake_mpv, tmp_path, "idle", log)
    gate = _SeekGate()
    gate.install(backend, monkeypatch)
    errors: list[BaseException] = []
    try:
        backend.load("fake://first")
        assert wait_until(lambda: not backend._loading)

        seeker = threading.Thread(target=_call, args=(backend.seek, (4000,), errors))
        seeker.start()
        assert gate.entered.wait(5.0)

        load_done = threading.Event()

        def switch_track() -> None:
            try:
                backend.load("fake://second")
            finally:
                load_done.set()

        switcher = threading.Thread(target=switch_track)
        switcher.start()

        assert not load_done.wait(0.5), "loadfile ушёл вперёд незавершённого seek"

        gate.release.set()
        seeker.join(5.0)
        switcher.join(10.0)
        assert not seeker.is_alive() and not switcher.is_alive()
        assert errors == []

        lines = read_log(log)
        assert lines.index("seek 4.0") < lines.index("loadfile fake://second")
    finally:
        gate.release.set()
        backend.shutdown()


@pytest.mark.stress
def test_direct_seek_is_not_sent_after_stop(fake_mpv, tmp_path, monkeypatch) -> None:
    log = tmp_path / "mpv.log"
    backend = make_backend(fake_mpv, tmp_path, "idle", log)
    gate = _SeekGate()
    gate.install(backend, monkeypatch)
    errors: list[BaseException] = []
    try:
        backend.load("fake://first")
        assert wait_until(lambda: not backend._loading)

        seeker = threading.Thread(target=_call, args=(backend.seek, (4000,), errors))
        seeker.start()
        assert gate.entered.wait(5.0)

        stop_done = threading.Event()

        def stop_backend() -> None:
            try:
                backend.stop()
            finally:
                stop_done.set()

        stopper = threading.Thread(target=stop_backend)
        stopper.start()

        assert not stop_done.wait(0.5), "stop прошёл вперёд незавершённого seek"

        gate.release.set()
        seeker.join(5.0)
        stopper.join(10.0)
        assert not seeker.is_alive() and not stopper.is_alive()
        assert errors == []

        lines = read_log(log)
        assert lines.index("seek 4.0") < lines.index("stop")
    finally:
        gate.release.set()
        backend.shutdown()


def test_player_seek_right_after_play_is_applied(fake_mpv, tmp_path) -> None:
    player, backend = make_player(fake_mpv, tmp_path, "slow-load")
    try:
        player.play_tracks(_Adapter().wave_tracks())

        player.seek(3000)

        assert wait_until(lambda: backend.position_ms() == 3000)
        assert player.current_track is not None and player.current_track.id == "1"
    finally:
        player.close()


def test_player_seek_right_after_next_applies_to_new_track(fake_mpv, tmp_path) -> None:
    log = tmp_path / "mpv.log"
    player, backend = make_player(fake_mpv, tmp_path, "slow-load", log)
    try:
        player.play_tracks(_Adapter().wave_tracks())

        player.next_track()
        player.seek(4000)

        assert wait_until(lambda: backend.position_ms() == 4000)
        assert player.current_track is not None and player.current_track.id == "2"
        assert [line for line in read_log(log) if line.startswith("loadfile")][-1] == (
            "loadfile fake://2"
        )
        assert seeks_in(log) == ["seek 4.0"]
    finally:
        player.close()


def test_player_seek_right_after_previous_applies_to_previous_track(fake_mpv, tmp_path) -> None:
    log = tmp_path / "mpv.log"
    player, backend = make_player(fake_mpv, tmp_path, "slow-load", log)
    try:
        player.play_tracks(_Adapter().wave_tracks())
        player.next_track()
        assert wait_until(lambda: not backend._loading)

        player.previous_track()
        player.seek(6000)

        assert wait_until(lambda: backend.position_ms() == 6000)
        assert player.current_track is not None and player.current_track.id == "1"
    finally:
        player.close()


def test_player_rapid_next_twice_then_seek_lands_on_latest_track(fake_mpv, tmp_path) -> None:
    log = tmp_path / "mpv.log"
    player, backend = make_player(fake_mpv, tmp_path, "slow-load", log)
    try:
        player.play_tracks(_Adapter().wave_tracks())

        player.next_track()
        player.next_track()
        player.seek(5000)

        assert wait_until(lambda: backend.position_ms() == 5000)
        assert player.current_track is not None and player.current_track.id == "3"
        assert seeks_in(log) == ["seek 5.0"]
    finally:
        player.close()


def test_player_seek_does_not_block_while_file_loads(fake_mpv, tmp_path) -> None:
    player, _backend = make_player(fake_mpv, tmp_path, "slow-load")
    try:
        player.play_tracks(_Adapter().wave_tracks())

        started = time.monotonic()
        for position in (1000, 2000, 3000):
            player.seek(position)
        elapsed = time.monotonic() - started

        assert elapsed < 0.2, f"seek заблокировал вызывающий поток на {elapsed:.2f} с"
    finally:
        player.close()


def test_player_seek_after_stop_is_ignored(fake_mpv, tmp_path) -> None:
    player, backend = make_player(fake_mpv, tmp_path, "idle")
    try:
        player.play_tracks(_Adapter().wave_tracks())
        assert wait_until(lambda: not backend._loading)

        player.stop()
        player.seek(2000)  # раньше: PlayerError

        assert backend.position_ms() == 0
    finally:
        player.close()


def test_player_seek_after_failed_load_does_not_hang(fake_mpv, tmp_path) -> None:
    player, backend = make_player(fake_mpv, tmp_path, "deny-loadfile")
    try:
        with pytest.raises(PlayerError):
            player.play_tracks(_Adapter().wave_tracks())

        player.seek(1000)  # файла нет: контролируемый no-op

        assert backend.position_ms() == 0
    finally:
        player.close()


# --- гонка ответа loadfile и конца прошлого трека ------------------------------
class _Wire(MpvBackend):
    """Без процесса: ответ loadfile и события читатель разбирает до возврата в load()."""

    def __init__(self, after_reply=(), before_reply=()):
        super().__init__()
        self.sent: list[tuple] = []
        self.after_reply, self.before_reply = after_reply, before_reply
        self._entry_id, self._has_file = 1, True

    def start(self):
        pass

    def _command(self, *args, optional=False):
        self.sent.append(args)
        if args[0] != "loadfile":
            return {"error": "success"}
        reply = {"request_id": 7, "error": "success", "data": {"playlist_entry_id": 2}}
        self._pending[7] = (threading.Event(), {})
        for event in self.before_reply:
            self._handle_message(event)
        self._handle_message(reply)
        for event in self.after_reply:
            self._handle_message(event)
        return reply

    def drain(self):
        while not self._events.empty():
            self._events.get()()


OLD_STOPPED = {"event": "end-file", "reason": "stop", "playlist_entry_id": 1}
OLD_FINISHED = {"event": "end-file", "reason": "eof", "playlist_entry_id": 1}


@pytest.mark.parametrize("wire", [{"after_reply": [OLD_STOPPED]}, {"before_reply": [OLD_FINISHED]}])
def test_end_of_previous_track_does_not_cancel_the_new_load(wire):
    backend = _Wire(**wire)
    ended = []
    backend.on_end = lambda reason, token: ended.append((reason, token))
    backend.load("new.flac")
    backend.seek(7000)
    assert not [args for args in backend.sent if args[0] == "seek"]  # файл ещё грузится
    backend._handle_message({"event": "start-file", "playlist_entry_id": 2})
    backend._handle_message({"event": "file-loaded"})
    backend.drain()
    assert ("seek", 7.0, "absolute") in backend.sent
    assert ended == []


def test_new_track_that_failed_at_once_has_nothing_to_seek():
    failed = {"event": "end-file", "reason": "error", "playlist_entry_id": 2}
    backend = _Wire(after_reply=[{"event": "start-file", "playlist_entry_id": 2}, failed])
    ended = []
    backend.on_end = lambda reason, token: ended.append((reason, token))
    token = backend.load("broken.flac")
    backend.drain()
    backend.seek(7000)
    assert not [args for args in backend.sent if args[0] == "seek"]
    assert ended == [("error", token)]


@pytest.mark.parametrize("place", ["before_reply", "after_reply"])
def test_late_start_of_previous_load_is_ignored(place):
    """Быстрые Next: старт и готовность прошлого файла приходят уже после новой загрузки."""
    late = [{"event": "start-file", "playlist_entry_id": 1}, {"event": "file-loaded"}]
    backend = _Wire(**{place: late})
    backend.load("new.flac")
    backend.seek(7000)
    assert not [args for args in backend.sent if args[0] == "seek"]
    backend._handle_message({"event": "start-file", "playlist_entry_id": 2})
    backend._handle_message({"event": "file-loaded"})
    backend.drain()
    assert backend.sent[-1] == ("seek", 7.0, "absolute")
