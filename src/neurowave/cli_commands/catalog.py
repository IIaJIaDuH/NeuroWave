"""Команды каталога: search, library, playlists, like, unlike.

Перенесено из `neurowave.cli` без изменения поведения.
"""

from __future__ import annotations

import argparse
import json
import logging

from ..providers import Capability
from .context import Context, _require_capability, _require_token

log = logging.getLogger(__name__)


def _cmd_search(args: argparse.Namespace, ctx: Context) -> int:
    _require_token(ctx)
    _require_capability(ctx, Capability.CATALOG)
    results = ctx.adapter.search(args.query, limit=args.limit)
    if args.json:
        print(
            json.dumps(
                {
                    "tracks": [track.to_dict() for track in results.tracks],
                    "artists": [ref.__dict__ for ref in results.artists],
                    "albums": [ref.__dict__ for ref in results.albums],
                    "playlists": [ref.__dict__ for ref in results.playlists],
                },
                ensure_ascii=False,
            )
        )
        return 0
    if not results.tracks:
        print("Треки не найдены.")
    for index, track in enumerate(results.tracks, start=1):
        print(f"{index:2d}. {track.label} — {track.duration_text}  id={track.id}")
        if track.url:
            print(f"    Источник: {track.url}")
    if results.artists:
        print("\nИсполнители: " + ", ".join(ref.name for ref in results.artists))
    if results.albums:
        print("Альбомы: " + ", ".join(ref.name for ref in results.albums))
    if results.playlists:
        print("Плейлисты: " + ", ".join(f"{ref.name} ({ref.id})" for ref in results.playlists))
    return 0


def _cmd_library(args: argparse.Namespace, ctx: Context) -> int:
    _require_token(ctx)
    _require_capability(ctx, Capability.LIBRARY)
    tracks = ctx.adapter.liked_tracks(limit=args.limit)
    if args.json:
        print(json.dumps([track.to_dict() for track in tracks], ensure_ascii=False))
        return 0
    if not tracks:
        print("В понравившихся пока нет треков.")
    for index, track in enumerate(tracks, start=1):
        print(f"{index:2d}. {track.label} — {track.duration_text}  id={track.id}")
    return 0


def _cmd_playlists(args: argparse.Namespace, ctx: Context) -> int:
    _require_token(ctx)
    _require_capability(ctx, Capability.PLAYLISTS)
    playlists = ctx.adapter.playlists()
    if args.json:
        print(json.dumps([ref.__dict__ for ref in playlists], ensure_ascii=False))
        return 0
    if not playlists:
        print("Плейлисты не найдены.")
    for ref in playlists:
        suffix = f" — {ref.subtitle}" if ref.subtitle else ""
        print(f"[{ref.id}] {ref.name}{suffix}")
    return 0


def _cmd_like(args: argparse.Namespace, ctx: Context) -> int:
    _require_token(ctx)
    _require_capability(ctx, Capability.LIBRARY)
    ok = ctx.adapter.like(args.track_id)
    print("Лайк поставлен." if ok else "Сервис не подтвердил лайк.")
    return 0 if ok else 1


def _cmd_unlike(args: argparse.Namespace, ctx: Context) -> int:
    _require_token(ctx)
    _require_capability(ctx, Capability.LIBRARY)
    ok = ctx.adapter.unlike(args.track_id)
    print("Лайк убран." if ok else "Сервис не подтвердил удаление лайка.")
    return 0 if ok else 1
