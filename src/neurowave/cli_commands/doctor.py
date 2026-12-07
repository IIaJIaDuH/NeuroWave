"""Команда doctor: диагностика окружения.

Перенесено из `neurowave.cli` без изменения поведения.
"""

from __future__ import annotations

import argparse
import json
import logging
import shutil
import socket
import sys
from dataclasses import dataclass

from ..config import ConfigStore, Paths, Settings
from ..errors import ConfigError, NeuroWaveError
from ..providers import AuthKind, get_spec
from ..storage import TokenStore, keyring_disabled
from .context import API_HOSTS, _resolve_provider_id
from .render import render_doctor_text

log = logging.getLogger(__name__)


#: Минимальная проверенная версия неофициальной библиотеки Яндекс Музыки:
#: контракт ошибок (404/400/429) в более старых версиях другой.
YANDEX_MUSIC_MIN_VERSION = (3, 2)


def _version_pair(value: object) -> tuple[int, int]:
    """Первые два числа версии; ``0.0``, если версия не распознана."""
    numbers: list[int] = []
    for chunk in str(value or "").split(".")[:2]:
        digits = "".join(char for char in chunk if char.isdigit())
        numbers.append(int(digits) if digits else 0)
    while len(numbers) < 2:
        numbers.append(0)
    return numbers[0], numbers[1]


def _provider_dependency_checks(provider_id: str) -> list[tuple[str, bool, str]]:
    """Проверить только то, что нужно выбранному провайдеру."""
    if provider_id == "yandex":
        try:
            import yandex_music
        except ImportError:
            return [("yandex-music", False, "pip install yandex-music")]
        version = getattr(yandex_music, "__version__", "") or ""
        minimum = ".".join(str(part) for part in YANDEX_MUSIC_MIN_VERSION)
        if version and _version_pair(version) < YANDEX_MUSIC_MIN_VERSION:
            return [
                (
                    "yandex-music",
                    False,
                    f"версия {version}: нужна ≥ {minimum} — pip install -U yandex-music",
                )
            ]
        return [("yandex-music", True, version or "установлена")]
    if provider_id == "local":
        try:
            import tinytag

            return [("tinytag", True, getattr(tinytag, "__version__", "установлен"))]
        except ImportError:
            return [
                (
                    "tinytag",
                    True,
                    "не установлен — теги из имён файлов (extras [local])",
                )
            ]
    if provider_id == "soundcloud":
        return [
            ("soundcloud API", True, "стандартная библиотека, доп. пакеты не нужны")
        ]
    if provider_id == "spotify":
        return [
            (
                "spotify API",
                True,
                "стандартная библиотека; поток отдаёт только приложение Spotify",
            )
        ]
    return []


@dataclass
class DoctorCheck:
    name: str
    ok: bool
    detail: str

    def to_dict(self) -> dict[str, object]:
        return {"check": self.name, "ok": self.ok, "detail": self.detail}


def collect_doctor(requested_provider: str | None) -> list[DoctorCheck]:
    """Собрать проверки окружения без вывода."""
    checks: list[tuple[str, bool, str]] = []

    python_ok = sys.version_info >= (3, 10)
    checks.append(("Python ≥ 3.10", python_ok, sys.version.split()[0]))

    mpv_path = shutil.which("mpv")
    checks.append(("mpv", bool(mpv_path), mpv_path or "sudo apt install mpv"))

    if keyring_disabled():
        checks.append(
            ("keyring", True, "отключён (NEUROWAVE_KEYRING) — токен в файле 0600")
        )
    else:
        try:
            import keyring

            backend = keyring.get_keyring()
            checks.append(("keyring", True, type(backend).__name__))
        except Exception:
            checks.append(
                ("keyring", True, "нет backend — токен будет в файле 0600")
            )

    paths = Paths.resolve()
    try:
        paths.ensure()
        probe = paths.data_dir / ".write-test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        checks.append(
            (
                "Каталоги XDG",
                True,
                f"{paths.config_dir.parent} · журнал: {paths.log_dir / 'neurowave.log'}",
            )
        )
    except OSError as exc:
        checks.append(("Каталоги XDG", False, str(exc)))

    # Повреждённый config.json не должен прекращать диагностику: отмечаем
    # неуспешную проверку и продолжаем с безопасными значениями по умолчанию.
    try:
        settings = ConfigStore(paths).load()
    except ConfigError as exc:
        checks.append(("Конфигурация", False, str(exc)))
        settings = Settings()
    else:
        checks.append(("Конфигурация", True, str(paths.settings_file)))

    provider_id = _resolve_provider_id(
        argparse.Namespace(provider=requested_provider), settings
    )
    checks.extend(_provider_dependency_checks(provider_id))
    try:
        provider_title = get_spec(provider_id).info.title
        provider_ok, provider_note = True, f"{provider_id} — {provider_title}"
    except NeuroWaveError as exc:
        provider_ok, provider_note = False, str(exc)
    checks.append(("Провайдер", provider_ok, provider_note))

    try:
        needs_auth = get_spec(provider_id).info.auth is not AuthKind.NONE
    except NeuroWaveError:
        needs_auth = True
    token_present = TokenStore(paths, provider=provider_id).present()
    if not needs_auth:
        checks.append(("Токен", True, "не требуется — локальные файлы"))
    else:
        checks.append(
            ("Токен", True, "сохранён" if token_present else "нет — нужен neurowave login")
        )

    host = API_HOSTS.get(provider_id)
    if needs_auth and host:
        network_ok, network_note = _probe_network(host)
        checks.append(("Сеть до API", network_ok, network_note))
    elif needs_auth:
        # Сторонний провайдер: его хост неизвестен, а проверять чужой (Яндекс)
        # бессмысленно — это вводило в заблуждение.
        checks.append(("Сеть до API", True, "не проверяется для этого провайдера"))
    else:
        checks.append(("Сеть", True, "не требуется — файлы на диске"))

    return [DoctorCheck(name, ok, detail) for name, ok, detail in checks]


def _cmd_doctor(args: argparse.Namespace) -> int:
    checks = collect_doctor(getattr(args, "provider", None))
    if args.json:
        print(json.dumps([c.to_dict() for c in checks], ensure_ascii=False, indent=2))
    else:
        render_doctor_text(checks)
    return 0 if all(c.ok for c in checks) else 1


def _probe_network(host: str = "api.music.yandex.net", port: int = 443) -> tuple[bool, str]:
    try:
        with socket.create_connection((host, port), timeout=1.5):
            return True, f"{host}:{port} доступен"
    except OSError as exc:
        return False, f"нет соединения: {exc}"
