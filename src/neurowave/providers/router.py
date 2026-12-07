"""Маршрутизация вызовов к нужному провайдеру.

`PlayerService` работает с треками разных провайдеров в одной очереди.
Роутер смотрит на ``track.provider`` (или на ключ ``provider:track_id``) и
вызывает адаптер этого провайдера; адаптеры создаются лениво и кешируются.

Ошибки здесь не глотаются: если трек требует провайдера, которого нет,
пользователь должен увидеть причину, а не тихую остановку.
"""

from __future__ import annotations

import inspect
from typing import Any, Callable, Mapping

from ..domain import StreamInfo, Track
from ..errors import NeuroWaveError
from .base import Capability, ProviderInfo
from .protocols import StreamProvider, WaveFeedback, WaveSource, implements
from .registry import ProviderNotImplemented, get_spec


class ProviderRouter:
    """Адаптеры по требованию + маршрутизация по провайдеру трека."""

    def __init__(
        self,
        builders: Mapping[str, Callable[[], Any]],
        default: str = "yandex",
    ):
        self._builders = dict(builders)
        self._default = default
        self._adapters: dict[str, Any] = {}

    # --- адаптеры -----------------------------------------------------
    @property
    def default(self) -> str:
        return self._default

    def providers(self) -> list[str]:
        return sorted(self._builders)

    def adapter(self, provider_id: str | None) -> Any:
        pid = provider_id or self._default
        adapter = self._adapters.get(pid)
        if adapter is not None:
            return adapter
        builder = self._builders.get(pid)
        if builder is None:
            known = ", ".join(self.providers()) or "нет"
            raise ProviderNotImplemented(
                f"Трек требует провайдера «{pid}», который не подключён. Доступны: {known}."
            )
        adapter = builder()
        self._adapters[pid] = adapter
        return adapter

    def adapter_for(self, track: Track) -> Any:
        return self.adapter(track.provider)

    # --- данные -------------------------------------------------------
    def stream_url(self, track: Track) -> StreamInfo:
        """Ссылка на поток именно у того провайдера, которому принадлежит трек."""
        adapter = self.adapter_for(track)
        if not implements(adapter, StreamProvider):
            info = self.info(track.provider)
            title = info.title if info else (track.provider or self._default)
            raise ProviderNotImplemented(
                f"«{title}» не отдаёт поток: воспроизведение возможно только "
                "в плеере сервиса."
            )
        stream: StreamInfo = adapter.stream_url(track.id)
        return stream

    def wave_tracks(self, after: str | None = None) -> list[Track]:
        """Пачка персонального потока; ``after`` — ключ последнего трека."""
        adapter = self.adapter(self._default)
        if not implements(adapter, WaveSource):
            info = self.info(self._default)
            title = info.title if info else self._default
            raise ProviderNotImplemented(
                f"«{title}» "
                "не поддерживает персональный поток."
            )
        if after:
            provider, raw_id = Track.split_key(after)
            if provider in (None, self._default) and accepts_keyword(adapter.wave_tracks, "after"):
                return list(adapter.wave_tracks(after=raw_id))
        return list(adapter.wave_tracks())

    def wave_feedback(
        self,
        kind: str,
        track_key: str | None,
        total_played_seconds: float | None = None,
    ) -> bool:
        provider, raw_id = Track.split_key(track_key or "")
        adapter = self.adapter(provider)
        if not implements(adapter, WaveFeedback):
            return False
        return bool(adapter.wave_feedback(kind, raw_id, total_played_seconds))

    # --- политика -----------------------------------------------------
    def info(self, provider_id: str | None) -> ProviderInfo | None:
        pid = provider_id or self._default
        try:
            return get_spec(pid).info
        except NeuroWaveError:
            return None

    def supports(self, capability: Capability, provider_id: str | None = None) -> bool:
        info = self.info(provider_id)
        return bool(info and info.supports(capability))

    def cache_allowed(self, track: Track | None) -> bool:
        """Разрешено ли кешировать этот трек (локальные файлы — незачем)."""
        if track is None:
            return False
        info = self.info(track.provider)
        return True if info is None else bool(info.cache_allowed)


def accepts_keyword(func: Callable[..., Any], name: str) -> bool:
    """Принимает ли функция именованный аргумент (сторонние плагины — старый контракт)."""
    try:
        parameters = inspect.signature(func).parameters
    except (TypeError, ValueError):
        return False
    return name in parameters or any(
        p.kind is inspect.Parameter.VAR_KEYWORD for p in parameters.values()
    )
