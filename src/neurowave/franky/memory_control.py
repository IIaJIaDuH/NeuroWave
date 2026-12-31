"""Memory UI operations without Qt. Invoke on a background loader only."""

from __future__ import annotations

import os
import re
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from .memory import MemoryStore
from .recorder import ListeningRecorder
from .taste import Outcome, build_profile

if TYPE_CHECKING:
    from ..player import PlayerService


def validate_profile(profile: str) -> str:
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,32}", profile):
        raise ValueError("Имя профиля: 1–32 латинские буквы, цифры, _ или -")
    return profile


@dataclass(frozen=True)
class MemoryView:
    profile: str
    active: bool
    draining: bool = False
    sessions: int = 0
    listened_ms: int = 0
    completed: int = 0
    skips: int = 0
    artists: tuple[tuple[str, int, float], ...] = ()
    message: str = ""
    read_ok: bool = True


class MemoryControl:
    """One controller per window. Recording consent lasts for this process only."""

    def __init__(self, player: PlayerService, directory: Path, *, recording_supported: bool = True):
        self.player = player
        self.directory = directory
        self.recording_supported = recording_supported
        self._lock = threading.Lock()
        self._draining: ListeningRecorder | None = None

    def _store(self, profile: str, *, enabled: bool = False) -> MemoryStore:
        return MemoryStore(self.directory / (validate_profile(profile) + ".db"), enabled=enabled)

    def _finish_draining(self) -> bool:
        if self._draining is not None and self._draining.close(timeout=2.0):
            self._draining = None
        return self._draining is None

    def _view(self, profile: str, message: str = "") -> MemoryView:
        recorder = self.player.memory_recorder()
        if recorder is not None:
            profile = recorder.profile
        try:
            rows = self._store(profile).observations()
            taste = build_profile(rows)
            artists = tuple(sorted(
                ((name, evidence.count, evidence.affinity) for name, evidence in taste.artists.items()
                 if evidence.affinity > 0),
                key=lambda row: (-row[2], -row[1], row[0]),
            )[:10])
            return MemoryView(profile, recorder is not None, self._draining is not None, len(rows),
                              sum(row.listened_ms for row in rows),
                              sum(row.outcome is Outcome.FINISHED for row in rows),
                              sum(row.outcome is Outcome.USER_SKIP for row in rows), artists, message)
        except Exception:
            return MemoryView(profile, recorder is not None, self._draining is not None,
                              message=(message + " " if message else "") + "Не удалось прочитать память.", read_ok=False)

    def run(self, action: str, profile: str, destination: Path | None = None) -> MemoryView:
        with self._lock:
            validate_profile(profile)
            message = ""
            try:
                drained = self._finish_draining()
                active = self.player.memory_recorder()
                if action == "enable":
                    if not self.recording_supported or not drained or active is not None:
                        raise RuntimeError("Memory still active")
                    recorder = ListeningRecorder(self._store(profile, enabled=True))
                    try:
                        self.player.attach_memory(recorder)
                    except Exception:
                        recorder.close()
                        raise
                    message = "Сбор включён. Начнём со следующего трека."
                elif action == "disable":
                    if active is not None:
                        profile = active.profile
                        self._draining = self.player.detach_memory()
                        if self._draining is not None:
                            self._draining.discard()
                    if self._finish_draining():
                        message = "Сбор выключен."
                    else:
                        message = "Сбор выключен; запись предыдущих сессий ещё завершается."
                elif action in ("clear", "export"):
                    if active is not None or not drained:
                        raise RuntimeError("Stop recording before modifying memory")
                    store = self._store(profile)
                    if action == "clear":
                        count = store.clear()
                        message = f"Удалено сессий: {count}."
                    else:
                        if destination is None:
                            raise ValueError("Missing export destination")
                        self._export(destination, store.export_json())
                        message = "История экспортирована в JSON."
                elif action != "refresh":
                    raise ValueError("Unknown memory operation")
            except Exception:
                # Do not display filesystem paths, tokens or SQLite error strings.
                message = "Операция не выполнена. Проверьте состояние записи и повторите."
            return self._view(profile, message)

    @staticmethod
    def _export(destination: Path, payload: str) -> None:
        # Exclusive private file: never overwrite another file or follow a symlink.
        fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(payload)
        except BaseException:
            destination.unlink(missing_ok=True)
            raise
