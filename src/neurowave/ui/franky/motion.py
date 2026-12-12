"""Deterministic pose calculation from time, expression commands and audio levels."""

from __future__ import annotations

from dataclasses import dataclass
from math import exp, isfinite, pi, sin
from random import Random

_AUDIO_TIMEOUT = 0.45
_BEAT_COOLDOWN = 0.25
_BLINK_TIME = 0.115
_REST_LIGHT = 0.32


@dataclass(frozen=True)
class Pose:
    eyes: str
    mouth: str
    angle: float
    drop: float
    light: float


@dataclass(frozen=True)
class Expression:
    eyes: str | None
    mouth: str
    duration: float
    tilt: float = 0.0


EXPRESSIONS = {
    "blink": Expression("closed", "smile", _BLINK_TIME),
    "wink-left": Expression("wink-left", "smirk", 0.46, -1.8),
    "wink-right": Expression("wink-right", "smirk", 0.46, 1.8),
    "smile": Expression(None, "smile", 1.25, 0.9),
    "smirk": Expression("neutral", "smirk", 1.25, -2.0),
    "grin": Expression(None, "grin", 1.25),
    "laugh": Expression("closed", "laugh", 1.10, 1.7),
    "annoyed": Expression("angry", "grimace", 1.25, 2.2),
    "surprise": Expression("wide", "surprised", 1.05, -1.4),
}
_SPEECH_MOUTHS = ("talk", "pucker", "talk", "smile", "pucker", "talk", "smile")


def _unit(value: float) -> float:
    return min(1.0, max(0.0, value)) if isfinite(value) else 0.0


def _ease(current: float, target: float, elapsed: float, seconds: float) -> float:
    value = target + (current - target) * exp(-elapsed / seconds)
    return target if abs(value - target) < 0.001 else value


class FrankyMotion:
    """Time is monotonic seconds, supplied by the caller for every event."""

    def __init__(self, now: float, *, reduced_motion: bool = False, seed: int | None = None) -> None:
        self.reduced_motion = reduced_motion
        self.playing = False
        self._rng = Random(seed)
        self._next_blink = self._blink_after(now)
        self._last_frame = now
        self._action: str | None = None
        self._automatic_priority: int | None = None
        self._action_at = self._action_until = now
        self._last_audio = self._beat_at = -float("inf")
        self._bass = self._energy = self._baseline = 0.0
        self._bass_display = self._energy_display = 0.0
        self._beat_strength = 0.0
        self._side = -1
        self._armed = True
        self._angle = self._drop = 0.0

    def _blink_after(self, now: float) -> float:
        return now + self._rng.uniform(3.0, 6.2)

    def set_playing(self, playing: bool) -> None:
        if self.playing == playing:
            return
        self.playing = playing
        self.clear_audio()

    def clear_audio(self) -> None:
        self._last_audio = self._beat_at = -float("inf")
        self._bass = self._energy = self._baseline = 0.0
        self._beat_strength = 0.0
        self._armed = True

    def feed_audio(self, now: float, bass: float, energy: float, beat: bool | None = None) -> None:
        """Use normalized analyzer levels and an optional authoritative beat event."""
        if not self.playing:
            return
        elapsed = now - self._last_audio
        if elapsed > _AUDIO_TIMEOUT:
            self.clear_audio()
        self._last_audio = now
        self._bass, self._energy = _unit(bass), _unit(energy)

        threshold = max(0.24, self._baseline + 0.13, self._baseline * 1.35)
        if self._bass < max(0.16, self._baseline + 0.045):
            self._armed = True
        detected = self._armed and self._bass >= threshold
        if detected:
            self._armed = False
        if (detected if beat is None else beat) and now - self._beat_at >= _BEAT_COOLDOWN:
            self._beat_at = now
            self._beat_strength = max(0.28, self._bass)
            self._side *= -1
        self._baseline = _ease(self._baseline, self._bass, min(0.04, max(0.0, elapsed)), 0.7)

    def express(self, now: float, name: str, *, duration: float | None = None) -> None:
        """Replace the current cue. Use neutral to release an active cue."""
        if name == "neutral":
            self._action = None
            self._automatic_priority = None
            return
        expression = EXPRESSIONS[name]
        self._start(now, name, expression.duration if duration is None else duration)

    def express_automatically(self, now: float, name: str, priority: int) -> bool:
        if self._action is not None and now < self._action_until:
            active = self._automatic_priority
            if active is None or active >= priority:
                return False
        self.express(now, name)
        self._automatic_priority = priority
        return True

    def clear_automatic_expression(self) -> None:
        if self._automatic_priority is not None:
            self._action = None
            self._automatic_priority = None

    def speak(self, now: float, duration: float) -> None:
        """Start timed mouth movement. Duration is in seconds."""
        self._start(now, "speech", duration)

    def _start(self, now: float, name: str, duration: float) -> None:
        if not isfinite(duration) or duration <= 0:
            raise ValueError("Franky cue duration must be positive and finite")
        self._action = name
        self._automatic_priority = None
        self._action_at = now
        self._action_until = now + duration

    def _face(self, now: float) -> tuple[str, str, float, float]:
        if self._action is not None and now >= self._action_until:
            self._action = None
            self._automatic_priority = None

        eyes_override = None
        mouth = "smile"
        tilt = bounce = 0.0
        if self._action == "speech":
            frame = int((now - self._action_at) * 9)
            mouth = _SPEECH_MOUTHS[frame % len(_SPEECH_MOUTHS)]
        elif self._action is not None:
            expression = EXPRESSIONS[self._action]
            eyes_override, mouth, tilt = expression.eyes, expression.mouth, expression.tilt
            if self._action == "laugh":
                laugh_phase = (now - self._action_at) * 5
                mouth = "laugh" if laugh_phase % 1 < 0.72 else "grin"
                bounce = 2.4 * abs(sin(pi * laugh_phase))

        eyes = "neutral"
        if now >= self._next_blink:
            blink_phase = now - self._next_blink
            if blink_phase >= _BLINK_TIME or eyes_override is not None or self.reduced_motion:
                self._next_blink = self._blink_after(now)
            else:
                eyes = "closed"
        return eyes_override or eyes, mouth, tilt, bounce

    def step(self, now: float) -> Pose:
        elapsed = max(0.0, now - self._last_frame)
        self._last_frame = now
        eyes, mouth, tilt, drop = self._face(now)
        if self.reduced_motion:
            self._angle = self._drop = 0.0
            self._bass_display = self._energy_display = 0.0
            return Pose(eyes, mouth, 0.0, 0.0, _REST_LIGHT)

        active = self.playing and now - self._last_audio <= _AUDIO_TIMEOUT
        self._bass_display = _ease(self._bass_display, self._bass if active else 0.0, elapsed, 0.10)
        self._energy_display = _ease(self._energy_display, self._energy if active else 0.0, elapsed, 0.13)
        pulse = 0.0
        if active:
            phase = (now - self._beat_at) / 0.28
            if 0.0 <= phase <= 1.0:
                pulse = sin(pi * phase**0.6) * self._beat_strength

        # Keep the jaw seated on the collar at the strongest supported beat.
        angle = min(4.0, max(-4.0, tilt + self._side * 4.0 * pulse))
        drop = min(9.0, drop + 2.0 * self._bass_display + 7.0 * pulse)
        self._angle = _ease(self._angle, angle, elapsed, 0.05)
        self._drop = _ease(self._drop, drop, elapsed, 0.05)
        light = min(1.0, _REST_LIGHT + 0.31 * self._energy_display + 0.18 * self._bass_display + 0.34 * pulse)
        return Pose(eyes, mouth, round(self._angle, 2), round(self._drop, 2), round(light, 3))
