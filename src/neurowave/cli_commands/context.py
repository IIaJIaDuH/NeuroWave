"""Контекст CLI: пути, настройки, хранилище и адаптер провайдера.

Перенесено из `neurowave.cli` без изменения поведения.
"""

from __future__ import annotations

import argparse
import logging
from dataclasses import dataclass, field
from typing import Any

from ..audio import MpvBackend, NullBackend
from ..config import ConfigStore, Paths, Settings
from ..errors import AuthError, NeuroWaveError
from ..providers import (
    AuthKind,
    Capability,
    ProviderContext,
    ProviderNotImplemented,
    all_specs,
    create,
    discover,
    get_spec,
)
from ..providers.router import ProviderRouter
from ..storage import Database, MediaCache, TokenStore

log = logging.getLogger(__name__)


API_HOSTS = {
    "yandex": "api.music.yandex.net",
    "soundcloud": "api.soundcloud.com",
    "spotify": "api.spotify.com",
}


@dataclass
class Context:
    paths: Paths
    settings: Settings
    db: Database
    cache: MediaCache
    tokens: TokenStore
    adapter: Any
    provider: str = "yandex"
    router: Any = None
    #: Настройки на момент загрузки: при сохранении пишется только разница.
    settings_baseline: dict[str, Any] = field(default_factory=dict)

    def save_settings(self) -> None:
        self.settings_baseline = ConfigStore(self.paths).save_changes(
            self.settings, self.settings_baseline
        )

    @property
    def provider_info(self):
        return get_spec(self.provider).info


def _persist_refreshed_token(ctx: Context) -> None:
    """Сохранить ротированные credentials, если провайдер их обновляет."""
    storage_token = getattr(ctx.adapter, "storage_token", None)
    if not callable(storage_token):
        return
    try:
        current = storage_token()
    except NeuroWaveError:
        return
    if not current:
        return
    if ctx.tokens.load() != current:
        ctx.tokens.save(current)


def _resolve_provider_id(args: argparse.Namespace, settings: Settings) -> str:
    return getattr(args, "provider", None) or settings.provider or "yandex"


def _context(args: argparse.Namespace) -> Context:
    paths = Paths.resolve().ensure()
    settings = ConfigStore(paths).load()
    db = Database(paths.database_file)
    cache = MediaCache(
        paths.cache_dir / "media",
        quota_bytes=settings.cache_quota_bytes,
        ttl_seconds=settings.cache_ttl_seconds,
    )
    cache.evict_expired()
    provider_id = _resolve_provider_id(args, settings)
    discover()
    get_spec(provider_id)  # валидация выбора: UnknownProvider/ProviderNotImplemented
    specs = {spec.info.id: spec for spec in all_specs()}

    def builder_for(info_id: str):
        def build():
            token = TokenStore(paths, provider=info_id).load()
            return create(
                specs[info_id],
                ProviderContext(token=token, paths=paths, settings=settings),
            )

        return build

    router = ProviderRouter(
        {info_id: builder_for(info_id) for info_id in specs}, default=provider_id
    )
    tokens = TokenStore(paths, provider=provider_id)
    return Context(
        paths=paths,
        settings=settings,
        db=db,
        cache=cache,
        tokens=tokens,
        adapter=router.adapter(provider_id),
        provider=provider_id,
        router=router,
        settings_baseline=settings.to_dict(),
    )


def _build_backend(args: argparse.Namespace, settings: Settings):
    choice = getattr(args, "backend", None) or settings.audio_backend
    if choice == "null":
        return NullBackend()
    return MpvBackend()


def _require_token(ctx: Context) -> None:
    info = ctx.provider_info
    if info.auth is AuthKind.NONE:
        return
    if not getattr(ctx.adapter, "token", None):
        hint = (
            "neurowave login --token <ключ>"
            if info.auth is AuthKind.API_TOKEN
            else "neurowave login"
        )
        raise AuthError(f"Требуется вход в {info.title}. Выполните: {hint}")


def _require_capability(ctx: Context, capability: Capability) -> None:
    """Не показывать действие, которого у провайдера нет."""
    info = ctx.provider_info
    if info.supports(capability):
        return
    raise ProviderNotImplemented(
        f"«{info.title}» не поддерживает: {capability.title}."
        + (f" {info.summary}" if info.summary else "")
    )
