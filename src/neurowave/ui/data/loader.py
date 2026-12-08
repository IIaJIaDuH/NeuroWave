"""Фоновая загрузка данных страниц. Без Qt.

Блокирующий вызов (сеть, SQLite) выполняется в рабочем потоке, а результат
кладётся в очередь. GUI-поток забирает его из Qt-таймера через :meth:`drain`.
У каждого ключа свой счётчик поколений: ответ на устаревший запрос
отбрасывается, поэтому «ab», пришедший после «abc», не перетрёт новый результат.
"""

from __future__ import annotations

import logging
import queue
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any, Callable, Iterable

from .page_state import PageState, state_from_error

log = logging.getLogger(__name__)

THREAD_PREFIX = "neurowave-ui-load"


@dataclass(frozen=True)
class LoadResult:
    key: str  # «search», «liked», «playlists», «playlist:<id>», «recent»
    generation: int
    state: PageState[Any]


class Loader:
    def __init__(self, max_workers: int = 2) -> None:
        self._executor = ThreadPoolExecutor(
            max_workers=max(1, int(max_workers)), thread_name_prefix=THREAD_PREFIX
        )
        self._results: queue.SimpleQueue[LoadResult] = queue.SimpleQueue()
        self._generations: dict[str, int] = {}
        self._lock = threading.Lock()
        self._closed = False

    def request(
        self,
        key: str,
        fn: Callable[[], Iterable[Any]],
        action: str,
        empty_message: str = "Ничего нет",
    ) -> int:
        """Запустить загрузку; возвращает новое поколение для ``key``."""
        with self._lock:
            generation = self._generations.get(key, 0) + 1
            self._generations[key] = generation
            if self._closed:
                return generation
            try:
                self._executor.submit(self._run, key, generation, fn, action, empty_message)
            except RuntimeError:
                # Пул остановлен между проверкой и запуском: результат не нужен.
                log.debug("загрузка %s отклонена: пул остановлен", key)
        return generation

    def drain(self) -> list[LoadResult]:
        """Результаты, пришедшие с прошлого вызова; устаревшие поколения отброшены."""
        fresh: list[LoadResult] = []
        while True:
            try:
                result = self._results.get_nowait()
            except queue.Empty:
                break
            with self._lock:
                current = self._generations.get(result.key, 0)
                closed = self._closed
            if not closed and result.generation == current:
                fresh.append(result)
        return fresh

    def cancel(self, key: str) -> None:
        """Поднять поколение: результат уже запущенной загрузки будет отброшен."""
        with self._lock:
            self._generations[key] = self._generations.get(key, 0) + 1

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
        self._executor.shutdown(wait=False, cancel_futures=True)

    def _run(
        self,
        key: str,
        generation: int,
        fn: Callable[[], Iterable[Any]],
        action: str,
        empty_message: str,
    ) -> None:
        try:
            state: PageState[Any] = PageState.ready(fn(), empty_message)
        except Exception as exc:
            # Текст исключения в журнал не пишем: в нём бывают токены.
            log.debug("загрузка %s не удалась: %s", key, type(exc).__name__)
            state = state_from_error(exc, action)
        self._results.put(LoadResult(key, generation, state))
