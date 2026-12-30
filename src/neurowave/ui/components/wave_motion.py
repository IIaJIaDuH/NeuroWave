"""Lightweight observer for the two Wave posters, not a second portrait renderer."""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from time import monotonic

from neurowave.franky.capture import Capture
from neurowave.franky.engine import FrankyEngine, Pose

from ..viewmodel import PlayerViewModel, UiState


class WaveSignal:
    """Use Franky's existing opt-in stream, smoothing and stale-frame guards.

    Only the visible poster listens. Player callbacks queue events; the GUI timer
    consumes those events and FFT frames, never PCM or blocking backend calls.
    """

    def __init__(self, vm: PlayerViewModel) -> None:
        self.vm = vm
        self.capture = Capture(hub=vm.pcm)
        self.engine = FrankyEngine(monotonic())
        self._pid: int | None = None
        self._events: deque[tuple[str, str | None, float]] = deque(maxlen=64)
        self._detach: Callable[[], None] | None = None

    def listen(self, snap: UiState) -> None:
        if self._detach is None:
            self.engine.configure(monotonic(), visible=True)
            events = self._events = deque(maxlen=64)
            self._detach = self.vm.observe_franky(lambda name, key, at: events.append((name, key, at)))
        self._drain()
        now = monotonic()
        key = snap.track.key if snap.track else None
        if snap.is_playing and key and (not self.engine.playing or self.engine.track != key):
            self.engine.transport("track", now, key)
        elif not snap.is_playing and self.engine.playing:
            self.engine.transport("paused", now)
        self.engine.configure(now, muted=not snap.applied_volume)

    def _drain(self) -> None:
        for _ in range(64):
            try:
                name, key, at = self._events.popleft()
            except IndexError:
                break
            self.engine.transport(name, monotonic(), key, captured_at=at)

    def sample(self) -> Pose:
        self._drain()
        pid = self.vm.franky_audio_pid if self.engine.accepts_audio else None
        if self._pid is not None and self._pid != pid:
            self.engine.transport("output", monotonic())
        self._pid = pid
        self.capture.select(self.engine.generation, pid)
        for frame in self.capture.drain():
            self.engine.feed(frame, monotonic())
        return self.engine.step(monotonic())

    def stop(self) -> None:
        if self._detach is not None:
            self._detach()
            self._detach = None
            now = monotonic()
            self.engine.transport("stopped", now)
            self.engine.configure(now, visible=False)
            self._pid = None
            self.capture.select(self.engine.generation, None)
