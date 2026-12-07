"""Команды удалённого воспроизведения (Spotify Connect): devices, connect, remote.

Перенесено из `neurowave.cli` без изменения поведения.
"""

from __future__ import annotations

import argparse
import json
import logging
from dataclasses import asdict

from ..errors import PlayerError
from ..providers import Capability
from .context import Context, _require_capability, _require_token

log = logging.getLogger(__name__)


def _cmd_devices(args: argparse.Namespace, ctx: Context) -> int:
    """Список устройств Spotify Connect: без них режим «пульт» бесполезен."""
    _require_capability(ctx, Capability.DELEGATED_PLAYBACK)
    _require_token(ctx)
    devices = ctx.adapter.devices()
    if args.json:
        print(json.dumps([asdict(device) for device in devices], ensure_ascii=False))
        return 0
    if not devices:
        print(
            "Устройства Spotify Connect не найдены: откройте Spotify на телефоне "
            "или компьютере и войдите в тот же аккаунт."
        )
        return 1
    for device in devices:
        mark = "*" if device.is_active else " "
        volume = f" · {device.volume_percent}%" if device.volume_percent is not None else ""
        print(f"{mark} {device.name} — {device.type}{volume}  id={device.id}")
    return 0


def _cmd_connect(args: argparse.Namespace, ctx: Context) -> int:
    _require_capability(ctx, Capability.DELEGATED_PLAYBACK)
    _require_token(ctx)
    target = (args.device or "").strip()
    devices = ctx.adapter.devices()
    match = _match_device(devices, target)
    if match is None:
        names = ", ".join(device.name for device in devices) or "ни одного"
        raise PlayerError(f"Устройство «{target}» не найдено. Доступны: {names}.")
    ctx.adapter.transfer(match.id)
    print(f"Воспроизведение перенесено на «{match.name}».")
    return 0


def _match_device(devices: list, target: str):
    """id точный, затем имя точно, затем имя по подстроке — без догадок."""
    if not target:
        return None
    for device in devices:
        if device.id == target:
            return device
    needle = target.casefold()
    for device in devices:
        if device.name.casefold() == needle:
            return device
    for device in devices:
        if needle in device.name.casefold():
            return device
    return None


def _cmd_remote(args: argparse.Namespace, ctx: Context) -> int:
    """Управление устройством сервиса: звук идёт мимо нашего `mpv`."""
    _require_capability(ctx, Capability.DELEGATED_PLAYBACK)
    _require_token(ctx)
    action = args.action
    if action == "play":
        uri = (args.uri or "").strip()
        if uri:
            ctx.adapter.remote_play(uri=uri)
            print(f"Отправлено в Spotify: {uri}")
            return 0
        if not args.query:
            raise PlayerError("Для remote play укажите запрос или --uri")
        results = ctx.adapter.search(args.query, limit=args.limit)
        if not results.tracks:
            raise PlayerError(f"По запросу «{args.query}» треки не найдены")
        track = results.tracks[0]
        ctx.adapter.remote_play(track_ids=[track.id])
        print(f"Играет на устройстве Spotify: {track.label}")
        return 0
    if action == "pause":
        ctx.adapter.remote_pause()
        print("Пауза отправлена в Spotify.")
    elif action == "next":
        ctx.adapter.remote_next()
        print("Следующий трек отправлен в Spotify.")
    else:
        ctx.adapter.remote_previous()
        print("Предыдущий трек отправлен в Spotify.")
    return 0
