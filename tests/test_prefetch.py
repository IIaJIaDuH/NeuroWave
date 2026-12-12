"""Prefetcher: отмена устаревшей загрузки, один поток на ключ, тишина при сбоях."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any

from neurowave.audio import NullBackend
from neurowave.config import Settings
from neurowave.domain import Quality, StreamInfo, Track
from neurowave.errors import TrackUnavailable
from neurowave.events import Prefetched
from neurowave.events import PlayerEvent
from neurowave.player import PlayerService
from neurowave.playback.prefetch import Prefetcher
from neurowave.storage.cache import CacheCancelled, MediaCache
from tests.conftest import FakeAdapter, make_track

WAIT = 5.0


class FakeCache:
    def __init__(self) -> None:
        self.keys: set[str] = set()

    def has(self, key: str) -> bool:
        return key in self.keys


class Rig:
    """Фейковая загрузка, которой управляет тест через события."""

    def __init__(self, allowed: bool = True, cached: set[str] | None = None) -> None:
        self.cache = FakeCache()
        self.cache.keys |= cached or set()
        self.allowed = allowed
        self.events: list[PlayerEvent] = []
        self.prefetched = threading.Event()
        self.started: dict[str, threading.Event] = {}
        self.gates: dict[str, threading.Event] = {}
        self.cancels: dict[str, threading.Event] = {}
        self.calls: list[str] = []
        self.stream_error: Exception | None = None
        self.download_error: Exception | None = None
        self.honor_cancel = True
        self.prefetcher = Prefetcher(
            self.cache,  # type: ignore[arg-type]
            self._stream_url,
            lambda track: self.allowed,
            self._emit,
            download=self._download,
        )

    def started_for(self, key: str) -> threading.Event:
        return self.started.setdefault(key, threading.Event())

    def gate(self, key: str) -> threading.Event:
        return self.gates.setdefault(key, threading.Event())

    def _emit(self, event: PlayerEvent) -> None:
        self.events.append(event)
        self.prefetched.set()

    def _stream_url(self, track: Track) -> StreamInfo:
        if self.stream_error is not None:
            raise self.stream_error
        return StreamInfo(f"https://audio.test/{track.id}.mp3", Quality("mp3", 320))

    def _download(self, cache: Any, key: str, url: str, timeout: float = 20.0, **kwargs: Any) -> Path:
        cancel: threading.Event = kwargs["cancel"]
        self.calls.append(key)
        self.cancels[key] = cancel
        self.started_for(key).set()
        if self.download_error is not None:
            raise self.download_error
        self.gate(key).wait(WAIT)
        if self.honor_cancel and cancel.is_set():
            raise CacheCancelled("Загрузка в кеш отменена")
        return Path(key)


def test_switching_next_track_cancels_old_and_starts_new() -> None:
    rig = Rig()
    a, b = make_track(1), make_track(2)
    rig.prefetcher.schedule(a)
    assert rig.started_for(a.key).wait(WAIT)
    assert rig.prefetcher.pending_key == a.key
    rig.prefetcher.schedule(b)
    assert rig.cancels[a.key].is_set()
    assert rig.started_for(b.key).wait(WAIT)
    assert not rig.cancels[b.key].is_set()
    assert rig.prefetcher.pending_key == b.key
    rig.gate(a.key).set()
    rig.gate(b.key).set()
    assert rig.prefetched.wait(WAIT)
    rig.prefetcher.close()
    assert [e.track.key for e in rig.events if isinstance(e, Prefetched)] == [b.key]


def test_repeated_schedule_of_same_track_does_not_restart() -> None:
    rig = Rig()
    a = make_track(1)
    rig.prefetcher.schedule(a)
    assert rig.started_for(a.key).wait(WAIT)
    rig.prefetcher.schedule(a)
    rig.prefetcher.schedule(a)
    assert rig.calls == [a.key]
    assert not rig.cancels[a.key].is_set()
    rig.gate(a.key).set()
    rig.prefetcher.close()
    assert rig.calls == [a.key]


def test_prefetched_is_emitted_for_completed_download() -> None:
    rig = Rig()
    a = make_track(1)
    rig.gate(a.key).set()
    rig.prefetcher.schedule(a)
    assert rig.prefetched.wait(WAIT)
    rig.prefetcher.close()
    assert rig.events == [Prefetched(track=a)]


def test_prefetched_is_not_emitted_for_cancelled_download() -> None:
    rig = Rig()
    a = make_track(1)
    rig.prefetcher.schedule(a)
    assert rig.started_for(a.key).wait(WAIT)
    rig.prefetcher.cancel()
    rig.honor_cancel = False  # загрузка успела дойти до конца, но событие уже неактуально
    rig.gate(a.key).set()
    rig.prefetcher.close()
    assert rig.events == []


def test_cancel_and_close_are_idempotent() -> None:
    rig = Rig()
    rig.prefetcher.cancel()
    rig.prefetcher.close()
    rig.prefetcher.close()
    a = make_track(1)
    rig.prefetcher.schedule(a)
    assert rig.started_for(a.key).wait(WAIT)
    rig.prefetcher.cancel()
    rig.prefetcher.cancel()
    assert rig.prefetcher.pending_key is None
    rig.gate(a.key).set()
    rig.prefetcher.close()
    rig.prefetcher.close()


def test_already_cached_track_is_not_downloaded() -> None:
    a = make_track(1)
    rig = Rig(cached={a.key})
    rig.prefetcher.schedule(a)
    rig.prefetcher.close()
    assert rig.calls == []


def test_cache_not_allowed_is_not_downloaded() -> None:
    rig = Rig(allowed=False)
    rig.prefetcher.schedule(make_track(1))
    rig.prefetcher.close()
    assert rig.calls == []


def test_no_next_track_cancels_live_download() -> None:
    rig = Rig()
    a = make_track(1)
    rig.prefetcher.schedule(a)
    assert rig.started_for(a.key).wait(WAIT)
    rig.prefetcher.schedule(None)
    assert rig.cancels[a.key].is_set()
    assert rig.prefetcher.pending_key is None
    rig.gate(a.key).set()
    rig.prefetcher.close()


def test_next_track_already_cached_cancels_other_live_download() -> None:
    b = make_track(2)
    rig = Rig(cached={b.key})
    a = make_track(1)
    rig.prefetcher.schedule(a)
    assert rig.started_for(a.key).wait(WAIT)
    rig.prefetcher.schedule(b)
    assert rig.cancels[a.key].is_set()
    rig.gate(a.key).set()
    rig.prefetcher.close()
    assert rig.calls == [a.key]


def test_disabled_prefetcher_does_nothing() -> None:
    rig = Rig()
    disabled = Prefetcher(
        rig.cache,  # type: ignore[arg-type]
        rig._stream_url,
        lambda track: True,
        rig._emit,
        enabled=False,
        download=rig._download,
    )
    disabled.schedule(make_track(1))
    disabled.close()
    assert rig.calls == []


def test_missing_cache_does_nothing() -> None:
    rig = Rig()
    prefetcher = Prefetcher(None, rig._stream_url, lambda track: True, rig._emit, download=rig._download)
    prefetcher.schedule(make_track(1))
    prefetcher.close()
    assert rig.calls == []


def test_errors_do_not_escape() -> None:
    rig = Rig()
    rig.stream_error = TrackUnavailable("нет ссылки")
    rig.prefetcher.schedule(make_track(1))
    rig.prefetcher.close()
    assert rig.calls == []
    rig.stream_error = None
    rig.download_error = RuntimeError("сбой")
    rig.prefetcher.schedule(make_track(2))
    assert rig.started_for("2").wait(WAIT)
    rig.prefetcher.close()
    assert rig.events == []


def test_close_returns_within_timeout_even_if_download_hangs() -> None:
    rig = Rig()
    rig.honor_cancel = False
    a = make_track(1)
    rig.prefetcher.schedule(a)
    assert rig.started_for(a.key).wait(WAIT)  # download висит на gate
    started = time.monotonic()
    rig.prefetcher.close(timeout=0.2)
    assert time.monotonic() - started < 2.0
    assert rig.cancels[a.key].is_set()
    rig.gate(a.key).set()  # отпустить поток, чтобы он не пережил тест


def test_player_prefetches_new_next_track_and_cancels_old_one(tmp_path: Path) -> None:
    tracks = [make_track(i) for i in (1, 2, 3)]
    cache = MediaCache(tmp_path / "c")
    player = PlayerService(
        adapter=FakeAdapter(tracks),
        backend=NullBackend(),
        settings=Settings(),
        cache=cache,
        prefetch=True,
    )
    started: dict[str, threading.Event] = {t.key: threading.Event() for t in tracks}
    cancels: dict[str, threading.Event] = {}
    gate = threading.Event()

    def download(cache_arg: Any, key: str, url: str, timeout: float = 20.0, **kwargs: Any) -> Path:
        cancels[key] = kwargs["cancel"]
        started[key].set()
        gate.wait(WAIT)
        if kwargs["cancel"].is_set():
            raise CacheCancelled("Загрузка в кеш отменена")
        return Path(key)

    player._prefetcher._download = download
    try:
        player.play_tracks(tracks)
        assert started[tracks[1].key].wait(WAIT)  # играет 1 -> качается 2
        player.next_track()  # играет 2 -> нужен 3
        assert started[tracks[2].key].wait(WAIT)
        assert cancels[tracks[1].key].is_set()
        assert not cancels[tracks[2].key].is_set()
    finally:
        gate.set()
        player.close()
