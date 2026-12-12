"""Данные страниц музыкальных разделов: состояния, debounce, шлюз и загрузчик. Без Qt."""

from .catalog import CatalogGateway, LikeAbility
from .debounce import Debouncer
from .loader import Loader, LoadResult
from .page_state import PageState, PageStatus, state_from_error

__all__ = [
    "CatalogGateway",
    "Debouncer",
    "LikeAbility",
    "LoadResult",
    "Loader",
    "PageState",
    "PageStatus",
    "state_from_error",
]
