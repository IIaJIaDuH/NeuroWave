"""R-02: плеер вызывают из нескольких потоков одновременно.

CLI, поток событий mpv (автопереход), MPRIS, трей и диспетчер окна. Тесты
проверяют, что одновременные команды не ломают машину состояний и очередь,
а запоздавший конец файла прошлого трека не перескакивает текущий.
"""

from __future__ import annotations

import sys
import threading
import time

import pytest

from neurowave.audio import NullBackend
from neurowave.config import Settings
from neurowave.errors import InvalidTransition, PlayerError
from neurowave.player import PlayerService
from neurowave.queue import Queue
from neurowave.state import PlayerStatus
from tests.conftest import FakeAdapter, make_track, stress_iterations


class TokenBackend(NullBackend):
    """Как mpv: каждая загрузка получает свой id и занимает время (IPC)."""

    def __init__(self, delay: float = 0.0) -> None:
        super().__init__()
        self.loads = 0
        self.delay = delay
        self.urls: list[str] = []

    def load(self, url: str, start_ms: int = 0) -> int:
        if self.delay:
            time.sleep(self.delay)  # окно, в которое влезала чужая команда
        super().load(url, start_ms)
        self.loads += 1
        self.urls.append(url)
        return self.loads


def _player(backend=None, tracks=20) -> tuple[PlayerService, FakeAdapter]:
    adapter = FakeAdapter([make_track(i) for i in range(1, tracks + 1)])
    player = PlayerService(
        adapter=adapter,
        backend=backend or NullBackend(),
        queue=Queue(repeat="all"),
        settings=Settings(),
        prefetch=False,
    )
    return player, adapter


@pytest.mark.stress
def test_concurrent_commands_do_not_break_state_machine():
    player, _ = _player(TokenBackend(delay=0.0005))
    player.play_tracks(player.adapter.wave_tracks())
    errors: list[BaseException] = []

    def hammer(action) -> None:
        try:
            for _ in range(stress_iterations(60)):
                try:
                    action()
                except InvalidTransition:
                    raise  # гонка: команда проверила одно состояние, а застала другое
                except PlayerError:
                    pass  # «пауза недоступна в состоянии …» — штатный отказ
        except BaseException as exc:
            errors.append(exc)

    actions = [
        lambda: player.next_track(),
        lambda: player._handle_end("eof"),
        lambda: player.toggle_pause(),
        lambda: player.previous_track(),
        lambda: player.set_volume(50),
    ]
    threads = [threading.Thread(target=hammer, args=(action,)) for action in actions]
    previous = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    try:
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
    finally:
        sys.setswitchinterval(previous)
        player.close()

    assert errors == [], errors[:3]
    assert player.state.status in (PlayerStatus.PLAYING, PlayerStatus.PAUSED)


@pytest.mark.stress
def test_each_transition_moves_queue_exactly_once():
    backend = TokenBackend(delay=0.0005)
    player, _ = _player(backend)
    player.play_tracks(player.adapter.wave_tracks())
    barrier = threading.Barrier(2)
    rounds = stress_iterations(100)

    def worker() -> None:
        barrier.wait()
        for _ in range(rounds):
            player.next_track()

    threads = [threading.Thread(target=worker) for _ in range(2)]
    previous = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    try:
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
    finally:
        sys.setswitchinterval(previous)
    try:
        # 2 × rounds (по умолчанию 200) переходов по кругу из 20 треков:
        # каждый переход — ровно одна загрузка и один сдвиг очереди.
        assert backend.loads == 2 * rounds + 1
        assert player.current_track.id == str(2 * rounds % 20 + 1)
        # Без общего замка два потока сдвигали очередь дважды и грузили один
        # и тот же трек два раза, пропуская соседний.
        loaded = [int(url.rsplit("/", 1)[1].split(".")[0]) for url in backend.urls]
        steps = {(after - before) % 20 for before, after in zip(loaded, loaded[1:], strict=False)}
        assert steps == {1}, f"загрузки не по порядку: шаги {sorted(steps)}"
    finally:
        player.close()


def test_stale_end_of_previous_track_is_ignored():
    backend = TokenBackend()
    player, _ = _player(backend)
    try:
        player.play_tracks(player.adapter.wave_tracks())  # трек 1, загрузка 1
        player.next_track()  # пользователь переключил: трек 2, загрузка 2
        player._handle_end("eof", 1)  # запоздавший конец трека 1
        assert player.current_track.id == "2"

        player._handle_end("eof", 2)  # настоящий конец трека 2
        assert player.current_track.id == "3"
    finally:
        player.close()


def test_end_event_after_close_does_not_restart_playback():
    backend = TokenBackend()
    player, _ = _player(backend)
    player.play_tracks(player.adapter.wave_tracks())
    player.close()
    loads = backend.loads
    player._handle_end("eof", loads)
    assert backend.loads == loads
