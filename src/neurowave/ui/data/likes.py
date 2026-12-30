"""Модель лайков окна (UI-02c): подтверждённые значения и операции в полёте.

Модуль чистый: без Qt, без потоков и без ввода-вывода. Сеть вызывает только
загрузчик, а результат передаётся сюда через :meth:`LikeBook.confirm` и
:meth:`LikeBook.fail`. Интерфейс показывает «лайк поставлен» только после
ответа сервиса ``True``. Тексты ошибок для ``False`` совпадают с CLI.

Объект :class:`LikeBook` меняется только в GUI-потоке. Ключ трека —
:attr:`neurowave.domain.Track.key` (``provider:id``), поэтому одинаковые
числовые id у разных провайдеров не смешиваются.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from enum import Enum

from neurowave.domain import Track

# Тексты для ответа сервиса ``False``. Совпадают с ``cli_commands/catalog.py``,
# проверка — в tests/test_ui_likes_model.py.
LIKE_NOT_CONFIRMED = "Сервис не подтвердил лайк."
UNLIKE_NOT_CONFIRMED = "Сервис не подтвердил удаление лайка."

_OPS: frozenset[str] = frozenset({"like", "unlike"})


class LikeStatus(str, Enum):
    """Состояние лайка трека в окне."""

    UNKNOWN = "unknown"
    LIKED = "liked"
    NOT_LIKED = "not_liked"
    PENDING = "pending"
    FAILED = "failed"


@dataclass(frozen=True)
class LikeView:
    """Снимок состояния трека для виджетов.

    ``liked`` — последнее подтверждённое значение (``None``, если неизвестно).
    ``pending`` — ``"like"`` или ``"unlike"`` во время операции.
    ``retry`` — операция, которую можно повторить после ошибки.
    """

    status: LikeStatus
    liked: bool | None
    pending: str | None
    message: str = ""
    retry: str | None = None


class LikeBook:
    """Подтверждённые лайки и операции в полёте. Только GUI-поток, без IO."""

    def __init__(self) -> None:
        self._liked: dict[str, bool] = {}
        self._pending: dict[str, str] = {}
        self._failed: dict[str, tuple[str, str]] = {}  # key -> (message, op)
        self._revoked: set[str] = set()  # лайк снят отметкой «Не нравится»
        self._version = 0

    @property
    def version(self) -> int:
        """Растёт при каждом изменении состояния (для перерисовки)."""
        return self._version

    def seed(self, tracks: Iterable[Track]) -> None:
        """Учесть ``Track.liked`` из ответа сервиса.

        ``True`` ставит LIKED. ``False`` ничего не меняет: это значение поля
        по умолчанию, а не подтверждение сервиса (поиск и плейлисты флаг не
        заполняют). PENDING и FAILED не трогаются.
        """
        for track in tracks:
            key = track.key
            if key in self._pending or key in self._failed or key in self._revoked:
                continue
            if track.liked:
                self._set_liked(key, True)

    def seed_liked_list(self, tracks: Iterable[Track]) -> None:
        """Полный список медиатеки: перечисленные треки становятся LIKED."""
        for track in tracks:
            key = track.key
            if key in self._pending or key in self._failed:
                continue
            self._revoked.discard(key)
            self._set_liked(key, True)

    def revoke(self, track: Track) -> None:
        """Сервис сам снял лайк: старые ответы с ``liked=True`` его не возвращают."""
        key = track.key
        self._revoked.add(key)
        self._failed.pop(key, None)
        self._liked[key] = False
        self._bump()

    def view(self, track: Track) -> LikeView:
        """Состояние трека для отображения."""
        key = track.key
        known = self._liked.get(key)
        if key in self._pending:
            return LikeView(LikeStatus.PENDING, known, self._pending[key])
        if key in self._failed:
            message, op = self._failed[key]
            return LikeView(LikeStatus.FAILED, known, None, message, op)
        if known is None:
            return LikeView(LikeStatus.UNKNOWN, None, None)
        status = LikeStatus.LIKED if known else LikeStatus.NOT_LIKED
        return LikeView(status, known, None)

    def begin(self, track: Track, op: str) -> bool:
        """Отметить операцию в полёте. ``False``, если по треку уже PENDING.

        Во время FAILED операция разрешена (повтор).
        """
        if op not in _OPS:
            raise ValueError(f"Неизвестная операция лайка: {op!r}")
        key = track.key
        if key in self._pending:
            return False
        self._pending[key] = op
        self._failed.pop(key, None)
        self._bump()
        return True

    def confirm(self, key: str, op: str, ok: bool) -> None:
        """Ответ сервиса на операцию ``op`` по треку ``key``.

        Игнорируется, если по ключу нет PENDING с той же операцией.
        ``ok=True`` ставит LIKED (для like) или NOT_LIKED (для unlike).
        ``ok=False`` даёт FAILED с текстом CLI, прежнее значение сохраняется.
        """
        if self._pending.get(key) != op:
            return
        del self._pending[key]
        if ok:
            self._revoked.discard(key)
            self._liked[key] = op == "like"
            self._failed.pop(key, None)
        else:
            text = LIKE_NOT_CONFIRMED if op == "like" else UNLIKE_NOT_CONFIRMED
            self._failed[key] = (text, op)
        self._bump()

    def fail(self, key: str, op: str, message: str) -> None:
        """Исключение при операции ``op``: FAILED с текстом ``message``.

        Игнорируется, если по ключу нет PENDING с той же операцией. Текст
        должен уже быть безопасным (из ``state_from_error``).
        """
        if self._pending.get(key) != op:
            return
        del self._pending[key]
        self._failed[key] = (message, op)
        self._bump()

    def _set_liked(self, key: str, value: bool) -> None:
        if self._liked.get(key) == value:
            return
        self._liked[key] = value
        self._bump()

    def _bump(self) -> None:
        self._version += 1


__all__ = [
    "LIKE_NOT_CONFIRMED",
    "UNLIKE_NOT_CONFIRMED",
    "LikeBook",
    "LikeStatus",
    "LikeView",
]
