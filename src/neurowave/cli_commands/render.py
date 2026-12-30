"""Общий вывод CLI: консольный слушатель плеера, аккаунт, JSON.

Перенесено из `neurowave.cli` без изменения поведения.
"""

from __future__ import annotations

import json
import logging
import sys
from typing import TYPE_CHECKING, Any

from ..domain import AccountInfo
from ..events import EventName

if TYPE_CHECKING:
    from .doctor import DoctorCheck
    from .playback import StatusReport

log = logging.getLogger(__name__)


def _console_listener(event: str, payload: dict[str, Any]) -> None:
    if event == EventName.TRACK:
        track = payload.get("track")
        quality = payload.get("quality")
        if track is not None:
            suffix = f" [{quality.label()}]" if quality else ""
            origin = " (кеш)" if payload.get("from_cache") else ""
            print(f"▶ {track.label} — {track.duration_text}{suffix}{origin}", flush=True)
            if track.url:
                print(f"   Источник: {track.url}", flush=True)
    elif event in {EventName.PAUSED, EventName.RESUMED, EventName.STOPPED}:
        print(
            {
                EventName.PAUSED: "⏸ пауза",
                EventName.RESUMED: "▶ продолжаем",
                EventName.STOPPED: "■ остановлено",
            }[EventName(event)],
            flush=True,
        )
    elif event == EventName.OUTPUT_LOST:
        print("Выход отключён, музыка на паузе.", flush=True)
    elif event == EventName.VOLUME_LIMITED:
        print(
            f"! Громкость ограничена до {payload.get('applied')} %: усиление выше "
            f"{payload.get('limit')} % включится только после проверки лимитера. "
            f"В настройках сохранено {payload.get('requested')} %.",
            file=sys.stderr,
            flush=True,
        )
    elif event == EventName.ERROR:
        print(f"! {payload.get('error')}", file=sys.stderr, flush=True)
    elif event == EventName.FINISHED:
        print("Очередь завершена.", flush=True)


def _print_account(
    account: AccountInfo,
    as_json: bool,
    subscription: str | None = None,
    unavailable_hint: str | None = None,
) -> None:
    if as_json:
        print(
            json.dumps(
                {
                    "uid": account.uid,
                    "login": account.login,
                    "display_name": account.display_name,
                    "service_available": account.service_available,
                    "plus": account.plus,
                },
                ensure_ascii=False,
            )
        )
        return
    print(f"Аккаунт: {account.title}")
    if account.login:
        print(f"Логин: {account.login}")
    if subscription:
        # Значение приходит из адаптера как bool|None; любой другой тип — «неизвестно».
        if account.plus is True:
            state = "активна"
        elif account.plus is False:
            state = "не активна"
        else:
            state = "неизвестно"
        print(f"Подписка {subscription}: {state}")
    if not account.service_available:
        print(
            unavailable_hint
            or "Сервис сообщает о недоступности — функции каталога могут не работать."
        )


def render_doctor_text(checks: list[DoctorCheck]) -> None:
    for check in checks:
        print(f"{'✓' if check.ok else '✗'} {check.name}: {check.detail}")
    critical = [check.name for check in checks if not check.ok]
    if critical:
        print("\nТребует внимания: " + ", ".join(critical))
        return
    print("\nОкружение готово к работе (звук проверяется на реальном устройстве).")


def render_status_text(report: StatusReport) -> None:
    data = report.data
    print(f"NeuroWave {data['version']}")
    print(f"Каталог состояния: {data['home']}")
    print(f"Провайдер: {data['provider']['title']} ({data['provider']['id']})")
    token = data["token"]
    if token["required"]:
        print("Токен: " + ("сохранён" if token["present"] else "нет") + f" ({token['backend']})")
    else:
        print("Токен: не требуется")
    print(
        f"Аудиовыход: {data['backend']} "
        f"({data['audio_output']}), громкость {data['volume_effective']}%"
    )
    if report.volume_limited:
        print(
            f"Ограничение: в настройках {data['volume']}%, применяется "
            f"{data['volume_effective']}% — лимитер ещё не подтверждён"
        )
    cache = data["cache"]
    print(f"Кеш: {cache['mb']} МБ из {cache['quota_mb']} МБ ({cache['files']} файлов)")
    if report.recent:
        print("Недавно слушали:")
        for track in report.recent:
            print(f"  • {track.label}")
