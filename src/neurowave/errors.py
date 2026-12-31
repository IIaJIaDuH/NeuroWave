"""Ошибки ядра NeuroWave.

Все ожидаемые сбои наследуются от :class:`NeuroWaveError`, чтобы UI и CLI
могли показывать понятное сообщение вместо трассировки. Сообщения никогда
не должны содержать токены или заголовки авторизации.
"""

from __future__ import annotations


class NeuroWaveError(Exception):
    """Базовый класс ожидаемых ошибок приложения."""

    #: Вид ошибки для интерфейса: по нему окно выбирает действие, не читая текст.
    kind = "other"


class ConfigError(NeuroWaveError):
    """Некорректная или отсутствующая конфигурация."""


class AuthError(NeuroWaveError):
    """Требуется вход или сохранённый токен недействителен."""

    kind = "auth"


class SubscriptionRequired(NeuroWaveError):
    """Функция недоступна без активной подписки сервиса."""


class CapabilityMissing(NeuroWaveError):
    """У провайдера нет нужной возможности; текст безопасен для показа."""


class ApiError(NeuroWaveError):
    """Сервис вернул ошибку, которую нельзя исправить локально."""

    kind = "service"


class NetworkError(NeuroWaveError):
    """Сеть недоступна или запрос не удался после повторов."""

    kind = "network"


class TrackUnavailable(NeuroWaveError):
    """Трек отсутствует в каталоге или недоступен аккаунту."""

    kind = "unavailable"


class PlayerError(NeuroWaveError):
    """Некорректная команда плеера в текущем состоянии."""

    kind = "player"


class InvalidTransition(PlayerError):
    """Недопустимый переход машины состояний."""


class CacheError(NeuroWaveError):
    """Ошибка дискового кеша."""


def error_kind(error: BaseException | None) -> str:
    """Вид ошибки по типу исключения; чужие исключения — ``other``."""
    return error.kind if isinstance(error, NeuroWaveError) else "other"
