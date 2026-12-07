"""Сессия «Моей волны»: догрузка очереди и обратная связь сервису.

Класс не знает ни о провайдерах, ни о mpv: выборку и отправку feedback ему
передаёт плеер. Замок плеера он тоже не берёт.
"""

from __future__ import annotations

import logging
from typing import Callable

from ..domain import Track
from ..events import PlayerEvent, WaveExtended, WaveRefillFailed
from ..queue import Queue

log = logging.getLogger(__name__)

#: Волна догружается, когда впереди осталось не больше стольких треков.
WAVE_REFILL_THRESHOLD = 1
#: Сколько последних треков волны не повторять при догрузке.
WAVE_DEDUP_WINDOW = 30
#: Сколько сыгранных треков волны держать в очереди (для «назад»).
WAVE_KEEP_PLAYED = 50


class WaveSession:
    def __init__(
        self,
        queue: Callable[[], Queue],
        fetch: Callable[[str | None], list[Track]],
        send_feedback: Callable[[str, str, float | None], None],
        emit: Callable[[PlayerEvent], None],
    ) -> None:
        self._queue = queue
        self._fetch = fetch
        self._send_feedback = send_feedback
        self._emit = emit
        self.active = False

    def start(self) -> list[Track]:
        """Первая выборка волны; пустой список — забота плеера."""
        return self._fetch(None)

    def refill(self, current_id: str | None, force: bool = False) -> bool:
        """Догрузить волну, пока очередь не закончилась (R-01).

        Возвращает ``True``, если в очередь добавились треки. Сбой сети не
        останавливает текущий трек: следующая попытка будет на следующем
        переходе.
        """
        if not self.active:
            return False
        queue = self._queue()
        if not force and len(queue.upcoming) > WAVE_REFILL_THRESHOLD:
            return False
        try:
            tracks = self._fetch(current_id)
        except Exception as exc:
            log.warning("волна не догрузилась: %s: %s", type(exc).__name__, exc)
            self._emit(WaveRefillFailed(error=str(exc)))
            return False
        items = queue.items
        position = max(queue.position, 0)
        recent = {track.key for track in items[max(0, position - WAVE_DEDUP_WINDOW) :]}
        fresh: list[Track] = []
        for track in tracks:
            if track.available and track.key not in recent:
                recent.add(track.key)
                fresh.append(track)
        if not fresh:
            return False
        queue.extend(fresh)
        queue.trim_played(WAVE_KEEP_PLAYED)
        log.info("волна догружена: +%s треков, в очереди %s", len(fresh), len(queue))
        self._emit(WaveExtended(count=len(fresh)))
        return True

    def feedback(self, kind: str, track_key: str | None, played: float | None) -> None:
        """Обратная связь по треку; сбой не ломает звук."""
        if not self.active or track_key is None:
            return
        try:
            self._send_feedback(kind, track_key, played)
        except Exception:
            log.debug("feedback волны %s для %s не отправлен", kind, track_key, exc_info=True)
