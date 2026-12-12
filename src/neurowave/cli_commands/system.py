"""Команды о системе: providers, cache.

Перенесено из `neurowave.cli` без изменения поведения.
"""

from __future__ import annotations

import argparse
import json
import logging
from typing import Any

from ..config import ConfigStore, Paths
from ..providers import AuthKind, all_specs, discover, plugin_errors, planned
from ..storage import MediaCache, TokenStore
from ..storage.cache import disk_shortage, shortage_text
from .context import _resolve_provider_id

log = logging.getLogger(__name__)


def _cmd_providers(args: argparse.Namespace) -> int:
    paths = Paths.resolve().ensure()
    settings = ConfigStore(paths).load()
    current = _resolve_provider_id(args, settings)
    discover()

    rows: list[dict[str, Any]] = []
    for spec in all_specs():
        info = spec.info
        rows.append(
            {
                "id": info.id,
                "title": info.title,
                "summary": info.summary,
                "capabilities": sorted(capability.value for capability in info.capabilities),
                "capabilities_text": info.capabilities_text,
                "auth": info.auth.value,
                "plays_in_mpv": info.plays_in_mpv,
                "cache_allowed": info.cache_allowed,
                "notes": info.notes,
                "token_present": TokenStore(paths, provider=info.id).present(),
                "current": info.id == current,
            }
        )
    unavailable: list[dict[str, Any]] = [
        {
            "id": info.id,
            "title": info.title,
            "summary": info.summary,
            "capabilities_text": info.capabilities_text,
            "notes": info.notes,
        }
        for info in planned()
    ]

    if args.json:
        print(
            json.dumps(
                {
                    "current": current,
                    "connected": rows,
                    "not_connected": unavailable,
                    "plugin_errors": plugin_errors(),
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    print("Провайдеры:")
    for row in rows:
        mark = "*" if row["current"] else " "
        if row["auth"] == AuthKind.NONE.value:
            state = "вход не требуется"
        else:
            state = "токен есть" if row["token_present"] else "нужен вход"
        playback = "поток в mpv" if row["plays_in_mpv"] else "без прямого потока"
        print(f"{mark} {row['id']:<10} {row['title']} — {state}, {playback}")
        if row["summary"]:
            print(f"    {row['summary']}")
        print(f"    возможности: {row['capabilities_text']}")
        if row["notes"]:
            print(f"    ограничения: {row['notes']}")

    if unavailable:
        print("\nИзвестны, но не подключены:")
        for row in unavailable:
            print(f"  {row['id']:<14} {row['title']}")
            if row["summary"]:
                print(f"    {row['summary']}")
            if row["notes"]:
                print(f"    ограничения: {row['notes']}")

    errors = plugin_errors()
    if errors:
        print("\nОшибки сторонних провайдеров:")
        for error in errors:
            print(f"  ! {error}")

    print(f"\nТекущий: {current}. Сменить: neurowave --provider ID …")
    return 0


def _cmd_cache(args: argparse.Namespace) -> int:
    paths = Paths.resolve().ensure()
    settings = ConfigStore(paths).load()
    cache = MediaCache(
        paths.cache_dir / "media",
        quota_bytes=settings.cache_quota_bytes,
        ttl_seconds=settings.cache_ttl_seconds,
    )
    if args.action == "clear":
        cache.clear()
        print("Кеш очищен.")
    elif args.action == "evict":
        removed = cache.evict_expired()
        cache.set_quota(settings.cache_quota_bytes)
        print(f"Удалено устаревших файлов: {removed}.")
    stats = cache.stats()
    print(
        f"Кеш: {stats.megabytes_used} МБ из {stats.megabytes_quota} МБ, файлов: {stats.count}"
    )
    shortage = disk_shortage(
        paths.cache_dir / "media", settings.cache_quota_bytes, used_bytes=stats.bytes_used
    )
    if shortage is not None:
        print(f"Внимание: {shortage_text(shortage)}.")
    return 0
