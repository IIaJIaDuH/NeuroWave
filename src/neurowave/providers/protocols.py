"""Протоколы возможностей провайдера.

Каждая :class:`~neurowave.providers.base.Capability` соответствует набору
методов адаптера. Протоколы ``runtime_checkable``: ``isinstance`` проверяет
только наличие атрибутов, а не сигнатуры (та же семантика, что у прежнего
``getattr(adapter, name, None)``), поэтому сторонние плагины продолжают
работать. Атрибут, равный ``None``, ``isinstance`` считает присутствующим,
а ``getattr(..., None)`` считал отсутствующим; места, где это важно,
дополнительно проверяют ``callable(...)``.

Нужны ли они вызывающему коду, решает :class:`Capability`; соответствие
объявленных возможностей и методов проверяет :func:`missing_protocols`.
"""

from __future__ import annotations

from typing import Any, Iterable, Protocol, runtime_checkable

from ..domain import AccountInfo, SearchResults, StreamInfo, Track, WaveChoice
from .base import Capability


@runtime_checkable
class CatalogProvider(Protocol):  # Capability.CATALOG
    def search(self, text: str, limit: int = ..., kind: str = ...) -> SearchResults: ...

    def account(self) -> AccountInfo: ...


@runtime_checkable
class LibraryProvider(Protocol):  # Capability.LIBRARY
    def liked_tracks(self, limit: int = ...) -> list[Track]: ...

    def like(self, track_id: str) -> bool: ...

    def unlike(self, track_id: str) -> bool: ...


@runtime_checkable
class PlaylistProvider(Protocol):  # Capability.PLAYLISTS
    def playlists(self) -> list[Any]: ...

    def playlist_tracks(self, identifier: Any, limit: int = ...) -> list[Track]: ...


@runtime_checkable
class StreamProvider(Protocol):  # Capability.DIRECT_STREAM
    def stream_url(self, track_id: str) -> StreamInfo: ...


@runtime_checkable
class WaveSource(Protocol):  # PERSONAL_RADIO, SHUFFLE_LIBRARY
    def wave_tracks(self, after: str | None = ...) -> list[Track]: ...


@runtime_checkable
class WaveFeedback(Protocol):  # PERSONAL_RADIO
    def wave_feedback(
        self,
        kind: str,
        track_id: str | None = ...,
        total_played_seconds: float | None = ...,
    ) -> bool: ...


@runtime_checkable
class WaveTuning(Protocol):  # необязательная: настройки подбора волны
    def describe_wave(
        self, mood: int | None, energy: int | None, novelty: int | None, familiar: int | None
    ) -> WaveChoice:
        """Что уйдёт в сервис при таких ручках (``None`` — не тронута). Без сети."""
        ...

    def tune_wave(self, mood: int | None, energy: int | None, novelty: int | None, familiar: int | None) -> bool: ...


@runtime_checkable
class TrackDislike(Protocol):  # необязательная: «не рекомендовать этот трек»
    def dislike(self, track_id: str) -> bool: ...


@runtime_checkable
class RemoteControlProvider(Protocol):  # Capability.DELEGATED_PLAYBACK
    def devices(self) -> list[Any]: ...

    def transfer(self, device_id: str) -> None: ...

    def remote_play(self, track_ids: list[str] | None = ..., uri: str | None = ...) -> None: ...

    def remote_pause(self) -> None: ...

    def remote_next(self) -> None: ...

    def remote_previous(self) -> None: ...


# Необязательные возможности (без Capability).
@runtime_checkable
class Verifiable(Protocol):
    """Умеет проверить ключ запросом к сервису (``login --token``)."""

    def verify(self) -> None: ...


@runtime_checkable
class CredentialRefresher(Protocol):
    """Ротирует credentials: актуальная строка для хранилища."""

    def storage_token(self) -> str: ...


@runtime_checkable
class TokenHolder(Protocol):
    """Хранит токен доступа (``None`` — не выполнен вход)."""

    @property
    def token(self) -> str | None: ...


CAPABILITY_PROTOCOLS: dict[Capability, tuple[type, ...]] = {
    Capability.CATALOG: (CatalogProvider,),
    Capability.LIBRARY: (LibraryProvider,),
    Capability.PLAYLISTS: (PlaylistProvider,),
    Capability.PERSONAL_RADIO: (WaveSource, WaveFeedback),
    Capability.SHUFFLE_LIBRARY: (WaveSource,),
    Capability.DIRECT_STREAM: (StreamProvider,),
    Capability.DELEGATED_PLAYBACK: (RemoteControlProvider,),
    # LYRICS — пока без протокола
}


def protocol_members(protocol: type) -> tuple[str, ...]:
    """Публичные члены протокола (методы и свойства) в порядке объявления."""
    return tuple(name for name in vars(protocol) if not name.startswith("_"))


def implements(adapter: object, protocol: type) -> bool:
    """Реализует ли адаптер протокол — с прежней «утиной» семантикой.

    Не ``isinstance``: начиная с Python 3.12 он смотрит атрибуты через
    ``inspect.getattr_static`` и не видит методы, которые адаптер (например,
    прокси стороннего плагина) отдаёт через ``__getattr__``, а атрибут
    ``stream_url = None`` считает реализацией. Здесь, как раньше с
    ``getattr(adapter, name, None)``: метод должен быть вызываемым, свойство —
    читаться.
    """
    for name in protocol_members(protocol):
        if isinstance(vars(protocol)[name], property):
            try:
                getattr(adapter, name)
            except AttributeError:
                return False
        elif not callable(getattr(adapter, name, None)):
            return False
    return True


def missing_protocols(adapter: object, capabilities: Iterable[Capability]) -> list[str]:
    """Имена протоколов, которые объявлены возможностями, но не реализованы."""
    missing: list[str] = []
    for capability in sorted(capabilities, key=list(Capability).index):
        for protocol in CAPABILITY_PROTOCOLS.get(capability, ()):
            if not implements(adapter, protocol) and protocol.__name__ not in missing:
                missing.append(protocol.__name__)
    return missing
