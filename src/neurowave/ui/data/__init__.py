"""Данные страниц музыкальных разделов: состояния и debounce. Без Qt."""

from .debounce import Debouncer
from .page_state import PageState, PageStatus, state_from_error

__all__ = [
    "Debouncer",
    "PageState",
    "PageStatus",
    "state_from_error",
]
