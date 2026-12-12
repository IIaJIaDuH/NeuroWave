"""Deterministic, single-consumer DJ Franky model. Times are monotonic seconds."""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, replace
from random import Random
from types import MappingProxyType

SILENT: tuple[float, ...] = (0.0,) * 7
NEVER = -math.inf
AUDIO_TIMEOUT = 0.45
FRAME_TTL = 0.25
EVENT_TTL = 1.5
SLEEP_AFTER = 90.0
NOD_ATTACK = 0.095
NOD_DURATION = 0.310


@dataclass(frozen=True, slots=True)
class AnalysisFrame:
    generation: int
    captured_at: float
    bass: float
    energy: float
    beat: bool
    bands: tuple[float, ...] = SILENT


@dataclass(frozen=True, slots=True)
class Rule:
    priority: int
    seconds: float
    cooldown: float


RULES = MappingProxyType(
    {
        "bass": Rule(5, 0.78, 25),
        "smile": Rule(10, 1.25, 12),
        "wake": Rule(15, 1.15, 12),
        "repeat": Rule(20, 1.25, 45),
        "skips": Rule(25, 1.45, 45),
        "discovery": Rule(30, 1.05, 45),
        "joke": Rule(35, 1.1, 180),
        "liked": Rule(40, 0.46, 15),
        "failed": Rule(50, 1.25, 30),
    }
)


@dataclass(frozen=True, slots=True)
class Clip:
    name: str
    priority: int
    start: float
    duration: float

    def live(self, now: float) -> bool:
        return self.start <= now < self.start + self.duration


@dataclass(frozen=True, slots=True)
class Pose:
    state: str
    emotion: str
    phase: float = 0
    kick: float = 0
    power: float = 0
    charge: float = 0
    yaw: float = 0
    pitch: float = 0
    roll: float = 0
    drop: float = 0
    sway: float = 0
    shoulder: float = 0
    hair: float = 0
    brace: float = 0
    left: float = 0
    right: float = 0
    smile: float = 0.30
    arch: float = 0
    glance: float = 0
    glint: float = 0
    jaw: float = 0
    bands: tuple[float, ...] = SILENT
    # The Qt cover uses this directly; the native protocol receives the
    # resulting pitch and drop, not an extra control.
    nod: float = 0

    def controls(self) -> tuple[float, ...]:
        return (
            self.phase,
            self.kick,
            self.power,
            self.charge,
            self.yaw,
            self.pitch,
            self.roll,
            self.drop,
            self.sway,
            self.shoulder,
            self.hair,
            self.brace,
            self.left,
            self.right,
            self.smile,
            self.arch,
            self.glance,
            self.glint,
            self.jaw,
            *self.bands,
        )


def unit(x: float) -> float:
    return min(1.0, max(0.0, x))


def follow(prev: float, target: float, dt: float, attack: float, release: float) -> float:
    v = target + (prev - target) * math.exp(-dt / (attack if target > prev else release))
    return target if abs(v - target) < 0.0005 else v


def envelope(t: float, duration: float) -> float:
    return unit(t / min(0.105, duration * 0.32)) * unit((duration - t) / min(0.16, duration * 0.35))


def _nod_envelope(age: float) -> float:
    """Ease into and out of the nod with zero velocity at both ends and at the peak."""
    x = unit(min(age / NOD_ATTACK, (NOD_DURATION - age) / (NOD_DURATION - NOD_ATTACK)))
    return x * x * (3 - 2 * x)


class FrankyEngine:
    """Own on the GUI thread. No playback calls, timers, threads or raw audio in this class."""

    def __init__(self, now: float, *, automatic: bool = False, reduced: bool = False, seed: int | None = None) -> None:
        self.automatic = automatic
        self.reduced = reduced
        self.visible = True
        self.playing = False
        self.muted = False
        self.track: str | None = None
        self.generation = 0
        self._rng = Random(seed)
        self._blink = now + self._rng.uniform(3, 6.2)
        self._last_tick = self._context_at = self._rest_at = now
        self._transport_at = self._event_at = self._last_auto = NEVER
        self._shown: dict[str, float] = {}
        self._wink_left = True
        self._clip: Clip | None = None
        self._runs = 0
        self._skips: deque[float] = deque(maxlen=5)
        self._last_skip = -1
        self._voice = (NEVER, 0.0)
        self._previous = Pose("paused", "neutral")
        self._release: tuple[float, Pose] | None = None
        self._reset_signal()

    def _reset_signal(self) -> None:
        self._last_audio = self._strong = self._hit = self._soft = NEVER
        self._bass = self._energy = self._strength = self._phase = 0.0
        # At most two beats can overlap: 310 ms of motion, 250 ms between accepted beats.
        self._nod_beats: deque[tuple[float, float]] = deque(maxlen=2)
        self._bars = SILENT
        self._frame: AnalysisFrame | None = None

    @property
    def accepts_audio(self) -> bool:
        return self.visible and self.playing and not self.reduced and not self.muted

    def _invalidate(self, now: float, *, clear_clip: bool = True, release: bool = False) -> None:
        self.generation += 1
        self._context_at = now
        self._release = (now, self._previous) if release and not self.reduced else None
        self._reset_signal()
        if self._release:
            self._phase = self._previous.phase
        # Music context changes invalidate only automatic cues. A manual cue
        # or TTS may span a seek, pause or track boundary.
        if clear_clip and (not self.visible or not self._clip or self._clip.priority < 80):
            self._clip = None
            self._voice = (NEVER, 0.0)

    def configure(
        self,
        now: float,
        *,
        automatic: bool | None = None,
        reduced: bool | None = None,
        visible: bool | None = None,
        muted: bool | None = None,
    ) -> None:
        if automatic is not None and self.automatic != automatic:
            self.automatic = automatic
            self._runs = 0
            self._skips.clear()
            self._strong = NEVER
            if self._clip and self._clip.priority < 80:
                self._clip = None
        if reduced is not None and self.reduced != reduced:
            self.reduced = reduced
            self._invalidate(now)
        if muted is not None and self.muted != muted:
            self.muted = muted
            self._invalidate(now, clear_clip=False, release=muted)
        if visible is not None and self.visible != visible:
            self.visible = visible
            self._invalidate(now)
            self._skips.clear()
            self._runs = 0
            self._rest_at = self._last_tick = now
            self._blink = now + self._rng.uniform(3, 6.2)

    def transport(
        self, name: str, now: float, key: str | None = None, *, captured_at: float | None = None
    ) -> str | None:
        """Authoritative lifecycle events. A late state is applied silently, never replayed as a cue."""
        at = now if captured_at is None else captured_at
        if not math.isfinite(at) or not self._transport_at <= at <= now:
            return None
        if name not in {"track", "resumed", "paused", "seek", "output", "finished", "stopped", "failed"}:
            return None
        if name == "track" and (not key or (key == self.track and at == self._transport_at)):
            return None
        self._transport_at = at
        if name in {"output", "seek"}:
            self._invalidate(at)
            return None
        if name in {"paused", "stopped", "finished", "failed"}:
            if name == "paused" and not self.playing:
                return None
            # PlayerService._finish follows PlaybackFailed synchronously.
            # Do not erase a just-started terminal reaction before its first frame.
            if (
                name in {"finished", "failed"}
                and not self.playing
                and self._clip
                and self._clip.name == "failed"
                and self._clip.live(now)
            ):
                return None
            self.playing = False
            self._rest_at = now
            self._invalidate(at, release=name in {"paused", "stopped", "finished"})
            if name != "paused":
                self.track = None
                self._runs = 0
                self._skips.clear()
            return self._auto("failed", now) if name == "failed" and now - at <= EVENT_TTL else None
        if name == "resumed" and self.playing:
            return None
        asleep = not self.playing and now - self._rest_at >= SLEEP_AFTER
        if name == "track":
            self._runs = min(3, self._runs + 1) if key == self.track else 1
            self.track = key
        elif key:
            self.track = key
        self._invalidate(at)
        self.playing = True
        if now - at > EVENT_TTL:
            return None
        cue = "repeat" if name == "track" and self._runs >= 3 else "wake" if asleep else "smile"
        return self._auto(cue, now)

    def event(self, kind: str, now: float, generation: int, captured_at: float, key: str | None = None) -> str | None:
        """Only confirmed user actions. Key and playback epoch guard asynchronous completions."""
        if not (self.playing and self.visible and self.automatic and not self.reduced):
            return None
        if generation != self.generation or not (0 <= now - captured_at <= EVENT_TTL):
            return None
        if captured_at < max(self._event_at, self._context_at) or (key and key != self.track):
            return None
        if kind in {"liked", "next"} and (not key or key != self.track):
            return None
        if kind not in {"liked", "next", "discovery", "joke"}:
            return None
        self._event_at = captured_at
        if kind == "next":
            if self._last_skip == generation:
                return None
            self._last_skip = generation
            self._skips.append(captured_at)
            if len(self._skips) < 5 or captured_at - self._skips[0] > 30:
                return None
            self._skips.clear()
            kind = "skips"
        return self._auto(kind, now)

    def _auto(self, name: str, now: float) -> str | None:
        if not self.automatic or self.reduced or not self.visible:
            return None
        rule = RULES[name]
        current = self._clip if self._clip and self._clip.live(now) else None
        if current and current.priority >= rule.priority:
            return None
        if now - self._shown.get(name, NEVER) < rule.cooldown:
            return None
        if rule.priority < 40 and now - self._last_auto < 3 and name not in {"repeat", "skips"}:
            return None
        self._shown[name] = self._last_auto = now
        if name == "liked":
            name = "wink-left" if self._wink_left else "wink-right"
            self._wink_left = not self._wink_left
        self._clip = Clip(name, rule.priority, now, rule.seconds)
        return name

    def express(self, name: str, now: float, duration: float = 1.0) -> None:
        if name == "neutral":
            self._clip = None
            return
        if name not in {*RULES, "wink-left", "wink-right", "blink", "speech"} or name == "liked":
            raise ValueError("Unknown manual clip")
        if not math.isfinite(duration) or duration <= 0:
            raise ValueError("Positive finite duration required")
        if self._clip and self._clip.name == "speech" and self._clip.live(now) and name != "speech":
            return
        if self.visible:
            self._clip = Clip(name, 100 if name == "speech" else 80, now, duration)
            self._voice = (NEVER, 0.0)

    def speak(self, duration: float, now: float) -> None:
        self.express("speech", now, duration)

    def wake(self, now: float) -> str | None:
        return self._auto("wake", now)

    def voice_level(self, level: float, captured_at: float, now: float) -> None:
        """The optional TTS envelope is independent of music."""
        if (
            self._clip
            and self._clip.name == "speech"
            and self._clip.live(now)
            and self._clip.start <= captured_at
            and self._voice[0] <= captured_at
            and 0 <= now - captured_at <= 0.15
            and 0 <= level <= 1
        ):
            self._voice = (captured_at, level)

    def feed(self, f: AnalysisFrame, now: float) -> bool:
        if not self.accepts_audio or f.generation != self.generation:
            return False
        if not (
            0 <= now - f.captured_at <= FRAME_TTL
            and self._context_at <= f.captured_at
            and self._last_audio < f.captured_at
        ):
            return False
        if (
            len(f.bands) != 7
            or not isinstance(f.beat, bool)
            or not all(0 <= v <= 1 for v in (f.bass, f.energy, *f.bands))
        ):
            return False
        if f.captured_at - self._last_audio > AUDIO_TIMEOUT:
            self._soft = NEVER
        self._last_audio = f.captured_at
        self._frame = f
        if 0.04 < f.energy < 0.41 and f.bass < 0.45:
            if self._soft == NEVER:
                self._soft = f.captured_at
        else:
            self._soft = NEVER
        if f.beat and f.bass >= 0.18 and f.energy >= 0.08 and f.captured_at - self._hit >= 0.25:
            self._hit = f.captured_at
            self._strength = 0.72 * f.bass + 0.28 * f.energy
            self._nod_beats.append((self._hit, self._strength))
            if f.bass >= 0.76 and f.energy >= 0.48:
                if 0.25 <= f.captured_at - self._strong <= 1.0:
                    self._auto("bass", now)
                self._strong = f.captured_at
        return True

    def step(self, now: float) -> Pose:
        pose = self._step(now)
        if self._release is not None:
            at, old = self._release
            tail = unit(1 - (now - at) / 0.34) ** 2
            if tail > 0:
                pose = replace(
                    pose,
                    phase=old.phase,
                    power=old.power * tail,
                    yaw=old.yaw * tail,
                    roll=old.roll * tail,
                    pitch=old.pitch * tail,
                    drop=old.drop * tail,
                    sway=old.sway * tail,
                    shoulder=old.shoulder * tail,
                    bands=tuple(v * tail for v in old.bands),
                    nod=old.nod * tail,
                )
            else:
                self._release = None
        self._previous = pose
        return pose

    def _step(self, now: float) -> Pose:
        if not math.isfinite(now) or now < self._last_tick:
            raise ValueError("Use a monotonic clock")
        dt = now - self._last_tick
        self._last_tick = now
        if not self.visible:
            return Pose("hidden", "neutral")
        if self._clip and not self._clip.live(now):
            self._clip = None
        clip = self._clip
        frame = self._frame if self.accepts_audio and now - self._last_audio <= AUDIO_TIMEOUT else None
        self._bass = follow(self._bass, frame.bass if frame else 0, dt, 0.045, 0.115)
        self._energy = follow(self._energy, frame.energy if frame else 0, dt, 0.06, 0.125)
        self._bars = tuple(
            follow(a, b, dt, 0.033, 0.106) for a, b in zip(self._bars, frame.bands if frame else SILENT, strict=True)
        )
        self._phase = (self._phase + min(dt, 0.08) * 2.5 * self._energy) % 24
        age = now - self._hit
        kick = self._strength * math.sin(math.pi * (age / 0.285) ** 0.61) if frame and 0 <= age < 0.285 else 0.0
        calm = frame is not None and self._soft != NEVER and now - self._soft >= 2
        sleeping = self.automatic and not self.playing and now - self._rest_at >= SLEEP_AFTER and not self.reduced
        state = (
            "sleep"
            if sleeping
            else "paused"
            if not self.playing
            else "muted"
            if self.muted
            else "still"
            if self.reduced
            else "waiting"
            if not frame
            else "quiet"
            if frame.energy <= 0.04
            else "chill"
            if calm
            else "drive"
            if self._energy >= 0.64
            else "listening"
        )
        if self._blink + 0.145 <= now:
            self._blink = now + self._rng.uniform(3, 6.2)
        blink = envelope(now - self._blink, 0.145) if not self.reduced else 0.0
        name = clip.name if clip else "neutral"
        t = now - clip.start if clip else 0.0
        a = envelope(t, clip.duration) if clip else 0.0
        left = right = max(blink, 1.0 if sleeping else 0.52 if calm and self.automatic else 0.0)
        smile, arch, glance, glint, jaw, brace, charge, tilt = 0.30, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0
        if name.startswith("wink-"):
            left, right = (a, 0.0) if name == "wink-left" else (0.0, a)
            smile += 0.69 * a
            glint = a
            tilt = (-1 if name == "wink-left" else 1) * 0.046 * a
        elif name == "wake":
            left = right = unit(1 - t / 0.42)
            brace, arch = a, a * 0.72
        elif name == "blink":
            left = right = a
        elif name == "smile":
            smile += 0.6 * a
            brace = 0.7 * a
        elif name == "repeat":
            smile += 0.86 * a
            arch, glint, tilt = a, 0.8 * a, -0.053 * a
        elif name == "skips":
            arch, glance, smile, tilt = 1.26 * a, -a, 0.3 - 1.18 * a, 0.051 * a
        elif name == "discovery":
            arch, brace, jaw = 1.4 * a, 0.86 * a, 12 * a
        elif name == "joke":
            left = right = a
            smile += 0.96 * a
            jaw = (8 + 6 * math.sin(t * math.tau * 4)) * a
        elif name == "failed":
            arch, smile, glance = -1.04 * a, 0.30 - 1.58 * a, 0.64 * a
        elif name == "bass":
            smile += 0.92 * a
            left = right = 0.37 * a
            brace = a
            charge = unit(1 - t / 0.51) * a if frame and frame.energy > 0.04 else 0.0
        elif name == "speech":
            when, level = self._voice
            mouth = (
                (0.44 + 0.31 * math.sin(33 * t) + 0.18 * math.sin(54 * t))
                if when == NEVER
                else level
                if now - when <= 0.15
                else 0.0
            )
            jaw = 15 * unit(mouth) * a
        if self.reduced:
            return Pose(state, name, left=left, right=right, smile=smile, arch=arch, glance=glance, jaw=jaw)
        sway = math.sin(self._phase * math.pi / 2) * self._energy
        # The lights can punch on a kick, but the neck should never teleport
        # or flip direction when a new beat arrives during the previous nod.
        nod = sum(strength * _nod_envelope(now - hit) for hit, strength in self._nod_beats)
        return Pose(
            state,
            name,
            self._phase,
            kick,
            self._energy,
            charge,
            0.088 * sway,
            0.063 * nod + 0.016 * self._bass - 0.018 * self._energy + 0.045 * sleeping,
            tilt + 0.036 * sway,
            8 * nod + 3 * self._bass + 8 * sleeping,
            sway * 14,
            3 * nod + 4 * self._bass,
            -4 * nod,
            max(brace, 0.5 * self._bass),
            left,
            right,
            smile,
            arch,
            glance,
            glint,
            jaw,
            self._bars,
            nod=nod,
        )
