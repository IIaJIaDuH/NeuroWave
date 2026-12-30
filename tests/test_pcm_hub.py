"""Общий захват PCM: один процесс записи, независимые потребители. Настоящие процессы и каналы, без звука."""

from __future__ import annotations

import os
import sys
import threading
import time

import pytest

from neurowave.franky import capture as module
from neurowave.franky.capture import BROKEN, LIVE, NO_AUDIO, NO_NUMPY, WAIT, Capture, CaptureHub

# Пишет свой PID в журнал и отдаёт постоянный уровень блоками по 20 мс.
RECORDER = """
import os, struct, sys, time
log, value, packets = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
with open(log, "a") as f:
    f.write(f"{os.getpid()}\\n")
block = struct.pack("<hh", value, value) * 960
for _ in range(packets):
    sys.stdout.buffer.write(block)
    sys.stdout.flush()
    time.sleep(0.02)
"""


class Tag:
    """Анализатор-двойник: возвращает поколение, время и первый отсчёт."""

    def __init__(self, generation):
        self.generation = generation

    def push(self, pcm, at):
        return self.generation, at, int.from_bytes(pcm[:2], "little", signed=True)


def _alive(pid):
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def _wait(test, timeout=4.0):
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        if test():
            return
        time.sleep(0.005)
    raise AssertionError("не дождались условия")


class Rig:
    def __init__(self, path):
        self.log = path
        self.packets = 1000
        self.missing = False
        self.lookups = []
        self.hub = CaptureHub(self.lookup)
        self.seen: dict[Capture, list] = {}

    def lookup(self, pid):
        self.lookups.append(pid)
        return None if self.missing else [sys.executable, "-c", RECORDER, str(self.log), str(pid), str(self.packets)]

    def consumer(self, analyzer=Tag):
        sub = Capture(hub=self.hub, analyzer=analyzer)
        self.seen[sub] = []
        return sub

    def started(self):
        return [int(x) for x in self.log.read_text().split()] if self.log.exists() else []

    def got(self, sub, count=3):
        """Ждать новых кадров именно этого потребителя."""
        self.seen[sub] = []

        def enough():
            self.seen[sub] += sub.drain()
            return len(self.seen[sub]) >= count

        _wait(enough)
        return self.seen[sub]


@pytest.fixture
def rig(tmp_path):
    pytest.importorskip("numpy")
    item = Rig(tmp_path / "pids")
    yield item
    item.hub.close()
    item.hub.join()
    assert item.hub._thread is None
    assert not any(_alive(pid) for pid in item.started())


def test_two_consumers_share_one_recorder_and_keep_their_own_frames(rig):
    franky, lab = rig.consumer(), rig.consumer()
    franky.select(1, 100)
    rig.got(franky)
    lab.select(70, 100)
    rig.got(lab)
    franky.drain(), lab.drain()
    time.sleep(0.12)
    a, b = franky.drain(), lab.drain()
    # Чтение одного не забирает кадры другого; поколения у каждого свои.
    assert {f[0] for f in a} == {1} and {f[0] for f in b} == {70}
    assert {f[1] for f in a} & {f[1] for f in b}
    assert len(rig.started()) == 1 and rig.lookups == [100] and rig.hub.consumers == 2
    # Уход одного не перезапускает запись второму.
    franky.select(1, None)
    assert franky.drain() == () and franky.status == WAIT
    rig.got(lab)
    assert len(rig.started()) == 1 and lab.status == LIVE
    lab.select(70, None)
    _wait(lambda: rig.hub._thread is None)
    assert not _alive(rig.started()[0])


def test_queue_is_bounded_for_a_consumer_that_never_reads(rig):
    lazy, reader = rig.consumer(), rig.consumer()
    lazy.select(1, 5)
    reader.select(1, 5)
    rig.got(reader, 25)
    assert len(lazy._frames) == 10


def test_new_generation_drops_old_frames_and_verifies_the_stream_again(rig):
    sub = rig.consumer()
    sub.select(1, 9)
    rig.got(sub)
    changed = time.monotonic()
    sub.select(2, 9)
    frames = rig.got(sub)
    assert all(generation == 2 and at > changed for generation, at, _ in frames)
    assert rig.lookups == [9, 9] and len(rig.started()) == 2
    assert not _alive(rig.started()[0])


def test_same_seek_seen_by_two_consumers_restarts_once(rig):
    first, second = rig.consumer(), rig.consumer()
    first.select(1, 9)
    second.select(1, 9)
    rig.got(first), rig.got(second)
    first.select(2, 9)
    time.sleep(0.05)
    second.select(2, 9)
    changed = time.monotonic()
    assert all(f[0] == 2 and f[1] > changed for f in rig.got(second))
    rig.got(first)
    assert len(rig.started()) == 2
    # Следующая перемотка того же потребителя подряд не склеивается.
    first.select(3, 9)
    first.select(4, 9)
    assert all(f[0] == 4 for f in rig.got(first))


def test_pid_change_never_mixes_two_players(rig):
    franky, lab = rig.consumer(), rig.consumer()
    franky.select(1, 111)
    lab.select(1, 111)
    rig.got(franky), rig.got(lab)
    franky.select(2, 222)
    assert {value for _, _, value in rig.got(franky)} == {222}
    # Второй ещё не заметил нового mpv: чужих кадров он не получает.
    assert {value for _, _, value in lab.drain()} <= {111}
    time.sleep(0.1)
    assert lab.drain() == ()
    lab.select(2, 222)
    assert {value for _, _, value in rig.got(lab)} == {222}
    alive = [pid for pid in rig.started() if _alive(pid)]
    assert len(alive) == 1


def test_recorder_death_is_unavailable_then_recovers(rig):
    rig.packets = 5
    sub = rig.consumer()
    sub.select(1, 7)
    rig.got(sub)
    _wait(lambda: sub.status == NO_AUDIO)
    assert sub.drain() == ()
    rig.packets = 1000
    rig.got(sub)
    assert sub.status == LIVE and len(rig.started()) == 2


def test_ambiguous_stream_is_refused_and_reconnected_later(rig):
    rig.missing = True
    sub = rig.consumer()
    sub.select(1, 7)
    _wait(lambda: sub.status == NO_AUDIO)
    assert not rig.started() and sub.drain() == ()
    rig.missing = False
    rig.got(sub)
    assert sub.status == LIVE


def test_reselect_after_all_consumers_left(rig):
    sub = rig.consumer()
    for generation in (1, 2, 3):
        sub.select(generation, 7)
        assert {f[0] for f in rig.got(sub)} == {generation}
        sub.select(generation, None)
        _wait(lambda: rig.hub._thread is None)


def test_broken_analyzer_does_not_stop_the_other_consumer(rig):
    class Broken(Tag):
        def push(self, pcm, at):
            raise RuntimeError("ошибка измерителя")

    good, bad = rig.consumer(), rig.consumer(Broken)
    bad.select(1, 7)
    good.select(1, 7)
    rig.got(good, 8)
    assert bad.status == BROKEN and good.status == LIVE
    assert len(rig.started()) == 1
    bad.select(2, 7)
    assert bad.status != BROKEN


def test_analyzer_that_recovers_is_reported_live(rig):
    failed = []

    class Once(Tag):
        def push(self, pcm, at):
            if not failed:
                failed.append(at)
                raise RuntimeError("сбой один раз")
            return super().push(pcm, at)

    rig.packets = 10
    sub = rig.consumer(Once)
    sub.select(1, 7)
    _wait(lambda: sub.status == BROKEN)
    rig.packets = 1000
    rig.got(sub)  # запись началась заново, анализатор новый
    assert sub.status == LIVE


def test_unexpected_lookup_error_does_not_kill_the_worker(rig, monkeypatch):
    original, calls = rig.hub._lookup, []

    def fragile(pid):
        calls.append(pid)
        if len(calls) == 1:
            raise RuntimeError("неожиданный сбой")
        return original(pid)

    monkeypatch.setattr(rig.hub, "_lookup", fragile)
    sub = rig.consumer()
    sub.select(1, 7)
    rig.got(sub)
    assert sub.status == LIVE


def test_newcomer_does_not_wait_for_the_retry_pause(rig):
    rig.missing = True
    first, second = rig.consumer(), rig.consumer()
    first.select(1, 7)
    _wait(lambda: first.status == NO_AUDIO)
    rig.missing = False
    asked = time.monotonic()
    second.select(1, 7)
    assert second.status == WAIT
    rig.got(second, 1)
    assert time.monotonic() - asked < 1.0  # пауза между попытками 1,5 с
    late = rig.consumer()
    late.select(1, 7)
    assert late.status != NO_AUDIO and len(rig.started()) == 1


def test_signal_handler_may_close_inside_drain(rig):
    """SIGTERM закрывает окно внутри обработчика, пока GUI-поток держит замок."""
    sub = rig.consumer()
    sub.select(1, 7)
    rig.got(sub)
    done = threading.Event()

    def gui():
        with rig.hub._lock:
            sub.close()
        done.set()

    threading.Thread(target=gui, daemon=True).start()
    assert done.wait(2)


def test_closed_consumer_and_closed_hub_stay_closed(rig):
    sub, other = rig.consumer(), rig.consumer()
    sub.select(1, 7)
    other.select(1, 7)
    rig.got(sub)
    sub.close()
    sub.select(2, 7)
    assert sub.status == WAIT and rig.hub.consumers == 1
    rig.hub.close()
    rig.hub.join()
    assert other.drain() == () and other.status == WAIT and rig.hub._thread is None
    other.select(9, 7)
    assert rig.hub._thread is None


def test_without_numpy_nothing_is_recorded(monkeypatch):
    monkeypatch.setitem(sys.modules, "numpy", None)
    lookups = []
    hub = CaptureHub(lambda pid: lookups.append(pid))
    sub = Capture(hub=hub)
    try:
        sub.select(1, 7)
        _wait(lambda: sub.status == NO_NUMPY)
        assert not lookups and sub.drain() == ()
    finally:
        hub.close()
        hub.join()
    assert hub._thread is None


@pytest.mark.stress
def test_concurrent_consumers_never_run_two_recorders(rig, monkeypatch):
    running, peak, lock = [0], [0], threading.Lock()
    original = CaptureHub._read

    def counted(self, pid, cmd):
        with lock:
            running[0] += 1
            peak[0] = max(peak[0], running[0])
        try:
            original(self, pid, cmd)
        finally:
            with lock:
                running[0] -= 1

    monkeypatch.setattr(module.CaptureHub, "_read", counted)
    rounds = 30 * int(os.getenv("NEUROWAVE_STRESS_ITERATIONS", "1"))

    def churn(sub, seed):
        for i in range(rounds):
            sub.select(i, (None, 11, 12, 11)[(i + seed) % 4])
            sub.drain()
            time.sleep(0.003 * ((i + seed) % 5))

    subs = [rig.consumer() for _ in range(3)]
    threads = [threading.Thread(target=churn, args=(sub, i)) for i, sub in enumerate(subs)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    for sub in subs:
        sub.select(10_000, 11)
    for sub in subs:
        assert all(f[0] == 10_000 and f[2] == 11 for f in rig.got(sub))
    assert peak[0] == 1
