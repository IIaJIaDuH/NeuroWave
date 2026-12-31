"""Контроллер лайков окна (UI-02c): клик → загрузчик → модель → перерисовка. Без Qt.

Сеть вызывает только загрузчик: ``catalog.like``/``catalog.unlike`` стоят в
лямбдах ``loader.request``. Ответ приходит в :meth:`apply` из общей раздачи
``drain`` в GUI-потоке и попадает в :class:`~neurowave.ui.data.likes.LikeBook`.
Успех показывается только после ``True``. Текст исключения сюда не попадает:
ошибки превращаются в заранее написанные фразы ``state_from_error``.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from neurowave.domain import Track

from .catalog import LikeAbility
from .likes import LikeBook, LikeStatus, LikeView
from .loader import Loader, LoadResult
from .page_state import PageStatus

if TYPE_CHECKING:
    from .catalog import CatalogGateway

log = logging.getLogger(__name__)

CAPS_KEY = "caps"
LIKE_PREFIX = "like:"
SECTION_LIBRARY = "library"
SECTION_FAVORITES = "favorites"
CHECKING_TEXT = "Проверяем возможности сервиса…"
PENDING_TEXT = "Отправляем…"
NO_CATALOG_TEXT = "Каталог недоступен в этом режиме"
LIKE_TITLE = "В избранное"
UNLIKE_TITLE = "Убрать из избранного"
_ACTIONS = {"like": "поставить лайк", "unlike": "убрать лайк"}


class LikeController:
    """Лайки треков окна. Только GUI-поток; блокирующее делает ``loader``."""

    def __init__(
        self,
        book: LikeBook,
        catalog: CatalogGateway | None,
        loader: Loader,
        confirm: Callable[[Track], bool],
    ) -> None:
        self._book = book
        self._catalog = catalog
        self._loader = loader
        self._confirm = confirm
        self._ability: LikeAbility | None = None
        self._caps_message = CHECKING_TEXT if catalog is not None else NO_CATALOG_TEXT
        self._inflight: dict[str, tuple[str, Track]] = {}
        self._stale: set[str] = set()
        self._callbacks: list[Callable[[], None]] = []
        self.last_error = ""

    # --- возможности ----------------------------------------------------
    def start(self) -> None:
        """Запросить возможности сервиса (в загрузчике, ключ ``caps``)."""
        catalog = self._catalog
        if catalog is None:
            self._caps_message = NO_CATALOG_TEXT
            return
        self._caps_message = CHECKING_TEXT
        self._loader.request(CAPS_KEY, lambda: [catalog.like_ability()], "проверить возможности сервиса")

    def can_like(self, track: Track) -> tuple[bool, str]:
        """Можно ли сейчас отправить лайк/unlike по треку; причина — для подсказки."""
        ability = self._ability
        if ability is None:
            return False, self._caps_message
        if not ability.library:
            return False, ability.reason or "Сервис не поддерживает избранное"
        if track.provider and ability.provider and track.provider != ability.provider:
            return False, f"Лайк доступен только для треков сервиса «{ability.provider}»"
        if self._book.view(track).status is LikeStatus.PENDING:
            return False, PENDING_TEXT
        return True, ""

    # --- состояние ------------------------------------------------------
    @property
    def book(self) -> LikeBook:
        return self._book

    def view(self, track: Track) -> LikeView:
        return self._book.view(track)

    def next_op(self, track: Track) -> str:
        """Какую операцию выполнит клик: повтор после ошибки, иначе по подтверждённому значению."""
        view = self._book.view(track)
        if view.status is LikeStatus.PENDING and view.pending:
            return view.pending
        if view.status is LikeStatus.FAILED and view.retry:
            return view.retry
        return "unlike" if view.liked else "like"

    def seed(self, tracks: list[Track] | tuple[Track, ...]) -> None:
        """Учесть ``Track.liked`` из ответов сервиса (перерисовка только при изменении)."""
        before = self._book.version
        self._book.seed(tracks)
        if self._book.version != before:
            self._notify()

    def seed_liked_list(self, tracks: list[Track] | tuple[Track, ...]) -> None:
        """Полный список медиатеки: эти треки подтверждены как понравившиеся."""
        before = self._book.version
        self._book.seed_liked_list(tracks)
        if self._book.version != before:
            self._notify()

    def revoke(self, track: Track) -> None:
        """Лайк снят другим действием («Не нравится»): показать это и перечитать избранное."""
        self._book.revoke(track)
        self._stale.update((SECTION_LIBRARY, SECTION_FAVORITES))
        self._notify()

    # --- действие -------------------------------------------------------
    def toggle(self, track: Track) -> None:
        """Один клик: ровно один запрос. ``unlike`` — только после подтверждения диалога."""
        if not self.can_like(track)[0]:
            return
        catalog = self._catalog
        if catalog is None:
            return
        op = self.next_op(track)
        if op == "unlike" and not self._confirm(track):
            return
        if not self._book.begin(track, op):
            return
        key = track.key
        self._inflight[key] = (op, track)
        self._notify()
        action = _ACTIONS[op]
        if op == "like":
            self._loader.request(LIKE_PREFIX + key, lambda: [catalog.like(track)], action)
        else:
            self._loader.request(LIKE_PREFIX + key, lambda: [catalog.unlike(track)], action)

    # --- раздача результатов загрузчика ----------------------------------
    def handles(self, key: str) -> bool:
        return key == CAPS_KEY or key.startswith(LIKE_PREFIX)

    def apply(self, result: LoadResult) -> None:
        if result.key == CAPS_KEY:
            self._apply_caps(result)
            return
        key = result.key[len(LIKE_PREFIX) :]
        sent = self._inflight.pop(key, None)
        if sent is None:
            return  # ответ на то, чего мы не отправляли (или уже обработанный)
        op, track = sent
        state = result.state
        if state.status is PageStatus.READY and state.items:
            ok = bool(state.items[0])
            self._book.confirm(key, op, ok)
            if ok:
                self.last_error = ""
                self._stale.update((SECTION_LIBRARY, SECTION_FAVORITES))
            else:
                self.last_error = self._book.view(track).message
        else:
            message = state.message or f"Не удалось {_ACTIONS[op]}"
            self._book.fail(key, op, message)
            self.last_error = message
        self._notify()

    def _apply_caps(self, result: LoadResult) -> None:
        state = result.state
        if state.status is PageStatus.READY and state.items:
            self._ability = state.items[0]
        else:
            self._ability = None
            self._caps_message = state.message or "Не удалось проверить возможности сервиса"
        self._notify()

    # --- устаревшие разделы ------------------------------------------------
    @property
    def stale(self) -> frozenset[str]:
        """Разделы, которые надо перезагрузить при следующем показе."""
        return frozenset(self._stale)

    def is_stale(self, section: str) -> bool:
        return section in self._stale

    def clear_stale(self, section: str) -> None:
        self._stale.discard(section)

    # --- подписки ---------------------------------------------------------
    def on_change(self, callback: Callable[[], None]) -> Callable[[], None]:
        """Подписаться на изменения; возвращает функцию отписки."""
        self._callbacks.append(callback)

        def unsubscribe() -> None:
            if callback in self._callbacks:
                self._callbacks.remove(callback)

        return unsubscribe

    def _notify(self) -> None:
        for callback in list(self._callbacks):
            try:
                callback()
            except RuntimeError:
                # Виджет уже удалён Qt: подписка больше не нужна. Текст не пишем.
                log.debug("подписка на лайки снята: виджет удалён")
                if callback in self._callbacks:
                    self._callbacks.remove(callback)


__all__: list[Any] = [
    "CAPS_KEY",
    "CHECKING_TEXT",
    "LIKE_PREFIX",
    "LIKE_TITLE",
    "NO_CATALOG_TEXT",
    "PENDING_TEXT",
    "SECTION_FAVORITES",
    "SECTION_LIBRARY",
    "UNLIKE_TITLE",
    "LikeController",
]
