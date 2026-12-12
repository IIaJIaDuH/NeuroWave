"""Read-only rules for choosing Franky's facial expressions."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from .motion import FrankyMotion


class ReactionKind(str, Enum):
    TRACK_STARTED = "track"
    RESUMED = "resumed"
    LIKED = "liked"
    DISCOVERY = "discovery"
    JOKE = "joke"
    PLAYBACK_FAILED = "failed"


@dataclass(frozen=True)
class ReactionEvent:
    kind: ReactionKind
    generation: int
    captured_at: float
    track_key: str | None = None


@dataclass(frozen=True)
class AnalysisFrame:
    generation: int
    captured_at: float
    bass: float
    energy: float
    beat: bool


@dataclass(frozen=True)
class _Rule:
    cue: str
    priority: int
    cooldown: float


_GREETING = _Rule("smile", 10, 12.0)
_REPEAT = _Rule("smirk", 20, 45.0)
_DISCOVERY = _Rule("surprise", 30, 45.0)
_JOKE = _Rule("laugh", 35, 180.0)
_LIKE = _Rule("wink-left", 40, 15.0)
_FAILURE = _Rule("annoyed", 50, 30.0)
_BASS = _Rule("grin", 5, 25.0)
_RULES = {
    ReactionKind.RESUMED: _GREETING,
    ReactionKind.LIKED: _LIKE,
    ReactionKind.DISCOVERY: _DISCOVERY,
    ReactionKind.JOKE: _JOKE,
    ReactionKind.PLAYBACK_FAILED: _FAILURE,
}
_EVENT_MAX_AGE = 1.5
_AUDIO_MAX_AGE = 0.25
_ORDINARY_GAP = 3.0
_NEVER = -float("inf")


class FrankyReactions:
    """Turns observed events into visual cues. All times are monotonic seconds."""

    def __init__(self, motion: FrankyMotion, *, enabled: bool = False) -> None:
        self._motion = motion
        self._enabled = enabled
        self.generation = 0
        self._last_cue_at = _NEVER
        self._last_rule: dict[_Rule, float] = {}
        self._wink_left = True
        self._playing_since = _NEVER
        self._last_event_at = self._last_audio_at = self._strong_beat_at = _NEVER
        self._track_generation: int | None = None
        self._track_key: str | None = None
        self._track_runs = 0

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = enabled
        if not enabled:
            self.suspend()

    def set_generation(self, generation: int) -> bool:
        """Forget pending motion when the producer begins a newer playback context."""
        if generation <= self.generation:
            return False
        self.generation = generation
        self._last_event_at = self._last_audio_at = self._strong_beat_at = _NEVER
        self._motion.clear_audio()
        self._motion.clear_automatic_expression()
        return True

    def set_playing(self, now: float, playing: bool) -> None:
        if playing == self._motion.playing:
            return
        self._motion.set_playing(playing)
        if playing:
            self._playing_since = now
        else:
            self._strong_beat_at = _NEVER
            self._motion.clear_automatic_expression()

    def suspend(self) -> None:
        """Drop a visible reaction and clear the inputs collected for a cue."""
        self._strong_beat_at = _NEVER
        self._track_key = None
        self._track_runs = 0
        self._motion.clear_automatic_expression()

    def _ready(self) -> bool:
        return self._enabled and not self._motion.reduced_motion

    def react(self, now: float, event: ReactionEvent) -> str | None:
        if not self._ready() or event.generation != self.generation:
            return None
        if not 0 <= now - event.captured_at <= _EVENT_MAX_AGE or event.captured_at < self._last_event_at:
            return None
        if not self._motion.playing and event.kind != ReactionKind.PLAYBACK_FAILED:
            return None
        self._last_event_at = event.captured_at

        if event.kind == ReactionKind.TRACK_STARTED:
            if self._track_generation == event.generation:
                return None
            self._track_generation = event.generation
            self._track_runs = min(3, self._track_runs + 1) if event.track_key and event.track_key == self._track_key else 1
            self._track_key = event.track_key
            return self._play(now, _REPEAT if self._track_runs == 3 else _GREETING)
        rule = _RULES.get(event.kind)
        return self._play(now, rule) if rule is not None else None

    def feed_analysis(self, now: float, frame: AnalysisFrame) -> str | None:
        """Drive motion from a fresh frame and grin after two strong, confirmed beats."""
        if not self._motion.playing or self._motion.reduced_motion or frame.generation != self.generation:
            return None
        if not 0 <= now - frame.captured_at <= _AUDIO_MAX_AGE:
            return None
        if frame.captured_at < self._playing_since or frame.captured_at <= self._last_audio_at:
            return None
        self._last_audio_at = frame.captured_at
        self._motion.feed_audio(now, frame.bass, frame.energy, frame.beat)

        if not (self._ready() and frame.beat and 0.76 <= frame.bass <= 1 and 0.48 <= frame.energy <= 1):
            return None
        interval = frame.captured_at - self._strong_beat_at
        if interval < 0.25:
            return None
        self._strong_beat_at = frame.captured_at
        return self._play(now, _BASS) if interval <= 1.0 else None

    def _play(self, now: float, rule: _Rule) -> str | None:
        if now - self._last_rule.get(rule, _NEVER) < rule.cooldown:
            return None
        if rule.priority < _LIKE.priority and now - self._last_cue_at < _ORDINARY_GAP:
            return None
        cue = "wink-right" if rule is _LIKE and not self._wink_left else rule.cue
        if not self._motion.express_automatically(now, cue, rule.priority):
            return None
        if rule is _LIKE:
            self._wink_left = not self._wink_left
        self._last_rule[rule] = self._last_cue_at = now
        return cue
