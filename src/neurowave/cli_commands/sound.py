"""Команды звука: output, sound.

Перенесено из `neurowave.cli` без изменения поведения.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from typing import Any

from ..audio.devices import (
    build_outputs,
    describe_kind,
    probe_default_sink,
    probe_mpv_devices,
    probe_sinks,
)
from ..audio.dsp_graph import build_filter_graph, describe_profile
from ..audio.dsp_profiles import BUILTIN_PROFILES, DspError, get_profile, resolve_profile
from ..audio.profile_store import ProfileRegistry
from .context import Context

log = logging.getLogger(__name__)


def _cmd_output(args: argparse.Namespace, ctx: Context) -> int:
    """Показать выходы и, при желании, выбрать один. Систему не переключаем."""
    devices = probe_mpv_devices(ctx.settings.audio_backend)
    outputs = build_outputs(
        devices, probe_sinks(), ctx.settings.audio_output or None, probe_default_sink()
    )
    if args.set_id:
        known = {output.id for output in outputs}
        if args.set_id not in known:
            print(f"Нет такого аудиовыхода: {args.set_id}", file=sys.stderr)
            print("Доступны: " + ", ".join(sorted(known)), file=sys.stderr)
            return 2
        ctx.settings.audio_output = args.set_id
        ctx.save_settings()
        outputs = build_outputs(devices, probe_sinks(), args.set_id, probe_default_sink())
    if args.json:
        data = {
            "selected": ctx.settings.audio_output or "auto",
            "outputs": [output.to_dict() for output in outputs],
        }
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0
    if not outputs:
        print("mpv не найден или не отдал список устройств. Проверьте: neurowave doctor")
        return 1
    for output in outputs:
        mark = "*" if output.current else " "
        extra = []
        if output.kind != "other":
            extra.append(describe_kind(output.kind))
        if output.codec:
            extra.append(output.codec.upper())
        if output.profile:
            extra.append(output.profile)
        suffix = f"  [{', '.join(extra)}]" if extra else ""
        print(f"{mark} {output.name}{suffix}\n    id={output.id}")
    auto = next((output for output in outputs if output.via_auto), None)
    if args.set_id:
        print(f"Выбрано: {args.set_id} — применится при следующем воспроизведении.")
    elif ctx.settings.audio_output:
        print(f"Сохранённый выбор: {ctx.settings.audio_output}")
    elif auto is not None:
        print(f"Выбор: auto → {auto.name}")
    else:
        print("Выбор: auto (системный маршрут PipeWire)")
    return 0


def _cmd_sound(args: argparse.Namespace, ctx: Context) -> int:
    """Показать или выбрать профиль. Работающий mpv не трогаем из другого процесса."""
    if args.pure and args.enhanced:
        print("Нельзя одновременно --pure и --enhanced.", file=sys.stderr)
        return 2
    chosen = None
    if args.pure:
        chosen = BUILTIN_PROFILES["flat"]
    elif args.enhanced:
        chosen = resolve_profile(ctx.settings.dsp_profile)
        if chosen.mode.value == "pure":
            chosen = BUILTIN_PROFILES["hifi"]
    elif args.profile:
        registry = ProfileRegistry.from_settings(ctx.settings)
        try:
            chosen = registry.get(args.profile) or get_profile(args.profile)
        except DspError as exc:
            print(f"Ошибка: {exc}", file=sys.stderr)
            return 2
    if chosen is not None:
        ctx.settings.dsp_profile = chosen.id
        ctx.save_settings()
    registry = ProfileRegistry.from_settings(ctx.settings)
    profile = registry.resolve(ctx.settings.dsp_profile)
    graph = build_filter_graph(profile)
    note = " (сохранено, применится при следующем воспроизведении)" if chosen is not None else ""
    data: dict[str, Any] = {
        "profile": profile.id,
        "name": profile.name,
        "mode": profile.mode.value,
        "description": describe_profile(profile),
        "preamp_db": profile.preamp_db,
        "bands": len(profile.bands),
        "limiter": profile.limiter.to_dict() if profile.limiter.enabled else None,
        "graph": graph,
        "boost_verified": ctx.settings.boost_verified,
        "available": sorted(BUILTIN_PROFILES),
    }
    if args.profiles:
        data["profiles"] = [
            {"id": item.id, "name": item.name, "builtin": registry.is_builtin(item.id)}
            for item in registry.all()
        ]
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0
    if args.profiles:
        for item in registry.all():
            mark = "*" if item.id == profile.id else " "
            kind = "встроенный" if registry.is_builtin(item.id) else "свой"
            print(f"{mark} {item.name} · {item.id} ({kind})")
        if registry.errors:
            print("Пропущены при чтении: " + "; ".join(registry.errors))
        return 0
    print(f"Профиль: {describe_profile(profile)}{note}")
    print(f"Режим: {profile.mode.value} · id: {profile.id}")
    if args.graph:
        print(f"Граф: {graph or '— (без обработки)'}")
    if profile.limiter.enabled:
        print(
            f"Лимитер: потолок {profile.limiter.ceiling_dbfs:g} dBFS, "
            f"lookahead {profile.limiter.lookahead_ms:g} мс"
        )
    if not ctx.settings.boost_verified:
        print("Усиление выше 100 % выключено: лимитер ещё не подтверждён измерениями")
    return 0
