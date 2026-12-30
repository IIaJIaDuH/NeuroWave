"""Типизированные события плеера.

Контракт слушателя не меняется: ``listener(name: str, payload: dict)``. Здесь
только имена и формы данных; плеер строит объект события, а слушателю отдаёт
``event.name.value`` (обычную ``str``) и ``event.payload()``.

Зависимости: только stdlib и :mod:`neurowave.domain`.
"""

from __future__ import annotations

from dataclasses import dataclass, fields
from enum import Enum
from typing import Any, ClassVar, Mapping

from .domain import Quality, Track


class EventName(str, Enum):
    PAUSED = "paused"
    RESUMED = "resumed"
    VOLUME = "volume"
    VOLUME_LIMITED = "volume_limited"
    STOPPED = "stopped"
    OUTPUT = "output"
    OUTPUT_LOST = "output_lost"
    TRACK = "track"
    CACHE_HIT = "cache_hit"
    WAVE_REFILL_FAILED = "wave_refill_failed"
    WAVE_EXTENDED = "wave_extended"
    ERROR = "error"
    FAILED = "failed"
    FINISHED = "finished"
    PREFETCHED = "prefetched"
    DSP_APPLIED = "dsp_applied"
    DSP_FAILED = "dsp_failed"


@dataclass(frozen=True)
class PlayerEvent:
    name: ClassVar[EventName]

    def payload(self) -> dict[str, Any]:
        # Мелкая копия: слушатели ждут сами Track/Quality, а не их dict
        # (поэтому не dataclasses.asdict). Порядок ключей — порядок полей.
        return {f.name: getattr(self, f.name) for f in fields(self)}


@dataclass(frozen=True)
class Paused(PlayerEvent):
    name = EventName.PAUSED
    track: Track | None


@dataclass(frozen=True)
class Resumed(PlayerEvent):
    name = EventName.RESUMED
    track: Track | None


@dataclass(frozen=True)
class VolumeChanged(PlayerEvent):
    name = EventName.VOLUME
    volume: int
    requested: int


@dataclass(frozen=True)
class VolumeLimited(PlayerEvent):
    name = EventName.VOLUME_LIMITED
    requested: int
    applied: int
    limit: int


@dataclass(frozen=True)
class Stopped(PlayerEvent):
    name = EventName.STOPPED
    track: Track | None


@dataclass(frozen=True)
class OutputChanged(PlayerEvent):
    name = EventName.OUTPUT
    output: dict[str, Any]


@dataclass(frozen=True)
class OutputLost(PlayerEvent):
    """Выход пропал, и плеер поставил паузу."""

    name = EventName.OUTPUT_LOST


@dataclass(frozen=True)
class TrackStarted(PlayerEvent):
    name = EventName.TRACK
    track: Track
    quality: Quality | None
    from_cache: bool


@dataclass(frozen=True)
class CacheHit(PlayerEvent):
    name = EventName.CACHE_HIT
    track: Track


@dataclass(frozen=True)
class WaveRefillFailed(PlayerEvent):
    name = EventName.WAVE_REFILL_FAILED
    error: str


@dataclass(frozen=True)
class WaveExtended(PlayerEvent):
    name = EventName.WAVE_EXTENDED
    count: int


@dataclass(frozen=True)
class PlaybackError(PlayerEvent):
    name = EventName.ERROR
    error: str
    kind: str = "other"  # вид по типу исключения, см. errors.error_kind


@dataclass(frozen=True)
class PlaybackFailed(PlayerEvent):
    name = EventName.FAILED
    error: str
    kind: str = "other"  # вид по типу исключения, см. errors.error_kind


@dataclass(frozen=True)
class QueueFinished(PlayerEvent):
    name = EventName.FINISHED
    track: Track | None


@dataclass(frozen=True)
class Prefetched(PlayerEvent):
    name = EventName.PREFETCHED
    track: Track


@dataclass(frozen=True)
class DspApplied(PlayerEvent):
    name = EventName.DSP_APPLIED
    status: dict[str, Any]


@dataclass(frozen=True)
class DspFailed(PlayerEvent):
    name = EventName.DSP_FAILED
    status: dict[str, Any]


EVENT_TYPES: dict[EventName, type[PlayerEvent]] = {
    cls.name: cls
    for cls in (
        Paused,
        Resumed,
        VolumeChanged,
        VolumeLimited,
        Stopped,
        OutputChanged,
        OutputLost,
        TrackStarted,
        CacheHit,
        WaveRefillFailed,
        WaveExtended,
        PlaybackError,
        PlaybackFailed,
        QueueFinished,
        Prefetched,
        DspApplied,
        DspFailed,
    )
}


def parse_event(name: str, payload: Mapping[str, Any]) -> PlayerEvent | None:
    """Обратное преобразование для слушателей.

    ``None`` для неизвестного имени; лишние ключи игнорируются, недостающие
    становятся ``None`` — слушатель не должен падать на неполном словаре.
    """
    try:
        cls = EVENT_TYPES[EventName(name)]
    except (KeyError, ValueError):
        return None
    return cls(**{f.name: payload.get(f.name) for f in fields(cls)})
