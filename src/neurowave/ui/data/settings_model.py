"""Модель страницы настроек: проверка изменений, диагностика и обезличивание отчёта. Без Qt и IO.

Функции принимают уже готовые объекты (``Settings``, проверки с атрибутами
``name``/``ok``/``detail``) и возвращают строки или таблицы. Сами проверки
окружения здесь не запускаются: их собирает загрузчик страницы.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from neurowave.config import MAX_CACHE_QUOTA_GB, MAX_CACHE_TTL_DAYS, Settings
from neurowave.errors import ConfigError, NeuroWaveError

#: Ключи настроек, которые можно менять со страницы.
EDITABLE: frozenset[str] = frozenset(
    {
        "reduced_motion",
        "autoplay_wave_feedback",
        "local_music_dir",
        "cache_quota_gb",
        "cache_ttl_days",
        "pause_on_output_loss",
    }
)

_MASK = "•••"

# Строки вида длинных токенов: не меньше 24 символов из ASCII-алфавита,
# цифр и «_-.». Начало не должно идти сразу после символа пути, чтобы
# сегменты путей вроде «~/.local/share/…» не маскировались.
_LONG_TOKEN = re.compile(r"(?<![A-Za-z0-9_./~-])[A-Za-z0-9_.-]{24,}")
_AUTHORIZATION = re.compile(
    r"(?i)(authorization\s*:\s*)(?:(?:bearer|oauth|token|basic)\s+)?\S+",
)
_KEY_VALUE = re.compile(
    r"(?i)([\w-]*(?:token|secret|password|passwd|api[_-]?key)\s*[=:]\s*)\S+",
)
_SCHEME = re.compile(r"(?i)\b(oauth|bearer)\s+\S+")


@dataclass(frozen=True)
class DiagRow:
    """Строка таблицы диагностики: уже обезличенная."""

    name: str
    ok: bool
    detail: str


def validate_change(settings: Settings, key: str, value: Any) -> tuple[bool, str]:
    """Проверить изменение настройки, не трогая ``settings``.

    Возвращает ``(True, "")`` или ``(False, сообщение)``. Значение проверяется
    тем же ``Settings.from_dict``, что и при загрузке файла, но на копии.
    Отрицательные квота и срок отклоняются явно: ``from_dict`` молча
    приводит их к нулю, а пользователь должен увидеть ошибку.
    """
    name = label(key)
    if key not in EDITABLE:
        if key in Settings.__dataclass_fields__:
            return False, f"Настройку «{name}» нельзя изменить на этой странице."
        return False, f"Неизвестная настройка «{name}»."

    # Верхняя граница — до from_dict: он приводит большие значения к границе
    # молча, а пользователь должен увидеть, что его значение не принято.
    upper = {
        "cache_quota_gb": (MAX_CACHE_QUOTA_GB, "гигабайт"),
        "cache_ttl_days": (MAX_CACHE_TTL_DAYS, "дней"),
    }
    if key in upper and isinstance(value, (int, float)) and not isinstance(value, bool):
        limit, unit = upper[key]
        if value > limit:
            return False, f"Некорректное значение: «{label(key)}» не может быть больше {int(limit)} {unit}."

    data = settings.to_dict()
    data[key] = value
    try:
        candidate = Settings.from_dict(data)
    except (NeuroWaveError, TypeError, ValueError):
        # Текст ядра называет внутренний ключ; пользователю — подпись поля.
        return False, f"Некорректное значение: «{name}»."

    # from_dict принимает отрицательные числа, а свойства кеша молча считают их нулём.
    if key == "cache_quota_gb" and candidate.cache_quota_gb < 0:
        return False, f"Некорректное значение: «{name}» не может быть отрицательной."
    if key == "cache_ttl_days" and candidate.cache_ttl_days < 0:
        return False, f"Некорректное значение: «{name}» не может быть отрицательным."
    return True, ""


#: Подписи полей для сообщений: внутренние ключи пользователю не показываем.
LABELS = {
    "reduced_motion": "Меньше анимации",
    "autoplay_wave_feedback": "Отзывы волне",
    "local_music_dir": "Папка локальной музыки",
    "cache_quota_gb": "Квота кеша",
    "cache_ttl_days": "Срок хранения кеша",
    "pause_on_output_loss": "Пауза при отключении выхода",
}


def label(key: str) -> str:
    """Подпись настройки для пользователя; без подписи — «эта настройка»."""
    return LABELS.get(key, "эта настройка")


def save_error_text(exc: BaseException, home: str | None = None) -> str:
    """Безопасный текст ошибки записи настроек для страницы.

    Тексты ``ConfigError`` пишет само ядро (без путей и содержимого файла);
    о любом другом исключении (``OSError`` с путём, неожиданный сбой) говорим
    только общей фразой: его текст не показывается.
    """
    if isinstance(exc, ConfigError):
        return sanitize(str(exc), home)
    return "Не удалось записать файл настроек."


def doctor_rows(checks: Iterable[Any], home: str | None = None) -> list[DiagRow]:
    """Превратить проверки ``collect_doctor`` в обезличенные строки таблицы."""
    rows: list[DiagRow] = []
    for check in checks:
        rows.append(
            DiagRow(
                name=sanitize(str(check.name), home),
                ok=bool(check.ok),
                detail=sanitize(str(check.detail), home),
            )
        )
    return rows


def sanitize(text: str, home: str | None = None) -> str:
    """Обезличить текст для отчёта и таблицы диагностики.

    * домашний каталог заменяется на «~» (в любом месте строки);
    * значения после ``token=``, ``password=``, ``api_key=`` и т. п. маскируются;
    * ``Authorization: …``, ``OAuth …``, ``Bearer …`` маскируются целиком;
    * длинные токенподобные строки (от 24 символов) маскируются.

    Обычный текст, короткие слова и пути с «~» не меняются.
    """
    if home is None:
        home = os.path.expanduser("~")
    home = home.rstrip("/")
    result = text
    if home and home != "~":
        result = re.sub(re.escape(home) + r"(?=/|$|[^A-Za-z0-9_.-])", "~", result)
    result = _AUTHORIZATION.sub(lambda m: m.group(1) + _MASK, result)
    result = _KEY_VALUE.sub(lambda m: m.group(1) + _MASK, result)
    result = _SCHEME.sub(lambda m: m.group(1) + " " + _MASK, result)
    result = _LONG_TOKEN.sub(_MASK, result)
    return result


def diagnostic_report(rows: Sequence[DiagRow], version: str) -> str:
    """Текстовый отчёт диагностики: заголовок с версией и строка на проверку."""
    lines = [sanitize(f"NeuroWave {version}")]
    for row in rows:
        mark = "OK" if row.ok else "!!"
        line = f"[{mark}] {sanitize(row.name)}"
        detail = sanitize(row.detail)
        if detail:
            line += f" — {detail}"
        lines.append(line)
    return "\n".join(lines)
