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
from ..providers.yandex import YANDEX_MUSIC_MIN_VERSION as YANDEX_MUSIC_MIN_VERSION
from ..providers.yandex import _version_pair as _version_pair
from ..storage import TokenStore, keyring_disabled
from ..storage.cache import DiskShortage, MediaCache, disk_shortage, shortage_text
from .context import _resolve_provider_id
from .render import render_doctor_text
from .report import collect_snapshot, write_report

log = logging.getLogger(__name__)


def _provider_dependency_checks(provider_id: str) -> list[tuple[str, bool, str]]:
    """Проверить только то, что нужно выбранному провайдеру."""
    try:
        spec = get_spec(provider_id)
    except NeuroWaveError:
        return []
    if spec.dependency_check is None:
        return []
    return spec.dependency_check()


@dataclass
class DoctorCheck:
    name: str
    ok: bool
    detail: str

    def to_dict(self) -> dict[str, object]:
        return {"check": self.name, "ok": self.ok, "detail": self.detail}


def _remote_provider_title(provider_id: str) -> str | None:
    """Название провайдера, который играет не через mpv (пульт); иначе None."""
    try:
        info = get_spec(provider_id).info
    except NeuroWaveError:
        return None
    return None if info.plays_in_mpv else info.title


def _cache_shortage(paths: Paths, settings: Settings) -> DiskShortage | None:
    """Нехватка места под квоту кеша. Занятое кешем не считается нехваткой."""
    cache_dir = paths.cache_dir / "media"
    used = 0
    if cache_dir.is_dir():
        try:
            used = MediaCache(cache_dir, quota_bytes=settings.cache_quota_bytes).stats().bytes_used
        except (OSError, NeuroWaveError):
            used = 0
    return disk_shortage(cache_dir, settings.cache_quota_bytes, used_bytes=used)


def collect_doctor(requested_provider: str | None) -> list[DoctorCheck]:
    """Собрать проверки окружения без вывода."""
    checks: list[tuple[str, bool, str]] = []

    python_ok = sys.version_info >= (3, 10)
    checks.append(("Python ≥ 3.10", python_ok, sys.version.split()[0]))

    # Настройки и провайдер нужны уже для строки mpv: пульту mpv не требуется.
    # Ошибку config.json откладываем до своей строки, порядок строк прежний.
    paths = Paths.resolve()
    config_error: str | None = None
    try:
        settings = ConfigStore(paths).load()
    except ConfigError as exc:
        config_error = str(exc)
        # Повреждённый файл не прекращает диагностику: безопасные значения по умолчанию.
        settings = Settings()
    provider_id = _resolve_provider_id(
        argparse.Namespace(provider=requested_provider), settings
    )

    mpv_path = shutil.which("mpv")
    remote_title = _remote_provider_title(provider_id)
    if mpv_path:
        checks.append(("mpv", True, mpv_path))
    elif remote_title is not None:
        checks.append(("mpv", True, f"не нужен: {remote_title} — пульт"))
    else:
        checks.append(("mpv", False, "sudo apt install mpv"))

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

    if config_error is None:
        checks.append(("Конфигурация", True, str(paths.settings_file)))
    else:
        checks.append(("Конфигурация", False, config_error))

    checks.extend(_provider_dependency_checks(provider_id))
    try:
        provider_title = get_spec(provider_id).info.title
        provider_ok, provider_note = True, f"{provider_id} — {provider_title}"
    except NeuroWaveError as exc:
        provider_ok, provider_note = False, str(exc)
    checks.append(("Провайдер", provider_ok, provider_note))

    try:
        provider_info = get_spec(provider_id).info
        needs_auth = provider_info.auth is not AuthKind.NONE
        host = provider_info.health_host
    except NeuroWaveError:
        needs_auth = True
        host = None
    token_present = TokenStore(paths, provider=provider_id).present()
    if not needs_auth:
        checks.append(("Токен", True, "не требуется — локальные файлы"))
    else:
        checks.append(
            ("Токен", True, "сохранён" if token_present else "нет — нужен neurowave login")
        )

    if needs_auth and host:
        network_ok, network_note = _probe_network(host)
        checks.append(("Сеть до API", network_ok, network_note))
    elif needs_auth:
        # Сторонний провайдер: его хост неизвестен, а проверять чужой (Яндекс)
        # бессмысленно — это вводило в заблуждение.
        checks.append(("Сеть до API", True, "не проверяется для этого провайдера"))
    else:
        checks.append(("Сеть", True, "не требуется — файлы на диске"))

    # Строка только при нехватке: в обычном случае вывод не меняется.
    shortage = _cache_shortage(paths, settings)
    if shortage is not None:
        checks.append(("Место для кеша", False, shortage_text(shortage)))

    return [DoctorCheck(name, ok, detail) for name, ok, detail in checks]


def _cmd_doctor(args: argparse.Namespace) -> int:
    provider = getattr(args, "provider", None)
    checks = collect_doctor(provider)
    if args.json:
        print(json.dumps([c.to_dict() for c in checks], ensure_ascii=False, indent=2))
    else:
        render_doctor_text(checks)
    if args.report:
        report = write_report(collect_snapshot(provider, checks), Paths.resolve())
        # Путь — в stderr: stdout остаётся тем же, что без --report (и JSON в том числе).
        print(f"Отчёт для баг-репорта: {report}", file=sys.stderr)
    return 0 if all(c.ok for c in checks) else 1


def _probe_network(host: str = "api.music.yandex.net", port: int = 443) -> tuple[bool, str]:
    try:
        with socket.create_connection((host, port), timeout=1.5):
            return True, f"{host}:{port} доступен"
    except OSError as exc:
        return False, f"нет соединения: {exc}"
