"""Общая сетевая основа клиентов: политика повторов и HTTP-транспорт.

Только стандартная библиотека. Клиенты провайдеров строят из этого свои
повторы и не дублируют ни цикл ожидания, ни ``UrllibTransport``.
"""

from .http import HttpResponse, UrllibTransport
from .retry import (
    TRANSIENT_STATUSES,
    RetryBudget,
    RetryPolicy,
    is_transient_status,
    parse_retry_after,
)

__all__ = [
    "HttpResponse",
    "UrllibTransport",
    "TRANSIENT_STATUSES",
    "RetryBudget",
    "RetryPolicy",
    "is_transient_status",
    "parse_retry_after",
]
