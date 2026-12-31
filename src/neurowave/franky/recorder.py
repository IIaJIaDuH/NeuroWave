"""Non-blocking handoff from playback lifecycle to private SQLite memory."""

from __future__ import annotations

import logging
import queue
import threading
import uuid

from ..domain import Track
from .listening import ListeningSession
from .memory import MemoryStore
from .taste import Observation, Outcome

log = logging.getLogger(__name__)


class ListeningRecorder:
    """Lifecycle methods do no I/O. Only the worker calls MemoryStore.record."""

    def __init__(self, store: MemoryStore, *, capacity: int = 128):
        if not store.enabled or capacity < 1:
            raise ValueError("Recorder requires explicit consent and a positive queue capacity")
        self._store = store
        self._queue: queue.Queue[Observation] = queue.Queue(maxsize=capacity)
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._session: ListeningSession | None = None
        self._epoch = 0
        self._seeked = False
        self._thread = threading.Thread(target=self._run, name="franky-memory", daemon=True)
        self._thread.start()

    @property
    def profile(self) -> str:
        return self._store.path.stem

    def begin(self, track: Track) -> None:
        with self._lock:
            if self._stop.is_set():
                return
            self._finish(Outcome.STOPPED)
            self._seeked = False
            if track.provider and track.id:
                self._session = ListeningSession(uuid.uuid4().hex, track)

    def invalidate(self) -> None:
        with self._lock:
            self._epoch += 1
            if self._session is not None:
                self._session.invalidate()

    def seeked(self) -> None:
        """Listening time no longer tells how far the track was heard."""
        self.invalidate()
        with self._lock:
            self._seeked = True

    def discard(self) -> None:
        """Consent withdrawn: the unfinished session must not reach the disk."""
        with self._lock:
            self._epoch += 1
            self._session = None

    def token(self) -> int | None:
        with self._lock:
            return self._epoch if self._session is not None and not self._stop.is_set() else None

    def sample(self, token: int, at_ms: int, position_ms: int) -> None:
        with self._lock:
            if token == self._epoch and self._session is not None and not self._stop.is_set():
                self._session.sample(at_ms, position_ms, playing=True)

    def finish(self, outcome: Outcome) -> None:
        with self._lock:
            self._finish(outcome)

    def _finish(self, outcome: Outcome) -> None:
        self._epoch += 1
        session, self._session = self._session, None
        if session is None:
            return
        # No confirmed progress: cannot distinguish buffering from a quick skip.
        if not session.listened_ms:
            return
        if self._seeked and outcome is Outcome.USER_SKIP:
            outcome = Outcome.STOPPED  # skip after a seek is not a quick dislike
        observation = session.finish(outcome)
        if observation is not None:
            try:
                self._queue.put_nowait(observation)
            except queue.Full:
                log.warning("Franky memory queue full; observation dropped")

    def _run(self) -> None:
        while not self._stop.is_set() or not self._queue.empty():
            try:
                observation = self._queue.get(timeout=0.1)
            except queue.Empty:
                continue
            try:
                self._store.record(observation)
            except Exception:
                # No track names, IDs, paths or exception content in shared logs.
                log.warning("Franky memory write failed; observation dropped")
            finally:
                self._queue.task_done()

    def close(self, timeout: float = 2.0) -> bool:
        with self._lock:
            if not self._stop.is_set():
                self._finish(Outcome.STOPPED)
                self._stop.set()
        self._thread.join(timeout)
        return not self._thread.is_alive()
