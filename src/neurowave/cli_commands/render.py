"""Общий вывод CLI: консольный слушатель плеера, аккаунт, JSON.

Перенесено из `neurowave.cli` без изменения поведения.
"""

from __future__ import annotations

import json
import logging
import sys
from typing import Any

from ..domain import AccountInfo

log = logging.getLogger(__name__)


def _console_listener(event: str, payload: dict[str, Any]) -> None:
    if event == "track":
        track = payload.get("track")
        quality = payload.get("quality")
        if track is not None:
            suffix = f" [{quality.label()}]" if quality else ""
            origin = " (кеш)" if payload.get("from_cache") else ""
            print(f"▶ {track.label} — {track.duration_text}{suffix}{origin}", flush=True)
            if track.url:
                print(f"   Источник: {track.url}", flush=True)
    elif event in {"paused", "resumed", "stopped"}:
        print({"paused": "⏸ пауза", "resumed": "▶ продолжаем", "stopped": "■ остановлено"}[event], flush=True)
    elif event == "volume_limited":
        print(
            f"! Громкость ограничена до {payload.get('applied')} %: усиление выше "
            f"{payload.get('limit')} % включится только после проверки лимитера. "
            f"В настройках сохранено {payload.get('requested')} %.",
            file=sys.stderr,
            flush=True,
        )
    elif event == "error":
        print(f"! {payload.get('error')}", file=sys.stderr, flush=True)
    elif event == "finished":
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
