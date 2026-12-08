"""Общее для музыкальных страниц (UI-02 C2)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Protocol

from ..data.loader import LoadResult
from ..viewmodel import UiState

Guarded = Callable[[str, Callable[[], Any]], None]

NO_CATALOG = "Каталог недоступен в этом режиме"


class MusicPage(Protocol):
    """Что окно ждёт от страницы: раздать снимок, принять результат загрузки, показаться."""

    widget: Any

    def update_state(self, snap: UiState) -> None: ...

    def handles(self, key: str) -> bool: ...

    def apply(self, result: LoadResult) -> None: ...

    def on_show(self) -> None: ...
