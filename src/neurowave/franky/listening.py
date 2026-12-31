"""Conservative listening-time accounting for one finalized playback session."""

from __future__ import annotations

from ..domain import Track
from .taste import Observation, Outcome

MAX_GAP_MS = 2000
POSITION_TOLERANCE_MS = 350


class ListeningSession:
    """Single-owner counter, driven by confirmed playback samples.

    Timestamps are monotonic milliseconds, not wall-clock time. The caller
    must invalidate on seek, pause, buffering, recovery or output changes,
    and discard events from other playback generations. No inferred skips.
    """

    def __init__(self, session_id: str, track: Track):
        Observation(session_id, track, 0, Outcome.STOPPED)
        self.session_id = session_id
        self.track = track
        self._last_at: int | None = None
        self._position: int | None = None
        self._listened_ms = 0
        self._closed = False

    @property
    def listened_ms(self) -> int:
        return self._listened_ms

    def invalidate(self) -> None:
        """Break continuity without forgetting the latest timestamp."""
        self._position = None

    def sample(self, at_ms: int, position_ms: int, *, playing: bool) -> None:
        if self._closed:
            return
        if type(at_ms) is not int or type(position_ms) is not int or min(at_ms, position_ms) < 0:
            raise ValueError("Expected non-negative integer milliseconds")
        if self._last_at is not None and at_ms <= self._last_at:
            return
        if playing and self._last_at is not None and self._position is not None:
            elapsed = at_ms - self._last_at
            advanced = position_ms - self._position
            if 0 < elapsed <= MAX_GAP_MS and advanced > 0 and abs(advanced - elapsed) <= POSITION_TOLERANCE_MS:
                self._listened_ms += min(elapsed, advanced)
        self._last_at = at_ms
        self._position = position_ms if playing else None

    def finish(self, outcome: Outcome) -> Observation | None:
        """Finalize once, using an explicitly confirmed outcome."""
        if self._closed:
            return None
        result = Observation(self.session_id, self.track, self._listened_ms, outcome)
        self._closed = True
        self.invalidate()
        return result
