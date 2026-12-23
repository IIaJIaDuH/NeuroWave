"""Отчёт для баг-репорта: `neurowave doctor --report`.

Архив из двух частей: снимок состояния (`state.json`) и копия журнала, включая
ротированные. Отчёт прикладывают к баг-репорту, поэтому личное убирается и из
снимка, и из копии журнала: токены и подписанные ссылки (ещё раз, поверх
маскировки при записи), логин, домашний каталог и каталоги состояния, адреса
устройств и пути локальных файлов.

Снимок собирается по разделам, и отказ одного не мешает остальным: отчёт
нужнее всего, когда что-то сломано.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import time
import zipfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .. import __version__
from ..audio.profile_store import ProfileRegistry
from ..config import ConfigError, ConfigStore, Paths, Settings
from ..errors import NeuroWaveError
from ..logs import BACKUP_COUNT, LOG_FILE_NAME, redact
from ..providers import all_specs, discover
from ..storage import Database, TokenStore
from .context import _resolve_provider_id

if TYPE_CHECKING:
    from .doctor import DoctorCheck

#: Версия схемы `state.json`: менять, если добавляются или переименовываются разделы.
REPORT_FORMAT = 1
REPORT_FILE = "neurowave-report-{stamp}.zip"
LOCAL_PROVIDER = "local"
LOCAL_FILE = "<файл>"

#: Имена журнала в архиве: текущий и ротированные, новые сначала.
LOG_NAMES = (LOG_FILE_NAME, *(f"{LOG_FILE_NAME}.{index}" for index in range(1, BACKUP_COUNT + 1)))

_Rule = tuple[re.Pattern[str], str]

#: Что маскируется в отчёте поверх `redact`.
_PATTERNS: tuple[_Rule, ...] = (
    # Адрес Bluetooth-устройства в имени выхода (`bluez_output.AB_CD_EF_12_34_56`).
    (re.compile(r"\b(?:[0-9A-F]{2}[:_-]){5}[0-9A-F]{2}\b", re.IGNORECASE), "<mac>"),
    # Логин — обычно e-mail.
    (re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"), "<email>"),
    # Ключ локального трека — путь к файлу внутри `local_music_dir`.
    (re.compile(r"\blocal:[^\s,;)\]\"']+"), f"{LOCAL_PROVIDER}:{LOCAL_FILE}"),
)


def collect_snapshot(requested_provider: str | None, checks: list[DoctorCheck]) -> dict[str, Any]:
    """Снять состояние без вывода и без сети: версия, провайдеры, звук, выход, очередь."""
    paths = Paths.resolve()
    try:
        settings = ConfigStore(paths).load()
    except ConfigError:
        settings = Settings()  # ошибку конфигурации уже показал doctor
    provider_id = _resolve_provider_id(argparse.Namespace(provider=requested_provider), settings)
    return {
        "format": REPORT_FORMAT,
        "created": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "version": __version__,
        "python": platform.python_version(),
        "platform": platform.platform(),
        "provider": provider_id,
        "providers": _providers(paths, provider_id),
        "sound": _sound(settings),
        "output": {
            "backend": settings.audio_backend,
            "audio_output": settings.audio_output or "auto",
            "volume": settings.volume,
            "volume_effective": settings.effective_volume(),
        },
        "queue": _queue(paths),
        "doctor": [check.to_dict() for check in checks],
    }


def _providers(paths: Paths, current: str) -> list[dict[str, Any]]:
    try:
        discover()
        specs = all_specs()
    except NeuroWaveError:
        return []
    return [
        {
            "id": spec.info.id,
            "auth": spec.info.auth.value,
            "token_present": TokenStore(paths, provider=spec.info.id).present(),
            "current": spec.info.id == current,
        }
        for spec in specs
    ]


def _sound(settings: Settings) -> dict[str, Any]:
    registry = ProfileRegistry.from_settings(settings)
    try:
        profile = registry.resolve(settings.dsp_profile)
    except NeuroWaveError as exc:
        return {"id": settings.dsp_profile, "error": str(exc)}
    return {"custom": profile.id in registry.custom, **profile.to_dict()}


def _queue(paths: Paths) -> dict[str, Any]:
    """Снимок очереди без адресов потока; для локальных треков — без путей к файлам."""
    try:
        database = Database(paths.database_file, recover_corrupt=False)
    except Exception as exc:  # noqa: BLE001 — повреждённая база не должна ломать отчёт
        return {"error": str(exc)}
    try:
        snapshot = database.load_queue()
    finally:
        database.close()
    if not snapshot:
        return {}
    items: list[dict[str, Any]] = []
    for item in snapshot.get("items") or []:
        if not isinstance(item, dict):
            continue
        track = {key: value for key, value in item.items() if key != "url"}
        if track.get("provider") == LOCAL_PROVIDER:
            track["id"] = LOCAL_FILE
        items.append(track)
    return {key: value for key, value in snapshot.items() if key != "items"} | {"items": items}


def write_report(snapshot: dict[str, Any], paths: Paths) -> Path:
    """Записать архив в текущий каталог (права 0600) и вернуть его путь."""
    target = Path.cwd() / REPORT_FILE.format(stamp=time.strftime("%Y%m%d-%H%M%S"))
    mask = _Anonymizer(paths)
    try:
        descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except OSError as exc:
        raise NeuroWaveError(f"Не удалось создать отчёт {target.name}: {exc.strerror or exc}") from exc
    try:
        with os.fdopen(descriptor, "wb") as handle, zipfile.ZipFile(handle, "w", zipfile.ZIP_DEFLATED) as archive:
            state = json.dumps(mask.value(snapshot), ensure_ascii=False, indent=2, sort_keys=True) + "\n"
            archive.writestr("state.json", state.encode("utf-8"))
            for name in LOG_NAMES:
                source = paths.log_dir / name
                if source.is_file():
                    text = source.read_text(encoding="utf-8", errors="replace")
                    archive.writestr(name, mask.text(text).encode("utf-8"))
    except BaseException:
        target.unlink(missing_ok=True)  # недописанный архив не должен выглядеть готовым
        raise
    return target


class _Anonymizer:
    """Правила обезличивания одного отчёта: и для снимка, и для копии журнала."""

    def __init__(self, paths: Paths) -> None:
        directories: dict[str, str] = {
            str(directory): f"<{label}>"
            for label, directory in (
                ("config", paths.config_dir),
                ("data", paths.data_dir),
                ("cache", paths.cache_dir),
                ("state", paths.log_dir),
            )
        }
        directories[str(Path.home())] = "~"
        if os.environ.get("NEUROWAVE_HOME"):
            # Каталог состояния целиком: doctor печатает и его без суффикса.
            directories[str(paths.config_dir.parent)] = "<home>"
        # Длинные первыми: иначе домашний каталог съест начало пути состояния.
        self._directories = sorted(directories.items(), key=lambda item: len(item[0]), reverse=True)
        self._rules: tuple[_Rule, ...] = _music_rules(paths)

    def text(self, text: str) -> str:
        # Правила с полным путём — до замены домашнего каталога на `~`.
        for pattern, replacement in self._rules:
            text = pattern.sub(replacement, text)
        for directory, placeholder in self._directories:
            text = text.replace(directory, placeholder)
        text = redact(text)
        for pattern, replacement in _PATTERNS:
            text = pattern.sub(replacement, text)
        return text

    def value(self, value: Any) -> Any:
        if isinstance(value, str):
            return self.text(value)
        if isinstance(value, dict):
            return {key: self.value(item) for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [self.value(item) for item in value]
        return value


def _music_rules(paths: Paths) -> tuple[_Rule, ...]:
    """Папка локальной музыки: её файлы попадают в журнал через сообщения об ошибках."""
    try:
        music_dir = ConfigStore(paths).load().local_music_dir
    except ConfigError:
        return ()
    if not music_dir:
        return ()
    directory = re.escape(str(Path(music_dir).expanduser()))
    return ((re.compile(directory + r"(?:/[^\s\"'<>]*)?"), "<музыка>"),)
