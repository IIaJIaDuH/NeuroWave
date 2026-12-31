"""Команды воспроизведения: status, wave, play, playlist, app, tray и сессия.

Перенесено из `neurowave.cli` без изменения поведения.
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sys
import time
from dataclasses import dataclass, field
from typing import Any

from .. import __version__
from ..audio.dsp_profiles import DspMode
from ..domain import Track
from ..errors import ConfigError, PlayerError
from ..player import PlayerService
from ..providers import AuthKind, Capability, ProviderNotImplemented, TokenHolder, implements
from ..queue import Queue
from ..state import PlayerStatus
from .context import Context, _build_backend, _require_capability, _require_token
from .render import _console_listener, render_status_text

log = logging.getLogger(__name__)


@dataclass
class StatusReport:
    #: Ровно тот словарь, что уходит в JSON.
    data: dict[str, Any]
    #: Только для текста: недавние треки и признак ограниченной громкости.
    recent: list[Track] = field(default_factory=list)
    volume_limited: bool = False


def collect_status(ctx: Context) -> StatusReport:
    """Собрать состояние без вывода."""
    stats = ctx.cache.stats()
    recent = ctx.db.recent_tracks(limit=5)
    info = ctx.provider_info
    needs_auth = info.auth is not AuthKind.NONE
    data = {
        "version": __version__,
        "home": str(ctx.paths.config_dir.parent),
        "provider": {"id": info.id, "title": info.title, "auth": info.auth.value},
        "token": {
            "present": implements(ctx.adapter, TokenHolder) and bool(ctx.adapter.token),
            "required": needs_auth,
            "backend": ctx.tokens.backend,
        },
        "backend": ctx.settings.audio_backend,
        "audio_output": ctx.settings.audio_output or "auto",
        "volume": ctx.settings.volume,
        "volume_effective": ctx.settings.effective_volume(),
        "cache": {
            "files": stats.count,
            "mb": stats.megabytes_used,
            "quota_mb": stats.megabytes_quota,
        },
        "recent": [track.to_dict() for track in recent],
    }
    return StatusReport(
        data=data, recent=list(recent), volume_limited=ctx.settings.volume_limited()
    )


def _cmd_status(args: argparse.Namespace, ctx: Context) -> int:
    report = collect_status(ctx)
    if args.json:
        print(json.dumps(report.data, ensure_ascii=False, indent=2))
        return 0
    render_status_text(report)
    return 0


def _cmd_wave(args: argparse.Namespace, ctx: Context) -> int:
    info = ctx.provider_info
    if not info.supports(Capability.PERSONAL_RADIO):
        if info.supports(Capability.SHUFFLE_LIBRARY):
            print(
                f"У «{info.title}» нет персонального потока: случайная выборка из библиотеки.",
                file=sys.stderr,
                flush=True,
            )
        else:
            raise ProviderNotImplemented(
                f"«{info.title}» не поддерживает: {Capability.PERSONAL_RADIO.title}."
            )
    _require_token(ctx)
    return _play_session(args, ctx, lambda player: player.start_wave())


def _cmd_play(args: argparse.Namespace, ctx: Context) -> int:
    # Сначала объясняем отсутствие потока: вход тут ничего не изменит.
    _require_capability(ctx, Capability.DIRECT_STREAM)
    _require_token(ctx)
    if not args.query and not args.track_id:
        raise PlayerError("Укажите поисковый запрос или --id")
    if args.track_id:
        # Проверяем доступность по ID через поиск ссылки на поток.
        track = Track(
            id=str(args.track_id), title=f"Трек {args.track_id}", provider=ctx.provider
        )
        return _play_session(args, ctx, lambda player: player.play_track(track))
    results = ctx.adapter.search(args.query, limit=args.limit)
    if not results.tracks:
        raise PlayerError(f"По запросу «{args.query}» треки не найдены")
    tracks = list(results.tracks)
    print(f"Найдено треков: {len(tracks)}. Ставлю в очередь.")
    return _play_session(args, ctx, lambda player: player.play_tracks(tracks))


def _cmd_playlist(args: argparse.Namespace, ctx: Context) -> int:
    _require_token(ctx)
    _require_capability(ctx, Capability.PLAYLISTS)
    tracks = ctx.adapter.playlist_tracks(args.identifier)
    if not tracks:
        raise PlayerError("Плейлист пуст или недоступен")
    print(f"Треков в плейлисте: {len(tracks)}.")
    return _play_session(args, ctx, lambda player: player.play_tracks(tracks))


def _build_player(args: argparse.Namespace, ctx: Context, listener=None) -> PlayerService:
    backend = _build_backend(args, ctx.settings)
    queue = Queue(repeat=ctx.settings.repeat, shuffle=ctx.settings.shuffle)
    return PlayerService(
        adapter=ctx.adapter,
        backend=backend,
        queue=queue,
        settings=ctx.settings,
        store=ctx.db,
        cache=ctx.cache,
        listener=listener or _console_listener,
        router=ctx.router,
    )


def _start_mpris(player: PlayerService, quit_callback=None):
    """Поднять MPRIS; отсутствие шины не мешает музыке."""
    from ..integrations.mpris_dbus import start_mpris

    service = start_mpris(player, quit_callback=quit_callback)
    if service is not None and not service.available:
        print(f"MPRIS недоступен: {service.error}", file=sys.stderr)
        return None
    return service


def _stop_quietly(service) -> None:
    if service is None:
        return
    try:
        service.stop()
    except Exception:
        log.debug("интеграция не остановилась чисто", exc_info=True)


def _cmd_app(args: argparse.Namespace, ctx: Context) -> int:
    from ..ui.app import UiUnavailable, is_available, run_window
    from ..ui.data.catalog import CatalogGateway

    available, reason = is_available()
    if not available:
        print(f"Окно недоступно: {reason}", file=sys.stderr)
        return 1

    profile = getattr(args, "franky_memory", None)
    if profile is not None and not re.fullmatch(r"[a-zA-Z0-9_-]{1,32}", profile):
        raise ConfigError("Имя профиля памяти: 1–32 латинские буквы, цифры, _ или -")
    if profile is not None and (getattr(args, "backend", None) or ctx.settings.audio_backend) != "mpv":
        raise ConfigError("Память Франки доступна только с mpv")
    player = _build_player(args, ctx)
    if profile is not None:
        from ..franky.memory import MemoryStore
        from ..franky.recorder import ListeningRecorder

        recorder = ListeningRecorder(MemoryStore(
            ctx.paths.data_dir / "franky" / f"{profile}.db", enabled=True
        ))
        try:
            player.attach_memory(recorder)
        except Exception:
            recorder.close()
            player.close()
            raise
    catalog = CatalogGateway(adapter=ctx.adapter, router=ctx.router, store=ctx.db)
    player.open_session()  # прежняя очередь, на паузе; до запуска окна и MPRIS
    try:
        try:
            # Окно пишет настройки сразу после подтверждённого изменения (строго: битый файл не трогает).
            return run_window(
                player,
                catalog,
                save_settings=lambda: ctx.save_settings(strict=True),
                mpris=getattr(args, "mpris", False),
            )
        except UiUnavailable as exc:
            print(f"Окно недоступно: {exc}", file=sys.stderr)
            return 1
    finally:
        try:
            player.close()  # без stop(): он обнулил бы позицию в снимке
        finally:
            _save_on_exit(ctx)


def _save_on_exit(ctx: Context) -> None:
    """Запись настроек при выходе: повреждённый файл не заменяется, пользователь предупреждён."""
    try:
        ctx.save_settings()
    except ConfigError as exc:
        log.warning("настройки не записаны при выходе: %s", type(exc).__name__)
        print(
            "Настройки не записаны: файл config.json повреждён — исправьте или удалите его.",
            file=sys.stderr,
        )


def _cmd_tray(args: argparse.Namespace, ctx: Context) -> int:
    _require_token(ctx)
    from ..integrations.tray import TrayUnavailable, is_available, run_tray

    available, reason = is_available()
    if not available:
        print(f"Трей недоступен: {reason}", file=sys.stderr)
        return 1

    player = _build_player(args, ctx)
    mpris = _start_mpris(player) if getattr(args, "mpris", False) else None
    try:
        player.start_wave()
        try:
            return run_tray(player)
        except TrayUnavailable as exc:
            print(f"Трей недоступен: {exc}", file=sys.stderr)
            return 1
    finally:
        _stop_quietly(mpris)
        player.stop()
        player.close()
        _save_on_exit(ctx)


def _play_session(
    args: argparse.Namespace,
    ctx: Context,
    starter,
) -> int:
    player = _build_player(args, ctx)
    mpris = _start_mpris(player) if getattr(args, "mpris", False) else None
    try:
        starter(player)
        if not args.no_interactive:
            _run_session(player, seconds=args.seconds, interactive=sys.stdin.isatty())
        elif args.seconds:
            _wait_for_seconds(player, args.seconds)
    finally:
        _stop_quietly(mpris)
        player.stop()
        player.close()
        _save_on_exit(ctx)
    return 0


def _run_session(player: PlayerService, seconds: float | None, interactive: bool) -> None:
    started = time.monotonic()
    if interactive:
        print(
            "Управление: q — выход, n — следующий, p — пауза, +/- — громкость, s — состояние",
            flush=True,
        )
    while _still_playing(player, started, seconds):
        if not interactive:
            time.sleep(0.2)
            continue
        try:
            import select

            ready, _, _ = select.select([sys.stdin], [], [], 0.2)
        except (OSError, ValueError):
            time.sleep(0.2)
            continue
        if not ready:
            continue
        line = sys.stdin.readline()
        if not line:
            break
        if not _handle_key(player, line.strip().lower()):
            break


def _wait_for_seconds(player: PlayerService, seconds: float) -> None:
    started = time.monotonic()
    while _still_playing(player, started, seconds):
        time.sleep(0.1)


def _still_playing(player: PlayerService, started: float, seconds: float | None) -> bool:
    if seconds is not None and time.monotonic() - started >= seconds:
        return False
    return player.state.status not in (PlayerStatus.STOPPED, PlayerStatus.IDLE)


def _handle_key(player: PlayerService, key: str) -> bool:
    if key in {"q", "quit", "exit"}:
        return False
    if key in {"n", "next"}:
        player.next_track()
    elif key in {"p", "pause", " "}:
        try:
            player.toggle_pause()
        except PlayerError as exc:
            print(exc, file=sys.stderr)
    elif key in {"+", "="}:
        player.set_volume(player.volume + 5)
    elif key == "-":
        player.set_volume(player.volume - 5)
    elif key in {"e", "effects"}:
        mode = "pure" if player.dsp.status.mode is DspMode.ENHANCED else "enhanced"
        status = player.set_dsp_mode(mode)
        print(f"Звук: {status.mode.value} · {status.name}", flush=True)
    elif key in {"s", "status"}:
        track = player.current_track
        quality = player.current_quality
        parts = [f"Состояние: {player.state.describe()}"]
        if track:
            parts.append(f"Трек: {track.label}")
        if quality:
            parts.append(f"Источник: {quality.label()}")
        print(" | ".join(parts), flush=True)
    return True
