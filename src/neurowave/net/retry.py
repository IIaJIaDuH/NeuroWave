"""Единая политика повторов: попытки, экспоненциальная пауза, общий лимит."""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Callable, Mapping, Protocol

TRANSIENT_STATUSES = frozenset({429, *range(500, 600)})


def is_transient_status(status: int) -> bool:
    """429 и 5xx стоит повторить; остальные статусы — окончательный ответ."""
    return int(status) in TRANSIENT_STATUSES


class _Uniform(Protocol):
    def uniform(self, a: float, b: float) -> float: ...


def parse_retry_after(headers: Mapping[str, str]) -> float | None:
    """``Retry-After`` в секундах; HTTP-date и отрицательные значения → ``None``."""
    value = None
    for key, item in headers.items():
        if key.lower() == "retry-after":
            value = item
            break
    if value is None:
        return None
    try:
        seconds = float(str(value).strip())
    except ValueError:
        return None
    if seconds != seconds or seconds < 0 or seconds == float("inf"):
        return None
    return seconds


@dataclass(frozen=True)
class RetryPolicy:
    retries: int = 3
    backoff: float = 0.5
    max_total_wait: float = 4.0
    jitter: float = 0.2

    def budget(
        self,
        sleep: Callable[[float], None],
        rng: _Uniform | None = None,
    ) -> RetryBudget:
        return RetryBudget(self, sleep, rng or random.Random())


class RetryBudget:
    """Счётчик одного запроса: сколько уже ждали."""

    def __init__(self, policy: RetryPolicy, sleep: Callable[[float], None], rng: _Uniform):
        self._policy = policy
        self._sleep = sleep
        self._rng = rng
        self.waited = 0.0

    def wait(self, attempt: int, retry_after: float | None = None) -> bool:
        """Подождать перед попыткой ``attempt + 1``.

        ``False`` — повторять нельзя (попытки кончились или пауза не влезает
        в общий лимит); тогда не спит.
        """
        policy = self._policy
        if attempt >= policy.retries:
            return False
        if retry_after is not None:
            delay = max(0.0, float(retry_after))
        else:
            delay = min(policy.backoff * (2 ** (attempt - 1)), policy.max_total_wait)
            delay += self._rng.uniform(0.0, delay * policy.jitter)
        if self.waited + delay > policy.max_total_wait:
            return False
        self.waited += delay
        self._sleep(delay)
        return True
