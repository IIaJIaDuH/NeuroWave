"""Сеанс окна: очередь и позиция между запусками ``neurowave app``.

Формат снимка и поток, который изредка пишет его в базу. Ссылки на поток в
снимок не попадают: хранятся только описания треков.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any, Callable, Mapping
from urllib.parse import urlsplit, urlunsplit

from ..queue import Queue

log = logging.getLogger(__name__)

SESSION_VERSION = 1
#: Снимок старше этого не восстанавливается.
SESSION_MAX_AGE = 30 * 24 * 3600.0
#: Позиция ближе к концу трека, чем это, означает «начать сначала».
END_MARGIN_MS = 5_000
CHECK_SECONDS = 2.0
POSITION_SECONDS = 10.0

#: Снимок и состояние плеера, по смене которого позиция пишется сразу.
Capture = tuple[str, dict[str, Any]]


def encode(queue: Mapping[str, Any], position_ms: int, wave: bool) -> dict[str, Any]:
    """Собрать снимок из ``Queue.snapshot()``; query в ссылках страниц отрезается."""
    items = []
    for item in queue["items"]:
        clean = dict(item)
        for name in ("url", "cover_url"):
            value = clean.get(name)
            if isinstance(value, str) and value.startswith(("http://", "https://")):
                clean[name] = urlunsplit(urlsplit(value)._replace(query="", fragment=""))
        items.append(clean)
    return {
        **queue,
        "items": items,
        "version": SESSION_VERSION,
        "saved_at": time.time(),
        "position_ms": max(0, int(position_ms)),
        "wave": bool(wave),
    }


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _valid_track(item: object) -> bool:
    if not isinstance(item, dict) or not isinstance(item.get("id"), str) or not item["id"]:
        return False
    artists = item.get("artists") or []
    if not isinstance(artists, list) or not all(isinstance(name, str) for name in artists):
        return False
    duration = item.get("duration_ms")
    if duration is not None and not _is_int(duration):
        return False
    texts = ("title", "album", "provider", "url", "cover_url")
    return all(item.get(name) is None or isinstance(item[name], str) for name in texts)


def decode(data: object, now: float | None = None) -> tuple[Queue, int, bool] | None:
    """Очередь, позиция текущего трека и признак волны; негодный снимок — ``None``."""
    if not isinstance(data, dict) or data.get("version") != SESSION_VERSION:
        return None
    saved_at = data.get("saved_at")
    if not isinstance(saved_at, (int, float)):
        return None
    if not (time.time() if now is None else now) - saved_at <= SESSION_MAX_AGE:
        return None
    items, history = data.get("items"), data.get("history") or []
    if not isinstance(items, list) or not items or not isinstance(history, list):
        return None
    if not _is_int(data.get("position")) or not all(_valid_track(item) for item in items):
        return None
    queue = Queue.restore(data)
    track = queue.current
    assert track is not None  # список не пуст: restore всегда выбирает текущий
    position = data.get("position_ms")
    if not _is_int(position) or queue.position != data["position"]:
        position = 0
    assert isinstance(position, int)
    if position < 0 or (track.duration_ms is not None and position >= track.duration_ms - END_MARGIN_MS):
        position = 0
    return queue, position, data.get("wave") is True


class SessionKeeper:
    """Фоновая запись снимка: смена очереди или состояния сразу, позиция изредка.

    ``capture`` не ждёт замок плеера и возвращает ``None``, если тот занят.
    """

    def __init__(
        self,
        capture: Callable[[], Capture | None],
        write: Callable[[Mapping[str, Any]], None],
    ) -> None:
        self._capture = capture
        self._write = write
        self._saved: tuple[Any, ...] | None = None
        self._position = 0
        self._written_at = 0.0
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="neurowave-session", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join(timeout=5.0)

    def tick(self) -> None:
        captured = self._capture()
        if captured is None:
            return
        status, snapshot = captured
        signature = (
            status,
            snapshot["position"],
            snapshot["wave"],
            snapshot["repeat"],
            snapshot["shuffle"],
            tuple((item.get("provider"), item["id"]) for item in snapshot["items"]),
        )
        if signature == self._saved and (
            snapshot["position_ms"] == self._position
            or time.monotonic() - self._written_at < POSITION_SECONDS
        ):
            return
        if self.save(snapshot):
            self._saved = signature

    def save(self, snapshot: Mapping[str, Any]) -> bool:
        """Записать снимок; ошибка диска остаётся в журнале и не мешает музыке."""
        try:
            self._write(snapshot)
        except Exception as exc:
            log.warning("сеанс не сохранён: %s", type(exc).__name__)
            return False
        self._position = snapshot["position_ms"]
        self._written_at = time.monotonic()
        return True

    def _run(self) -> None:
        while not self._stop.wait(CHECK_SECONDS):
            try:
                self.tick()
            except Exception as exc:
                log.warning("снимок сеанса не собран: %s", type(exc).__name__)
