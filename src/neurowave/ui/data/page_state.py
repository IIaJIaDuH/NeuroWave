"""Состояние страницы раздела: загрузка, пусто, готово, ошибка. Без Qt.

Страница показывает ровно одно из состояний :class:`PageStatus`. Текст для
пользователя берётся только из заранее написанных фраз: текст исключения
в :attr:`PageState.message` не попадает никогда, потому что в нём бывают
токены и заголовки авторизации.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any, Generic, Iterable, TypeVar

from neurowave.errors import AuthError, CapabilityMissing, NetworkError, SubscriptionRequired

T = TypeVar("T")

_LOADING_MESSAGE = "Загрузка…"
_DEFAULT_EMPTY_MESSAGE = "Ничего нет"


class PageStatus(str, Enum):
    """Возможные состояния страницы раздела."""

    LOADING = "loading"
    EMPTY = "empty"
    READY = "ready"
    ERROR = "error"
    OFFLINE = "offline"
    UNSUPPORTED = "unsupported"
    AUTH_REQUIRED = "auth_required"


@dataclass(frozen=True)
class PageState(Generic[T]):
    """Неизменяемый снимок состояния страницы.

    ``message`` — уже безопасный для пользователя текст. ``retryable`` говорит,
    нужна ли кнопка «Повторить».
    """

    status: PageStatus
    items: tuple[T, ...] = ()
    message: str = ""
    retryable: bool = False

    @classmethod
    def loading(cls) -> PageState[T]:
        """Данные ещё загружаются."""
        return cls(status=PageStatus.LOADING, message=_LOADING_MESSAGE)

    @classmethod
    def ready(cls, items: Iterable[T], empty_message: str = _DEFAULT_EMPTY_MESSAGE) -> PageState[T]:
        """Данные получены. Пустой набор превращается в состояние EMPTY."""
        values = tuple(items)
        if not values:
            return cls(status=PageStatus.EMPTY, message=empty_message)
        return cls(status=PageStatus.READY, items=values)

    @classmethod
    def unsupported(cls, message: str) -> PageState[T]:
        """Возможности провайдера нет. ``message`` объясняет, почему."""
        return cls(status=PageStatus.UNSUPPORTED, message=message)


def state_from_error(exc: BaseException, action: str) -> PageState[Any]:
    """Сопоставляет исключение с состоянием страницы.

    ``action`` — глагол в неопределённой форме без точки, например
    «загрузить медиатеку». Текст самого исключения в результат не попадает.
    """
    if isinstance(exc, AuthError):
        return PageState(
            status=PageStatus.AUTH_REQUIRED,
            message="Нужно войти в сервис: neurowave login",
            retryable=False,
        )
    if isinstance(exc, NetworkError):
        return PageState(
            status=PageStatus.OFFLINE,
            message=f"Нет сети — не удалось {action}. Повторите позже.",
            retryable=True,
        )
    if isinstance(exc, SubscriptionRequired):
        return PageState(
            status=PageStatus.UNSUPPORTED,
            message="Нужна подписка сервиса",
            retryable=False,
        )
    if isinstance(exc, CapabilityMissing):
        # Текст пишет шлюз каталога (русская фраза без данных сервиса).
        return PageState(
            status=PageStatus.UNSUPPORTED,
            message=str(exc) or "Сервис не поддерживает эту возможность",
            retryable=False,
        )
    # ApiError, прочие NeuroWaveError и любые неожиданные исключения — обычная ошибка с повтором.
    return PageState(status=PageStatus.ERROR, message=f"Не удалось {action}", retryable=True)
