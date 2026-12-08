"""Политика оболочки окна: закрытие в трей, подпись трея, метка кнопки, скрытие управления.

Чистые функции и простое состояние без Qt и без ввода-вывода (UI-05, часть A).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from ..viewmodel import UiState

CloseAction = Literal["hide", "quit"]

_ELLIPSIS = "…"
#: Название, которое ``PlayerViewModel`` ставит в ``UiState`` без трека.
_NO_TRACK_TITLE = "NeuroWave"


def close_action(close_to_tray: bool, tray_available: bool, quitting: bool) -> CloseAction:
    """Что делать при закрытии окна.

    Прятать можно только если пользователь включил close-to-tray, трей есть и
    выход не запрошен явно (пункт «Выход» в трее). Без трея закрытие всегда
    означает выход: иначе процесс остался бы без окна и без значка.
    """
    if close_to_tray and tray_available and not quitting:
        return "hide"
    return "quit"


def tray_tooltip(state: UiState, app_title: str = "NeuroWave", limit: int = 120) -> str:
    """Подсказка значка трея: «NeuroWave — Исполнитель — Название».

    Переводы строк и повторные пробелы схлопываются. Если текст длиннее
    ``limit`` символов (не байтов), он обрезается и заканчивается на «…».
    Без трека (``state.track is None``, подпись пуста, а название пустое или
    равно значению по умолчанию из ``UiState``) возвращается ``app_title``.
    """
    if limit < 1:
        raise ValueError("limit должен быть не меньше 1")

    title = " ".join(state.title.split())
    subtitle = " ".join(state.subtitle.split())
    if state.track is None and not subtitle and title in ("", _NO_TRACK_TITLE, app_title):
        return _fit(app_title, limit)

    parts = [app_title]
    if subtitle:
        parts.append(subtitle)
    if title:
        parts.append(title)
    return _fit(" — ".join(parts), limit)


def _fit(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    if limit == 1:
        return _ELLIPSIS
    return text[: limit - 1].rstrip() + _ELLIPSIS


def play_label(state: UiState) -> str:
    """Подпись кнопки «Играть / Пауза»: «Пауза», пока трек играет."""
    return "Пауза" if state.is_playing else "Играть"


@dataclass
class IdleHider:
    """Прячет элементы управления, если давно не было активности.

    Время передаёт вызывающий код (монотонные миллисекунды), поэтому класс
    детерминирован и проверяется без реального ожидания. ``poke`` — движение
    мыши или нажатие клавиши. До первого ``poke`` управление видно.
    """

    delay_ms: int = 3000
    _last_ms: int | None = field(default=None, init=False, repr=False)

    def __post_init__(self) -> None:
        if self.delay_ms < 0:
            raise ValueError("delay_ms не может быть отрицательным")

    def poke(self, now_ms: int) -> None:
        """Зафиксировать активность в момент ``now_ms``."""
        self._last_ms = now_ms

    def visible(self, now_ms: int) -> bool:
        """Видно ли управление в момент ``now_ms``."""
        if self._last_ms is None:
            return True
        return now_ms - self._last_ms < self.delay_ms
