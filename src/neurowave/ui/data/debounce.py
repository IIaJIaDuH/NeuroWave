"""Debounce для строки поиска: выдаёт последнее значение после паузы. Без Qt.

Часы передаются извне, чтобы тесты могли двигать время без ``sleep``.
"""

from __future__ import annotations

import time
from typing import Callable


class Debouncer:
    """Пропускает последнее значение после паузы ``delay`` секунд.

    Правила:

    * значение нормализуется через ``strip()``;
    * каждый ``push`` запоминает значение и сбрасывает таймер;
    * пустая строка выдаётся так же, как любая другая (страница по ней очищает результаты);
    * значение, совпадающее с последним выданным, второй раз не выдаётся.
    """

    def __init__(self, delay: float = 0.3, clock: Callable[[], float] = time.monotonic) -> None:
        self._delay = delay
        self._clock = clock
        self._pending: str | None = None
        self._pending_at = 0.0
        self._last_emitted: str | None = None

    def push(self, value: str) -> None:
        """Запоминает значение и время его получения."""
        self._pending = value.strip()
        self._pending_at = self._clock()

    def due(self) -> str | None:
        """Значение, если пауза прошла и оно ещё не выдано; иначе ``None``."""
        if self._pending is None:
            return None
        if self._clock() - self._pending_at < self._delay:
            return None
        value = self._pending
        self._pending = None
        if value == self._last_emitted:
            return None
        self._last_emitted = value
        return value

    def cancel(self) -> None:
        """Отбрасывает ожидающее значение. Последнее выданное помнится."""
        self._pending = None
