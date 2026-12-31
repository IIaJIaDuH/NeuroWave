"""Что показывать в полосе ошибки и какое действие предложить. Без Qt.

Действие выбирается по виду ошибки (тип исключения, ``errors.error_kind``) и
имени команды. Текст сообщения не разбирается.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

RETRY = "retry"
RETRY_WAVE = "retry-wave"
LOGIN = "login"
SOUND_LAB = "soundlab"
DIAGNOSTICS = "diagnostics"

LABELS = {
    RETRY: "Повторить",
    RETRY_WAVE: "Повторить",
    LOGIN: "Как войти",
    SOUND_LAB: "Открыть Sound Lab",
    DIAGNOSTICS: "Диагностика",
}

_SOUND_COMMANDS = frozenset({"profile", "apply-profile", "preview-profile", "save-profile", "delete-profile", "mode"})
#: Команды, после сбоя которых есть смысл играть снова; "" — событие самого плеера.
_PLAYBACK_COMMANDS = frozenset({"", "wave", "play-tracks", "play-at", "toggle", "next", "previous", "play-current"})
_RETRY_KINDS = frozenset({"unavailable", "network", "service", "player"})


def action_for(kind: str, command: str) -> str:
    if kind == "auth":
        return LOGIN
    if kind == "sound" or command in _SOUND_COMMANDS:
        return SOUND_LAB
    if command in _PLAYBACK_COMMANDS and kind in _RETRY_KINDS:
        # Волна могла не загрузиться вовсе: тогда «текущий трек» — из старой очереди.
        return RETRY_WAVE if command == "wave" else RETRY
    return DIAGNOSTICS


@dataclass(frozen=True)
class Notice:
    text: str
    action: str
    from_command: bool


class ErrorNotice:
    """Текущая ошибка по потоку событий окна.

    Ошибка команды снимается как строка статуса: только подтверждённым успехом
    (``command_ok``). Остановка воспроизведения без команды снимается тем, что
    музыка снова играет.
    """

    def __init__(self) -> None:
        self.current: Notice | None = None
        self.revision = 0  # растёт с каждой новой ошибкой: закрытая полоса открывается снова
        self._failure: Notice | None = None  # отказ трека, после которого очередь ещё может идти

    def dismiss(self) -> None:
        self.current = None

    def feed(self, events: Iterable[Any]) -> None:
        for event in events:
            name, data = event.name, event.payload
            if name == "command_error":
                text = str(data.get("message") or "не удалось выполнить команду")
                if data.get("cause"):
                    text += f"\nПричина: {data['cause']}"
                action = action_for(str(data.get("kind") or "other"), str(data.get("command") or ""))
                self._show(Notice(f"Ошибка: {text}", action, True))
            elif name == "command_ok":
                if self.current is not None and self.current.from_command:
                    self.current = None
            elif name in ("error", "failed"):
                reason = str(data.get("error") or "сбой воспроизведения")
                self._failure = Notice(
                    f"Воспроизведение остановлено: {reason}", action_for(str(data.get("kind") or "other"), ""), False
                )
                if name == "failed":
                    self._show(self._failure)
            elif name == "finished":
                # Один отказ на последнем треке: события "failed" не будет.
                if self._failure is not None and self.current != self._failure:
                    self._show(self._failure)
                self._failure = None
            elif name in ("track", "resumed"):
                self._failure = None
                if self.current is not None and not self.current.from_command:
                    self.current = None
            elif name == "stopped":
                self._failure = None

    def _show(self, notice: Notice) -> None:
        self.current = notice
        self.revision += 1
