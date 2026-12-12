"""Отчёт для баг-репорта: обезличивание состояния и сборка zip-архива.

Модуль чистый: без Qt и без argparse. Все данные, которые уходят в архив,
проходят через :class:`Anonymizer` или через белые списки
(:func:`settings_summary`, :func:`queue_summary`). Токены, имя пользователя,
домашний каталог, пути и имена локальных музыкальных файлов, названия треков
и артистов, логин и id аудиоустройств (включая MAC в id Bluetooth) в архив
не попадают.
"""

from __future__ import annotations

import io
import json
import os
import platform
import re
import tempfile
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

from .audio.devices import classify
from .audio.dsp_profiles import BUILTIN_PROFILES
from .config import Settings
from .domain import Track
from .logs import BACKUP_COUNT, LOG_FILE_NAME, redact

REPORT_FORMAT = 1
ARCHIVE_PREFIX = "neurowave-report"
MUSIC_MASK = "<папка музыки>"
USER_MASK = "<пользователь>"
HOME_MASK = "~"
#: Ключ локального трека — относительный путь в папке музыки (`local:Artist/Song.flac`).
_LOCAL_KEY = re.compile(r"\blocal:(?!\s)[^\r\n]*")

_WORD_CHARS = "A-Za-z0-9_.\\-"
_PROVIDER_NAME = re.compile(r"[a-z][a-z0-9_-]{0,31}")
_REPEAT_VALUES = frozenset({"off", "all", "one"})
_MAX_ARCHIVE_NAMES = 1000


def _path_pattern(path: str) -> str:
    """Регулярка для пути: каждый символ — как есть или как %XX (любой регистр).

    Так ловится и обычный путь, и его вид в file://-ссылке с %-кодированием.
    """
    parts: list[str] = []
    for char in path:
        alternatives = {re.escape(char)}
        for byte in char.encode("utf-8"):
            alternatives.add(re.escape(f"%{byte:02X}"))
        parts.append("(?:" + "|".join(sorted(alternatives, key=len, reverse=True)) + ")")
    return "".join(parts)


@dataclass(frozen=True)
class Anonymizer:
    """Обезличивание строк. ``music_dir`` уже развёрнут (без ``~``)."""

    home: str
    user: str | None
    music_dir: str | None

    def __call__(self, text: str) -> str:
        if not text:
            return text
        result = redact(text)
        result = self._hide_music(result)
        # Ключ локального трека — путь внутри папки музыки: имя файла до конца строки.
        result = _LOCAL_KEY.sub("local:<файл>", result)
        result = self._hide_home(result)
        result = self._hide_user(result)
        return result

    def _hide_music(self, text: str) -> str:
        root = (self.music_dir or "").rstrip("/")
        if not root or root == "/":
            return text
        # Всё, что дальше по пути до конца строки, тоже скрыто: имена файлов
        # могут содержать пробелы и кавычки, поэтому граница не ставится.
        pattern = re.compile(
            r"(?:file://)?" + _path_pattern(root) + rf"(?![{_WORD_CHARS}])" + r"((?:/|%2F)[^\r\n]*)?",
            re.IGNORECASE,
        )
        return pattern.sub(lambda m: MUSIC_MASK + ("/…" if m.group(1) else ""), text)

    def _hide_home(self, text: str) -> str:
        home = (self.home or "").rstrip("/")
        if not home or home == "/":
            return text
        pattern = re.compile(_path_pattern(home) + rf"(?![{_WORD_CHARS}])", re.IGNORECASE)
        return pattern.sub(HOME_MASK, text)

    def _hide_user(self, text: str) -> str:
        user = (self.user or "").strip()
        if len(user) < 3:
            return text  # короткие имена совпали бы с обычными словами
        pattern = re.compile(rf"(?<![{_WORD_CHARS}]){re.escape(user)}(?![{_WORD_CHARS}])", re.IGNORECASE)
        return pattern.sub(USER_MASK, text)


def _scrub(value: Any, anonymize: Callable[[str], str]) -> Any:
    """Пройти по структуре и обезличить все строки."""
    if isinstance(value, str):
        return anonymize(value)
    if isinstance(value, Mapping):
        return {key: _scrub(item, anonymize) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_scrub(item, anonymize) for item in value]
    return value


def settings_summary(settings: Settings) -> dict[str, Any]:
    """Белый список настроек. Новые поля :class:`Settings` сюда сами не попадают."""
    audio_output = settings.audio_output or ""
    if audio_output:
        output_kind: str = classify(audio_output)
    else:
        output_kind = "auto"
    dsp = settings.dsp_profile if settings.dsp_profile in BUILTIN_PROFILES else "свой"
    return {
        "provider": settings.provider,
        "audio_backend": settings.audio_backend,
        "volume": settings.volume,
        "repeat": settings.repeat,
        "shuffle": settings.shuffle,
        "cache_quota_gb": settings.cache_quota_gb,
        "cache_ttl_days": settings.cache_ttl_days,
        "dsp_profile": dsp,
        "custom_profiles": len(settings.custom_profiles),
        "audio_output": output_kind,
        "local_music_dir": bool((settings.local_music_dir or "").strip()),
        "reduced_motion": settings.reduced_motion,
        "autoplay_wave_feedback": settings.autoplay_wave_feedback,
    }


def _provider_of(item: Any) -> str:
    if not isinstance(item, Mapping):
        return "unknown"
    provider = item.get("provider")
    if not isinstance(provider, str):
        provider, _ = Track.split_key(str(item.get("id", "")))
        provider = provider or ""
    return provider if _PROVIDER_NAME.fullmatch(provider) else "unknown"


def queue_summary(payload: Mapping[str, Any] | None) -> dict[str, Any]:
    """Сводка очереди: только числа и провайдеры. Названия и id треков — нет."""
    if not isinstance(payload, Mapping):
        return {"available": False}
    items = payload.get("items")
    if not isinstance(items, list):
        return {"available": False}
    providers: dict[str, int] = {}
    for item in items:
        name = _provider_of(item)
        providers[name] = providers.get(name, 0) + 1
    position = payload.get("position")
    repeat = payload.get("repeat")
    history = payload.get("history")
    return {
        "available": True,
        "tracks": len(items),
        "position": position if isinstance(position, int) and not isinstance(position, bool) else -1,
        "repeat": repeat if repeat in _REPEAT_VALUES else "off",
        "shuffle": bool(payload.get("shuffle", False)),
        "providers": providers,
        "history": len(history) if isinstance(history, list) else 0,
    }


def build_report(
    *,
    version: str,
    provider: Mapping[str, Any],
    settings: Mapping[str, Any],
    queue: Mapping[str, Any],
    checks: Sequence[Mapping[str, Any]],
    notes: Sequence[str],
    anonymize: Callable[[str], str],
    now: datetime,
) -> dict[str, Any]:
    """Собрать ``report.json``-объект; все строки проходят через ``anonymize``."""
    return {
        "format": REPORT_FORMAT,
        "created": now.astimezone(timezone.utc).isoformat(timespec="seconds"),
        "version": anonymize(str(version)),
        "python": platform.python_version(),
        "system": anonymize(f"{platform.system()} {platform.release()}"),
        "provider": _scrub(dict(provider), anonymize),
        "settings": _scrub(dict(settings), anonymize),
        "queue": _scrub(dict(queue), anonymize),
        "doctor": [
            {
                "check": anonymize(str(check.get("check", ""))),
                "ok": bool(check.get("ok", False)),
                "detail": anonymize(str(check.get("detail", ""))),
            }
            for check in checks
        ],
        "notes": [anonymize(str(note)) for note in notes],
    }


def log_files(log_dir: Path) -> list[Path]:
    """Журнал и его ротации (``neurowave.log``, ``.1`` … ``.N``), которые есть на диске."""
    base = Path(log_dir) / LOG_FILE_NAME
    candidates = [base] + [base.with_name(f"{LOG_FILE_NAME}.{index}") for index in range(1, BACKUP_COUNT + 1)]
    return [path for path in candidates if path.is_file()]


def _ensure_private_dir(path: Path) -> None:
    if not path.exists():
        path.mkdir(parents=True, exist_ok=True)
        os.chmod(path, 0o700)


def _free_archive_path(target_dir: Path, stamp: str) -> Path:
    base = f"{ARCHIVE_PREFIX}-{stamp}"
    candidate = target_dir / f"{base}.zip"
    index = 2
    while candidate.exists():
        if index > _MAX_ARCHIVE_NAMES:
            raise OSError("нет свободного имени для архива")
        candidate = target_dir / f"{base}-{index}.zip"
        index += 1
    return candidate


def _readme(created: str, skipped: Iterable[str]) -> str:
    lines = [
        "NeuroWave: отчёт для баг-репорта",
        f"Создан (UTC): {created}",
        "",
        "Что внутри:",
        "- report.json: версия, Python и система, провайдер (без токена),",
        "  обезличенные настройки (только безопасный набор полей), сводка очереди",
        "  (числа и провайдеры, без названий и id треков), результаты проверок doctor.",
        "- logs/: журнал NeuroWave и его ротации, обезличенные построчно.",
        "- README.txt: это описание.",
        "",
        "Что убрано:",
        "- токены и ключи доступа, подписанные ссылки и их параметры;",
        "- имя пользователя системы и домашний каталог (заменён на ~);",
        "- пути и имена локальных музыкальных файлов (папка заменена на <папка музыки>);",
        "- названия треков и артистов, id треков;",
        "- логин и аккаунт;",
        "- идентификаторы аудиоустройств, в том числе MAC-адреса Bluetooth.",
        "",
        "Перед отправкой откройте архив и проверьте его содержимое.",
    ]
    skipped = list(skipped)
    if skipped:
        lines += ["", "Не вложены, потому что их не удалось прочитать: " + ", ".join(skipped)]
    return "\n".join(lines) + "\n"


def _render_archive(
    report: Mapping[str, Any],
    log_paths: Sequence[Path],
    anonymize: Callable[[str], str],
    now: datetime,
) -> bytes:
    skipped: list[str] = []
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("report.json", json.dumps(_scrub(report, anonymize), ensure_ascii=False, indent=2))
        for path in log_paths:
            try:
                raw = Path(path).read_bytes()
            except OSError:
                skipped.append(Path(path).name)
                continue
            text = raw.decode("utf-8", errors="replace")
            masked = "".join(anonymize(line) for line in text.splitlines(keepends=True))
            archive.writestr(f"logs/{Path(path).name}", masked)
        created = now.astimezone(timezone.utc).isoformat(timespec="seconds")
        archive.writestr("README.txt", _readme(created, skipped))
    return buffer.getvalue()


def write_report_archive(
    target_dir: Path,
    report: Mapping[str, Any],
    log_files: Sequence[Path],
    anonymize: Callable[[str], str],
    now: datetime,
) -> Path:
    """Записать zip-архив атомарно (временный файл → ``os.replace``), права 0600.

    Имя ``neurowave-report-YYYYMMDD-HHMMSS.zip`` (UTC); если занято — ``-2``, ``-3``…
    """
    target = Path(target_dir)
    _ensure_private_dir(target)
    stamp = now.astimezone(timezone.utc).strftime("%Y%m%d-%H%M%S")
    payload = _render_archive(report, log_files, anonymize, now)
    archive = _free_archive_path(target, stamp)
    fd, tmp_name = tempfile.mkstemp(dir=target, prefix=".neurowave-report-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp_name, 0o600)
        os.replace(tmp_name, archive)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return archive
