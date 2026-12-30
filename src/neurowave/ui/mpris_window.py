"""MPRIS для окна: медиа-клавиши, системная панель, Raise и Quit.

Команды плеера приходят из потока D-Bus прямо в ядро (у него свой замок), а
окно узнаёт о них из событий плеера. Всё, что касается Qt (поднять окно,
выйти), передаётся в GUI-поток очередью сигналов.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, Qt, Signal, Slot

from ..integrations.mpris import MprisController, PlayerTarget
from ..integrations.mpris_dbus import MprisService


class _WindowRemote(QObject):
    raise_requested = Signal()
    quit_requested = Signal()

    def __init__(self, window: Any) -> None:
        super().__init__(window)
        self._window = window
        queued = Qt.ConnectionType.QueuedConnection
        self.raise_requested.connect(self._raise, queued)
        self.quit_requested.connect(self._quit, queued)

    @Slot()
    def _raise(self) -> None:
        self._window._restore_main()

    @Slot()
    def _quit(self) -> None:
        self._window._request_quit()


def attach_mpris(player: Any, window: Any) -> Callable[[], None]:
    """Опубликовать окно на сессионной шине, не дожидаясь её.

    Возвращает остановку. Без D-Bus или dbus-next окно работает как обычно:
    причина попадает только в журнал.
    """
    remote = _WindowRemote(window)
    controller = MprisController(
        PlayerTarget(player),
        quit_callback=remote.quit_requested.emit,
        raise_callback=remote.raise_requested.emit,
    )
    service = MprisService(controller, failure_level=logging.INFO)
    service.start_background()
    return service.stop
