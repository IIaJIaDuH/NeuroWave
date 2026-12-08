"""Шлюз окна к провайдеру: поиск, медиатека, плейлисты, история. Без Qt.

Все методы блокирующие (сеть или SQLite). Из GUI-потока их вызывать нельзя:
страницы передают их в :class:`~neurowave.ui.data.loader.Loader`. Отсутствие
возможности — :class:`CapabilityMissing` с русским текстом, который страница
показывает как состояние «не поддерживается».
"""

from __future__ import annotations

from typing import Any

from neurowave.domain import NamedRef, SearchResults, Track
from neurowave.errors import CapabilityMissing
from neurowave.providers.base import Capability
from neurowave.providers.protocols import CAPABILITY_PROTOCOLS, implements
from neurowave.providers.router import ProviderRouter
from neurowave.storage.db import Database

_DEFAULT_TITLE = "Сервис"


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
