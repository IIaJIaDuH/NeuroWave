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

from neurowave.config import Settings
from neurowave.errors import NeuroWaveError

#: Ключи настроек, которые можно менять со страницы.
EDITABLE: frozenset[str] = frozenset(
    {
        "reduced_motion",
        "autoplay_wave_feedback",
        "local_music_dir",
        "cache_quota_gb",
        "cache_ttl_days",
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
    if key not in EDITABLE:
        if key in Settings.__dataclass_fields__:
            return False, f"Настройку «{key}» нельзя изменить на этой странице."
        return False, f"Неизвестная настройка «{key}»."

    data = settings.to_dict()
    data[key] = value
    try:
        candidate = Settings.from_dict(data)
    except NeuroWaveError as exc:
        return False, str(exc)
    except (TypeError, ValueError):
        return False, f"Некорректное значение настройки «{key}»."

    # from_dict принимает отрицательные числа, а свойства кеша молча считают их нулём.
    if key == "cache_quota_gb" and candidate.cache_quota_gb < 0:
        return False, "Некорректное значение настройки «cache_quota_gb»: квота не может быть отрицательной."
    if key == "cache_ttl_days" and candidate.cache_ttl_days < 0:
        return False, "Некорректное значение настройки «cache_ttl_days»: срок не может быть отрицательным."
    return True, ""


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
