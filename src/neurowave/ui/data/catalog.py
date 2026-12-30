"""Шлюз окна к провайдеру: поиск, медиатека, плейлисты, история. Без Qt.

Все методы блокирующие (сеть или SQLite). Из GUI-потока их вызывать нельзя:
страницы передают их в :class:`~neurowave.ui.data.loader.Loader`. Отсутствие
возможности — :class:`CapabilityMissing` с русским текстом, который страница
показывает как состояние «не поддерживается».
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from neurowave.domain import NamedRef, SearchResults, Track, WaveChoice
from neurowave.errors import CapabilityMissing
from neurowave.providers.base import Capability
from neurowave.providers.protocols import CAPABILITY_PROTOCOLS, TrackDislike, WaveTuning, implements
from neurowave.providers.router import ProviderRouter
from neurowave.storage.db import Database

_DEFAULT_TITLE = "Сервис"


@dataclass(frozen=True)
class LikeAbility:
    """Что умеет сервис по лайкам: есть ли медиатека, чей это провайдер, почему нет."""

    library: bool
    provider: str | None
    reason: str = ""


class CatalogGateway:
    def __init__(
        self,
        adapter: Any,
        router: ProviderRouter | None = None,
        store: Database | None = None,
    ) -> None:
        self._adapter = adapter
        self._router = router
        self._store = store

    # --- возможности --------------------------------------------------
    def provider_title(self) -> str:
        router = self._router
        if router is not None:
            info = router.info(router.default)
            if info is not None:
                return str(info.title)
        return _DEFAULT_TITLE

    def cover_hosts(self) -> frozenset[str]:
        """Хосты обложек провайдера по умолчанию (без ввода-вывода); без роутера — пусто."""
        router = self._router
        if router is None:
            return frozenset()
        info = router.info(router.default)
        return frozenset(info.cover_hosts) if info is not None else frozenset()

    def local_root(self) -> Path | None:
        """Корень локальной библиотеки, если адаптер — локальные файлы (без ввода-вывода)."""
        root = getattr(self._adapter, "root", None)
        if getattr(self._adapter, "provider", None) == "local" and isinstance(root, Path):
            return root
        return None

    def supports(self, capability: Capability) -> bool:
        """Заявлена ли возможность провайдером и есть ли методы у адаптера."""
        protocols = CAPABILITY_PROTOCOLS.get(capability, ())
        implemented = bool(protocols) and all(implements(self._adapter, p) for p in protocols)
        router = self._router
        if router is not None and router.info(router.default) is not None:
            return bool(router.supports(capability)) and (implemented or not protocols)
        return implemented

    def _require(self, capability: Capability, message: str) -> None:
        if not self.supports(capability):
            raise CapabilityMissing(message)

    def can_tune_wave(self) -> bool:
        return implements(self._adapter, WaveTuning)

    def describe_wave(self, values: tuple[int | None, ...]) -> WaveChoice:
        """Без сети и диска: можно звать из GUI-потока."""
        choice: WaveChoice = self._adapter.describe_wave(*values)
        return choice

    def tune_wave(self, values: tuple[int | None, ...]) -> list[str]:
        if not self.can_tune_wave():
            raise CapabilityMissing("У сервиса нет настроек волны")
        return ["Сохранено в сервисе"] if self._adapter.tune_wave(*values) else []

    def can_dislike_wave(self) -> bool:
        return self.supports(Capability.PERSONAL_RADIO) and implements(self._adapter, TrackDislike)

    def dislike_wave(self, track: Track) -> list[str]:
        """Отметка «не рекомендовать» в аккаунте. Это не отзыв станции: настройка отзывов ни при чём."""
        if not self.can_dislike_wave():
            raise CapabilityMissing("Сервис не умеет отмечать «Не нравится»")
        return ["Отмечено: не рекомендовать"] if self._adapter.dislike(track.id) else []

    def wave_source(self) -> str:
        """Название источника «Моей волны»; без нужных возможностей — ``CapabilityMissing``."""
        if not (self.supports(Capability.PERSONAL_RADIO) or self.supports(Capability.SHUFFLE_LIBRARY)):
            raise CapabilityMissing(f"«{self.provider_title()}» не даёт персональный поток")
        return self.provider_title()

    # --- данные -------------------------------------------------------
    def recent(self, limit: int = 20) -> list[Track]:
        """Недавно слушали: локальная история, без сети."""
        if self._store is None:
            return []
        return list(self._store.recent_tracks(limit))

    def search(self, text: str, limit: int = 30) -> SearchResults:
        self._require(Capability.CATALOG, f"«{self.provider_title()}» не поддерживает поиск")
        results: SearchResults = self._adapter.search(text, limit=limit)
        return results

    def liked(self, limit: int = 200) -> list[Track]:
        self._require(Capability.LIBRARY, f"«{self.provider_title()}» не отдаёт медиатеку")
        return list(self._adapter.liked_tracks(limit=limit))

    def playlists(self) -> list[NamedRef]:
        self._require(Capability.PLAYLISTS, f"«{self.provider_title()}» не отдаёт плейлисты")
        return list(self._adapter.playlists())

    def playlist_tracks(self, playlist: NamedRef, limit: int = 500) -> list[Track]:
        self._require(Capability.PLAYLISTS, f"«{self.provider_title()}» не отдаёт плейлисты")
        return list(self._adapter.playlist_tracks(playlist.id, limit=limit))

    # --- лайки (UI-02c) -------------------------------------------------
    def like_ability(self) -> LikeAbility:
        """Возможности лайков без ввода-вывода (роутер и протоколы в памяти).

        Страницы всё равно зовут его через загрузчик: единое правило «шлюз
        только из лямбды ``loader.request``».
        """
        router = self._router
        provider = router.default if router is not None else None
        library = self.supports(Capability.LIBRARY)
        reason = "" if library else f"«{self.provider_title()}» не поддерживает избранное"
        return LikeAbility(library=library, provider=provider, reason=reason)

    def _require_like(self, track: Track) -> None:
        self._require(Capability.LIBRARY, f"«{self.provider_title()}» не поддерживает избранное")
        router = self._router
        if router is not None and track.provider and track.provider != router.default:
            raise CapabilityMissing(f"Лайк доступен только для треков сервиса «{self.provider_title()}»")

    def like(self, track: Track) -> bool:
        """Поставить лайк: одна попытка адаптера, ответ сервиса без изменений."""
        self._require_like(track)
        return bool(self._adapter.like(track.id))

    def unlike(self, track: Track) -> bool:
        """Убрать лайк: одна попытка адаптера, ответ сервиса без изменений."""
        self._require_like(track)
        return bool(self._adapter.unlike(track.id))
