"""Формат времени окна. Без Qt, чтобы импортироваться без PySide6."""

from __future__ import annotations


def mmss(milliseconds: int | None) -> str:
    """Время в ``м:сс``; неизвестная длительность — ``--:--``.

    Маркер совпадает с :func:`neurowave.domain.format_duration`.
    """
    if milliseconds is None:
        return "--:--"
    seconds = max(0, int(milliseconds) // 1000)
    return f"{seconds // 60}:{seconds % 60:02d}"
