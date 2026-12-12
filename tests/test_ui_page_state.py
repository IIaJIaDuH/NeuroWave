"""Состояния страниц и сопоставление ошибок. Без Qt и без сети."""

from __future__ import annotations

import dataclasses
from collections.abc import Callable

import pytest

from neurowave.errors import (
    ApiError,
    AuthError,
    CapabilityMissing,
    NetworkError,
    NeuroWaveError,
    SubscriptionRequired,
)
from neurowave.ui.data import PageState, PageStatus, state_from_error

SECRET_TEXT = "Bearer SECRET access_token=SECRET-TOKEN"


def test_page_status_values_are_stable() -> None:
    assert {s.value for s in PageStatus} == {
        "loading",
        "empty",
        "ready",
        "error",
        "offline",
        "unsupported",
        "auth_required",
    }


def test_loading_state() -> None:
    state: PageState[int] = PageState.loading()
    assert state.status is PageStatus.LOADING
    assert state.items == ()
    assert state.message == "Загрузка…"
    assert state.retryable is False


def test_ready_with_items_keeps_them_as_tuple() -> None:
    state = PageState.ready(x for x in ("a", "b"))
    assert state.status is PageStatus.READY
    assert state.items == ("a", "b")
    assert state.message == ""


def test_ready_with_empty_iterable_becomes_empty() -> None:
    state: PageState[str] = PageState.ready([])
    assert state.status is PageStatus.EMPTY
    assert state.items == ()
    assert state.message == "Ничего нет"


def test_ready_empty_uses_custom_message() -> None:
    state: PageState[str] = PageState.ready(iter(()), empty_message="Здесь появятся треки")
    assert state.status is PageStatus.EMPTY
    assert state.message == "Здесь появятся треки"


def test_unsupported_state() -> None:
    state: PageState[int] = PageState.unsupported("Волна недоступна у этого сервиса")
    assert state.status is PageStatus.UNSUPPORTED
    assert state.message == "Волна недоступна у этого сервиса"
    assert state.items == ()
    assert state.retryable is False


def test_page_state_is_frozen() -> None:
    state: PageState[int] = PageState.loading()
    with pytest.raises(dataclasses.FrozenInstanceError):
        state.status = PageStatus.READY  # type: ignore[misc]


@pytest.mark.parametrize(
    ("exc", "status", "message", "retryable"),
    [
        (AuthError("нет токена"), PageStatus.AUTH_REQUIRED, "Нужно войти в сервис: neurowave login", False),
        (
            NetworkError("connection reset"),
            PageStatus.OFFLINE,
            "Нет сети — не удалось загрузить медиатеку. Повторите позже.",
            True,
        ),
        (SubscriptionRequired("нужна подписка"), PageStatus.UNSUPPORTED, "Нужна подписка сервиса", False),
        (ApiError("HTTP 500"), PageStatus.ERROR, "Не удалось загрузить медиатеку", True),
        (NeuroWaveError("что-то внутри"), PageStatus.ERROR, "Не удалось загрузить медиатеку", True),
        (ValueError("неожиданно"), PageStatus.ERROR, "Не удалось загрузить медиатеку", True),
    ],
)
def test_state_from_error_maps_each_error(
    exc: BaseException, status: PageStatus, message: str, retryable: bool
) -> None:
    state = state_from_error(exc, "загрузить медиатеку")
    assert state.status is status
    assert state.message == message
    assert state.retryable is retryable
    assert state.items == ()


def test_state_from_error_auth_message_has_no_action_placeholder() -> None:
    state = state_from_error(AuthError("x"), "поиск")
    assert "поиск" not in state.message


_ERROR_FACTORIES: list[Callable[[str], BaseException]] = [
    AuthError,
    NetworkError,
    SubscriptionRequired,
    ApiError,
    NeuroWaveError,
    ValueError,
    RuntimeError,
]


@pytest.mark.parametrize("factory", _ERROR_FACTORIES)
def test_exception_text_never_reaches_message(factory: Callable[[str], BaseException]) -> None:
    state = state_from_error(factory(SECRET_TEXT), "поиск")
    assert "SECRET" not in state.message
    assert "Bearer" not in state.message
    assert "access_token" not in state.message
    assert state.message != ""


def test_secret_in_exception_is_not_in_any_field() -> None:
    state = state_from_error(ApiError(SECRET_TEXT), "поиск")
    rendered = repr(state)
    assert "SECRET" not in rendered
    assert "Bearer" not in rendered


def test_action_is_used_verbatim_in_error_message() -> None:
    state = state_from_error(ApiError("x"), "загрузить плейлисты")
    assert state.message == "Не удалось загрузить плейлисты"


def test_capability_missing_is_unsupported_with_own_message() -> None:
    state = state_from_error(CapabilityMissing("Сервис не отдаёт медиатеку"), "загрузить медиатеку")
    assert state.status is PageStatus.UNSUPPORTED
    assert state.message == "Сервис не отдаёт медиатеку"
    assert state.retryable is False
