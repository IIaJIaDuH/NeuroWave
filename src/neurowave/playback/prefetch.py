"""Предзагрузка следующего трека в кеш с отменой устаревшей загрузки.

Класс не знает ни о провайдерах, ни о замке плеера: URL и право на кеш ему
передаёт плеер. Пока качается трек A, а следующим стал B, загрузка A
отменяется и стартует загрузка B.
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Callable

from ..domain import StreamInfo, Track
from ..events import PlayerEvent, Prefetched
from ..storage.cache import CacheCancelled, MediaCache, download_to_cache

log = logging.getLogger(__name__)


class Prefetcher:
    def __init__(
        self,
        cache: MediaCache | None,
        stream_url: Callable[[Track], StreamInfo],
        cache_allowed: Callable[[Track], bool],
        emit: Callable[[PlayerEvent], None],
        enabled: bool = True,
        download: Callable[..., Path] = download_to_cache,
    ) -> None:
        self._cache = cache
        self._stream_url = stream_url
        self._cache_allowed = cache_allowed
        self._emit = emit
        self._enabled = enabled
        self._download = download
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._event: threading.Event | None = None
        self._key: str | None = None

    @property
    def pending_key(self) -> str | None:
        """Ключ живой загрузки или ``None``."""
        with self._lock:
            return self._live_key()

    def schedule(self, track: Track | None) -> None:
        """Предзагрузить ``track``; загрузку другого трека при этом отменить."""
        with self._lock:
            cache = self._cache
            if (
                not self._enabled
                or cache is None
                or track is None
                or not self._cache_allowed(track)
                or cache.has(track.key)
            ):
                if track is None or self._live_key() != track.key:
                    self._cancel_locked()
                return
            if self._live_key() == track.key:
                return
            self._cancel_locked()
            event = threading.Event()
            thread = threading.Thread(
                target=self._work, args=(cache, track, event), name="neurowave-prefetch", daemon=True
            )
            self._event, self._key, self._thread = event, track.key, thread
            thread.start()

    def cancel(self) -> None:
        """Отменить живую загрузку, не дожидаясь потока."""
        with self._lock:
            self._cancel_locked()

    def close(self, timeout: float = 1.0) -> None:
        """Отменить загрузку и подождать поток не дольше ``timeout``."""
        with self._lock:
            thread = self._thread
            self._cancel_locked()
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout)

    # --- внутреннее ---------------------------------------------------
    def _live_key(self) -> str | None:
        thread, event = self._thread, self._event
        if thread is None or event is None or event.is_set() or not thread.is_alive():
            return None
        return self._key

    def _cancel_locked(self) -> None:
        if self._event is not None:
            self._event.set()
        self._key = None

    def _work(self, cache: MediaCache, track: Track, event: threading.Event) -> None:
        try:
            stream = self._stream_url(track)
            if event.is_set():
                return
            self._download(cache, track.key, stream.url, timeout=20.0, cancel=event)
            if not event.is_set():
                self._emit(Prefetched(track=track))
        except CacheCancelled:
            log.debug("предзагрузка %s отменена", track.key)
        except Exception as exc:
            # Предзагрузка необязательна: пользователю не показываем, в журнал — да.
            log.debug("предзагрузка %s не удалась: %s: %s", track.key, type(exc).__name__, exc)
