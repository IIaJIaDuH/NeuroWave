"""Состояние окна (размер, позиция, раздел), а не настройки плеера.

Файл ``ui-state.json`` лежит в ``state_dir`` (без него — в ``data_dir``).
Правила безопасности (D-02): чтение никогда не переписывает и не удаляет
файл, даже если он повреждён. Перезапись делает только ``save_preferences``,
а её вызывают явно при закрытии окна.
"""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass, fields, replace
from pathlib import Path
from typing import Any, Callable

from neurowave.config import Paths, atomic_write_json

log = logging.getLogger(__name__)

STATE_FILE_NAME = "ui-state.json"

Screen = tuple[int, int, int, int]  # (x, y, ширина, высота) доступной области экрана

#: Допустимые режимы раздела «Сейчас играет». Чужое значение в файле — ``minimal``.
NOWPLAYING_MODES: tuple[str, ...] = ("minimal", "album", "spectrum", "franky")


@dataclass
class UiPreferences:
    """Что окно помнит между запусками."""

    width: int = 1440
    height: int = 900
    x: int | None = None
    y: int | None = None
    maximized: bool = False
    section: str = "home"
    #: None — решает ширина окна (узкое окно сворачивает панель).
    sidebar_collapsed: bool | None = None
    #: Сворачивать в трей при закрытии окна (действует, только если трей доступен).
    close_to_tray: bool = False
    #: Положение мини-плеера; None — Qt выберет его сам.
    mini_x: int | None = None
    mini_y: int | None = None
    mini_pinned: bool = False
    nowplaying_mode: str = "minimal"
    franky_auto: bool = False
    franky_audio: bool = False
    franky_reduced: bool = False
    #: Спектр и уровни в Sound Lab: включаются вручную, 32 или 64 полосы.
    stage_analyzer: bool = False
    soundlab_analyzer: bool = False
    soundlab_bands: int = 32


def default_path() -> Path:
    """Путь к файлу состояния: ``state_dir/ui-state.json`` или ``data_dir``."""
    paths = Paths.resolve()
    base = paths.state_dir if paths.state_dir is not None else paths.data_dir
    return base / STATE_FILE_NAME


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_optional_int(value: object) -> bool:
    return value is None or _is_int(value)


def _is_bool(value: object) -> bool:
    return isinstance(value, bool)


def _is_optional_bool(value: object) -> bool:
    return value is None or _is_bool(value)


def _is_str(value: object) -> bool:
    return isinstance(value, str)


def _is_nowplaying_mode(value: object) -> bool:
    return isinstance(value, str) and value in NOWPLAYING_MODES


def _is_band_count(value: object) -> bool:
    return _is_int(value) and value in (32, 64)


# Проверка типа для каждого поля UiPreferences. Тест следит, что поля не пропущены.
_CHECKS: dict[str, Callable[[object], bool]] = {
    "width": _is_int,
    "height": _is_int,
    "x": _is_optional_int,
    "y": _is_optional_int,
    "maximized": _is_bool,
    "section": _is_str,
    "sidebar_collapsed": _is_optional_bool,
    "close_to_tray": _is_bool,
    "mini_x": _is_optional_int,
    "mini_y": _is_optional_int,
    "mini_pinned": _is_bool,
    "nowplaying_mode": _is_nowplaying_mode,
    "franky_auto": _is_bool,
    "franky_audio": _is_bool,
    "franky_reduced": _is_bool,
    "stage_analyzer": _is_bool,
    "soundlab_analyzer": _is_bool,
    "soundlab_bands": _is_band_count,
}

_OWN_KEYS = frozenset(f.name for f in fields(UiPreferences))


def load_preferences(path: Path | None = None) -> UiPreferences:
    """Прочитать состояние окна; при любой проблеме — значения по умолчанию.

    Нет файла — значения по умолчанию. Битый JSON или не объект — значения
    по умолчанию для всех полей. Поле неверного типа сбрасывается только само.
    Файл не переписывается и не удаляется ни в одном из этих случаев (D-02).
    В журнал пишется путь и имя поля, но не содержимое файла.
    """
    target = default_path() if path is None else path
    try:
        text = target.read_text(encoding="utf-8")
    except FileNotFoundError:
        return UiPreferences()
    except (OSError, ValueError):
        log.warning("Не удалось прочитать файл состояния окна %s; значения по умолчанию", target)
        return UiPreferences()

    try:
        data = json.loads(text)
    except ValueError:
        log.warning("Файл состояния окна %s повреждён; значения по умолчанию, файл не изменён", target)
        return UiPreferences()
    if not isinstance(data, dict):
        log.warning("Файл состояния окна %s не является объектом; значения по умолчанию", target)
        return UiPreferences()

    values: dict[str, Any] = {}
    for name in _OWN_KEYS:
        if name not in data:
            continue
        value = data[name]
        if _CHECKS[name](value):
            values[name] = value
        else:
            log.warning(
                "Поле «%s» в файле состояния имеет неверный тип или значение; взято значение по умолчанию",
                name,
            )
    return UiPreferences(**values)


def _read_object(target: Path) -> dict[str, Any] | None:
    """Словарь из файла или None, если файла нет или он не читается как объект."""
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def save_preferences(prefs: UiPreferences, path: Path | None = None) -> None:
    """Записать состояние атомарно, права 0o600.

    Неизвестные ключи существующего файла сохраняются (FRONTEND-SPEC, раздел 11).
    Если существующий файл битый, он заменяется новым. Это явное действие
    при закрытии окна, а не тихая починка при чтении: ``load_preferences``
    файл не трогает. Ошибки записи (OSError) пробрасываются вызывающему коду.
    """
    target = default_path() if path is None else path
    existing = _read_object(target)
    if existing is None and target.exists():
        log.warning("Файл состояния окна %s повреждён и заменяется новым", target)
    data: dict[str, Any] = {}
    if existing is not None:
        data.update((key, value) for key, value in existing.items() if key not in _OWN_KEYS)
    data.update(asdict(prefs))
    atomic_write_json(target, data)


def clamp_geometry(
    prefs: UiPreferences,
    screens: list[Screen],
    min_size: tuple[int, int] = (900, 600),
) -> UiPreferences:
    """Вернуть копию состояния, которое помещается на доступных экранах.

    Размер не меньше ``min_size`` и не больше самого большого экрана. Если
    минимум и экран конфликтуют, побеждает минимум: Qt всё равно не даст окну
    меньше своего minimumSize. Если центр окна не попадает ни на один экран,
    позиция сбрасывается в ``x = y = None``. Пустой список экранов: размер
    поднимается до минимума, позиция не меняется.
    """
    min_w, min_h = min_size
    if not screens:
        return replace(prefs, width=max(prefs.width, min_w), height=max(prefs.height, min_h))

    _, _, max_w, max_h = max(screens, key=lambda screen: screen[2] * screen[3])
    width = max(min_w, min(prefs.width, max_w))
    height = max(min_h, min(prefs.height, max_h))

    x, y = prefs.x, prefs.y
    if x is not None and y is not None:
        centre_x = x + width // 2
        centre_y = y + height // 2
        on_screen = any(
            sx <= centre_x < sx + sw and sy <= centre_y < sy + sh for sx, sy, sw, sh in screens
        )
        if not on_screen:
            x, y = None, None
    return replace(prefs, width=width, height=height, x=x, y=y)
