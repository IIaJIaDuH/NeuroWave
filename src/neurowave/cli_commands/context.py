"""Контекст CLI: пути, настройки, хранилище и адаптер провайдера.

Перенесено из `neurowave.cli` без изменения поведения.
"""

from __future__ import annotations

import argparse
import contextlib
import logging
import sys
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
from ..providers.protocols import CredentialRefresher, TokenHolder, implements
from ..providers.local import LOCAL_SPEC
from ..providers.router import ProviderRouter
from ..providers.soundcloud import SOUNDCLOUD_SPEC
from ..providers.spotify import SPOTIFY_SPEC
from ..providers.yandex import YANDEX_SPEC
from ..storage import Database, MediaCache, TokenStore

log = logging.getLogger(__name__)


#: Совместимость: хосты встроенных провайдеров. Источник правды — `ProviderInfo.health_host`.
API_HOSTS = {
    spec.id: spec.info.health_host
    for spec in (YANDEX_SPEC, SOUNDCLOUD_SPEC, SPOTIFY_SPEC, LOCAL_SPEC)
    if spec.info.health_host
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
    router: ProviderRouter | None = None
    #: Настройки на момент загрузки: при сохранении пишется только разница.
    settings_baseline: dict[str, Any] = field(default_factory=dict)
    #: Ресурсы, которые закрываются вместе с контекстом (база и т. п.).
    _resources: contextlib.ExitStack = field(
        default_factory=contextlib.ExitStack, repr=False
    )

    def close(self) -> None:
        """Закрыть ресурсы контекста; повторный вызов безопасен."""
        self._resources.close()

    def __enter__(self) -> Context:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def save_settings(self, *, strict: bool = True) -> None:
        """Записать изменения сессии. Нечитаемый файл не заменяется молча (D-02, ``ConfigError``)."""
        self.settings_baseline = ConfigStore(self.paths).save_changes(
            self.settings, self.settings_baseline, strict=strict
        )

    @property
    def provider_info(self):
        return get_spec(self.provider).info


def _persist_refreshed_token(ctx: Context) -> None:
    """Сохранить ротированные credentials, если провайдер их обновляет."""
    adapter = ctx.adapter
    if not implements(adapter, CredentialRefresher):
        return
    try:
        current = adapter.storage_token()
    except NeuroWaveError:
        return
    if not current:
        return
    if ctx.tokens.load() != current:
        ctx.tokens.save(current)


def _resolve_provider_id(args: argparse.Namespace, settings: Settings) -> str:
    return getattr(args, "provider", None) or settings.provider or "yandex"


def _context(args: argparse.Namespace) -> Context:
    with contextlib.ExitStack() as stack:
        paths = Paths.resolve().ensure()
        settings = ConfigStore(paths).load()
        db = Database(paths.database_file)
        stack.callback(db.close)
        if db.quarantined_path is not None:
            print(
                "База данных повреждена и отложена в "
                f"{db.quarantined_path} (файл не удалён). Создана новая база: "
                "история и лайки в ней пусты. Вход доступен: neurowave login",
                file=sys.stderr,
            )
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
        adapter = router.adapter(provider_id)
        # Всё, что может упасть, — выше: база закрывается стеком. Дальше
        # ресурсы переходят к контексту и закрываются в Context.close().
        return Context(
            paths=paths,
            settings=settings,
            db=db,
            cache=cache,
            tokens=tokens,
            adapter=adapter,
            provider=provider_id,
            router=router,
            settings_baseline=settings.to_dict(),
            _resources=stack.pop_all(),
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
    if not (implements(ctx.adapter, TokenHolder) and ctx.adapter.token):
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
