"""Offline taste baseline. No I/O, model, Qt or playback commands."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from types import MappingProxyType
from typing import Iterable, Mapping

from ..domain import Track


class Outcome(str, Enum):
    FINISHED = "finished"
    USER_SKIP = "user_skip"
    STOPPED = "stopped"
    FAILED = "failed"


@dataclass(frozen=True)
class Observation:
    """A finalized session, not a position snapshot.

    The future collector must count actual listening time (not seek position),
    distinguish manual skips from errors, and assign a unique session ID.
    """

    session_id: str
    track: Track
    listened_ms: int
    outcome: Outcome

    def __post_init__(self) -> None:
        if not self.session_id.strip() or not self.track.provider or not self.track.id:
            raise ValueError("A session ID and provider-qualified track are required")
        if type(self.listened_ms) is not int or self.listened_ms < 0:
            raise ValueError("Listening time must be a non-negative integer")
        if not isinstance(self.outcome, Outcome):
            raise ValueError("Unknown session outcome")


@dataclass(frozen=True)
class Evidence:
    total: int = 0
    count: int = 0

    @property
    def affinity(self) -> float:
        # Shrink towards neutral for sparse evidence and bound repeated plays.
        return self.total / (self.count + 2)


@dataclass(frozen=True)
class TasteProfile:
    tracks: Mapping[str, Evidence]
    artists: Mapping[str, Evidence]


@dataclass(frozen=True)
class Recommendation:
    track: Track
    score: float
    reasons: tuple[str, ...]


def _artists(track: Track) -> tuple[str, ...]:
    return tuple(dict.fromkeys(name.strip().casefold() for name in track.artists if name.strip()))


def _signal(obs: Observation) -> int:
    duration = obs.track.duration_ms
    if type(duration) is not int or duration <= 0:
        return 0
    # A technical failure, stop or long skip is not evidence of dislike.
    if obs.outcome is Outcome.FINISHED and obs.listened_ms * 5 >= duration * 4:
        return 1
    if obs.outcome is Outcome.USER_SKIP and obs.listened_ms <= 30_000 and obs.listened_ms * 4 < duration:
        return -1
    return 0


def _add(target: dict[str, Evidence], key: str, value: int) -> None:
    old = target.get(key, Evidence())
    target[key] = Evidence(old.total + value, old.count + 1)


def build_profile(observations: Iterable[Observation]) -> TasteProfile:
    """Deduplicate finalized sessions; reject contradictory duplicates.

    No timestamps, URLs, storage or network access are required. The caller
    controls which observations are included and their retention.
    """
    seen: dict[str, Observation] = {}
    tracks: dict[str, Evidence] = {}
    artists: dict[str, Evidence] = {}
    for obs in observations:
        if obs.session_id in seen:
            if seen[obs.session_id] != obs:
                raise ValueError("Conflicting observations for one session")
            continue
        seen[obs.session_id] = obs
        value = _signal(obs)
        if not value:
            continue
        _add(tracks, obs.track.key, value)
        for artist in _artists(obs.track):
            _add(artists, artist, value)
    return TasteProfile(MappingProxyType(tracks), MappingProxyType(artists))


def rank_candidates(profile: TasteProfile, candidates: Iterable[Track], *, limit: int = 20) -> tuple[Recommendation, ...]:
    """Rank available candidates; no provider search or queue mutation.

    Ties preserve input order. Reasons are stable machine-readable codes.
    A current explicit like is stronger than implicit behavior.
    """
    if type(limit) is not int or not 0 <= limit <= 1000:
        raise ValueError("Limit must be an integer between 0 and 1000")
    seen: set[str] = set()
    ranked: list[Recommendation] = []
    for track in candidates:
        if not track.available or not track.provider or not track.id or track.key in seen:
            continue
        seen.add(track.key)
        track_score = profile.tracks.get(track.key, Evidence()).affinity
        names = _artists(track)
        artist_score = sum(profile.artists.get(name, Evidence()).affinity for name in names) / len(names) if names else 0.0
        score = 2.0 * int(track.liked) + track_score + 0.5 * artist_score
        reasons: list[str] = []
        if track.liked:
            reasons.append("liked")
        if track_score:
            reasons.append("track_affinity" if track_score > 0 else "track_skip")
        if artist_score:
            reasons.append("artist_affinity" if artist_score > 0 else "artist_skip")
        ranked.append(Recommendation(track, score, tuple(reasons) or ("neutral",)))
    ranked.sort(key=lambda item: -item.score)
    return tuple(ranked[:limit])
