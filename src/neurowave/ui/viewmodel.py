"""Состояние интерфейса без Qt: снимки, события и команды.

Слой отделён от виджетов, чтобы проверяться обычными тестами. Правила:

* события ядра приходят из аудиопотока и только складываются в очередь —
  виджеты обновляет GUI-поток по таймеру;
* позиция читается отдельным фоновым потоком, чтобы IPC mpv никогда не
  блокировал отрисовку;
* все мутации идут через :class:`CommandDispatcher` — один поток, без гонок.
"""

from __future__ import annotations

import logging
import queue
import re
import threading
from time import monotonic
from pathlib import Path
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Mapping

from ..audio.dsp_profiles import AudioProfile, DspMode
from ..audio.mpv import MpvBackend
from ..dispatcher import Command, CommandDispatcher
from ..config import Settings
from ..domain import Track
from ..errors import NeuroWaveError, error_kind
from ..events import PlayerEvent, parse_event
from ..franky.memory_control import MemoryControl
from ..player import QueueView
from ..franky.capture import CaptureHub

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class UiState:
    """Всё, что нужно окну для одной перерисовки."""

    status: str = "idle"
    is_playing: bool = False
    title: str = "NeuroWave"
    subtitle: str = ""
    position_ms: int = 0
    duration_ms: int = 0
    duration_known: bool = True
    volume: int = 80
    applied_volume: int = 80
    volume_limited: bool = False
    profile_id: str = "flat"
    profile_name: str = "Без обработки"
    profile_mode: str = "pure"
    output_id: str = "auto"
    output_name: str = "auto"
    quality: str = ""
    last_event: str = ""
    dsp_confirmed: bool = False
    dsp_reason: str = ""
    wave_active: bool = False
    # Откат DSP (UI-03): mpv не принял запрошенный профиль, и контроллер
    # вернул прежний; `dsp_unknown` — вернуть не удалось, цепь неизвестна.
    dsp_fallback: bool = False
    dsp_requested: str = ""
    dsp_unknown: bool = False
    # Текущий трек нужен кнопке ♥ плеер-бара. Не участвует в сравнении и to_dict.
    track: Track | None = field(default=None, compare=False, repr=False)

    @property
    def progress(self) -> float:
        if not self.duration_known or self.duration_ms <= 0:
            return 0.0
        return min(1.0, max(0.0, self.position_ms / self.duration_ms))

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "is_playing": self.is_playing,
            "title": self.title,
            "subtitle": self.subtitle,
            "position_ms": self.position_ms,
            "duration_ms": self.duration_ms,
            "duration_known": self.duration_known,
            "volume": self.volume,
            "applied_volume": self.applied_volume,
            "volume_limited": self.volume_limited,
            "profile_id": self.profile_id,
            "profile_name": self.profile_name,
            "profile_mode": self.profile_mode,
            "output_id": self.output_id,
            "output_name": self.output_name,
            "quality": self.quality,
            "last_event": self.last_event,
            "dsp_fallback": self.dsp_fallback,
            "dsp_requested": self.dsp_requested,
            "dsp_unknown": self.dsp_unknown,
        }


@dataclass
class PendingEvent:
    name: str
    payload: dict[str, Any] = field(default_factory=dict)
    event: PlayerEvent | None = None


def _subtitle(track: Track | None) -> str:
    if track is None:
        return ""
    parts = [" · ".join(track.artists) if track.artists else "", track.album or ""]
    return " — ".join(part for part in parts if part)


# --- D-05: ошибки команд для строки статуса ----------------------------
# Диспетчер живёт в своём потоке, поэтому сюда приходит уже готовый текст:
# никаких объектов исключений, трассировок и Qt.
_COMMAND_ERROR_TITLES = {
    "output": "не удалось выбрать аудиовыход",
    "seek": "не удалось перемотать трек",
    "profile": "не удалось применить профиль звука",
    "preview-profile": "не удалось включить предпросмотр профиля звука",
    "apply-profile": "не удалось применить профиль звука",
    "save-profile": "не удалось сохранить профиль звука",
    "delete-profile": "не удалось удалить профиль звука",
    "mode": "не удалось переключить режим обработки",
    "volume": "не удалось изменить громкость",
    "toggle": "не удалось переключить воспроизведение",
    "play-current": "не удалось начать воспроизведение",
    "next": "не удалось переключить трек",
    "previous": "не удалось переключить трек",
    "stop": "не удалось остановить воспроизведение",
    "wave": "не удалось запустить волну",
    "play-tracks": "не удалось начать воспроизведение",
    "play-at": "не удалось включить трек из очереди",
    "enqueue": "не удалось добавить треки в очередь",
    "play-next": "не удалось поставить трек следующим",
    "remove-at": "не удалось удалить трек из очереди",
    "move": "не удалось переставить трек в очереди",
    "clear-upcoming": "не удалось очистить очередь",
    "settings": "не удалось сохранить настройку",
}
#: Команды Sound Lab и настроек: их успех окно показывает только по `command_done` с id.
_TRACKED_DONE = frozenset(
    {"profile", "apply-profile", "preview-profile", "save-profile", "delete-profile", "mode", "settings"}
)
#: Команды текущего трека: смена трека делает их бессмысленными (D-01). Остальные «липкие».
_STALE_ON_NAV = frozenset({"seek", "toggle"})
_DEFAULT_COMMAND_ERROR = "не удалось выполнить команду"
_ERROR_TEXT_LIMIT = 300
_SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    # Bearer/OAuth-заголовки приходят одной строкой вместе с текстом ошибки.
    (re.compile(r"(?i)\b(bearer)\s+[^\s,;]+"), r"\1 ***"),
    (
        re.compile(
            r"(?i)\b(access[_-]?token|refresh[_-]?token|id[_-]?token|token"
            r"|api[_-]?key|authorization|password|passwd|secret)\b\s*[=:]\s*[^\s,;]+"
        ),
        r"\1 ***",
    ),
    # Cookie и заголовки сессии: значение тянется до точки с запятой.
    (re.compile(r"(?i)\b(set-cookie|cookie)\b\s*:\s*[^;\n]+"), r"\1: ***"),
    # URL с логином и паролем: https://user:pass@host.
    (re.compile(r"(?i)(://)[^/\s:@]+:[^/\s@]+@"), r"\1***@"),
)


def _sanitize_error_text(text: object) -> str:
    """Однострочный безопасный текст: без секретов, переводов строк и хвостов."""
    clean = " ".join(str(text).split())
    for pattern, replacement in _SECRET_PATTERNS:
        clean = pattern.sub(replacement, clean)
    clean = clean.strip(" .;,")
    if len(clean) > _ERROR_TEXT_LIMIT:
        clean = clean[: _ERROR_TEXT_LIMIT - 1].rstrip() + "…"
    return clean


def _error_message(title: str, error: BaseException | None) -> str:
    """Понятное пользователю сообщение без внутренностей исключения.

    Известные ошибки (`NeuroWaveError`) дают полезную деталь — с редакцией
    токенов и паролей. Неизвестное исключение непредсказуемо по содержимому,
    поэтому в текст попадает только общий заголовок, а тип уходит в лог.
    """
    if isinstance(error, NeuroWaveError):
        detail = _sanitize_error_text(error)
        if detail:
            return f"{title} — {detail}"
    return title


def _error_cause(error: BaseException | None) -> str:
    """Причина под обобщённой ошибкой («ни один трек»), без секретов."""
    cause = getattr(error, "__cause__", None)
    return _sanitize_error_text(cause) if isinstance(cause, NeuroWaveError) else ""


def _command_error_message(command: Command) -> str:
    title = _COMMAND_ERROR_TITLES.get(command.name, _DEFAULT_COMMAND_ERROR)
    return _error_message(title, command.error)


def _safe_command_name(name: object) -> str:
    """Имя команды для лога: одна строка без секретов и без хвостов."""
    return _sanitize_error_text(name)[:_ERROR_TEXT_LIMIT // 5] or "?"


def _command_seq(command: Command) -> int:
    """Номер выполнения; у чужих объектов диспетчера его может не быть."""
    return int(getattr(command, "seq", 0) or 0)


def _duration(track: Track | None) -> tuple[int, bool]:
    """Длительность для GUI: число и признак достоверности.

    ``Track.duration_ms`` по доменному контракту бывает ``None``, но окно
    делит и форматирует только числа. В снимке неизвестная длительность —
    это ``0`` вместе с ``duration_known=False``: иначе ``None // 1000``
    роняет каждое обновление интерфейса (D-06).
    """
    if track is None:
        return 0, True  # пустая очередь: достоверный ноль
    if track.duration_ms is None:
        return 0, False
    return max(0, int(track.duration_ms)), True


class PlayerViewModel:
    """Мост между `PlayerService` и окном."""

    def __init__(
        self,
        player: Any,
        dispatcher: CommandDispatcher | None = None,
        poll_interval: float = 0.25,
    ):
        self.player = player
        self.dispatcher = dispatcher or CommandDispatcher()
        self.poll_interval = poll_interval
        #: Единственный владелец захвата PCM: Франки, баннеры и Sound Lab только подписываются.
        self.pcm = CaptureHub()
        self._events: queue.Queue[PendingEvent] = queue.Queue()
        self._position_ms = 0
        self._position_lock = threading.Lock()
        self._stop = threading.Event()
        self._poller: threading.Thread | None = None
        self.last_error: str | None = None
        # Жизненный цикл ошибки: номер команды, которая её произвела, и
        # наибольший применённый номер выполнения. Нужны, чтобы запоздалое
        # событие старой команды не возвращало снятую ошибку.
        self._error_seq: int | None = None
        self._last_seq = 0
        self._state_lock = threading.Lock()
        self._output_labels: dict[str, str] = {}
        self._closed = False
        add_listener = getattr(self.dispatcher, "add_error_listener", None)
        if callable(add_listener):
            add_listener(self._on_command_error)
        add_done = getattr(self.dispatcher, "add_completion_listener", None)
        if callable(add_done):
            add_done(self._on_command_done)
        add_cancel = getattr(self.dispatcher, "add_cancel_listener", None)
        if callable(add_cancel):
            add_cancel(self._on_command_cancelled)
        self._unsubscribe = player.add_listener(self.on_event)

    # --- события -------------------------------------------------------
    @property
    def franky_reduced_motion(self) -> bool:
        return self.player.settings.reduced_motion

    @property
    def franky_audio_pid(self) -> int | None:
        """Local, non-blocking identity of the player output for an opt-in observer."""
        return getattr(self.player.backend, "audio_process_id", None)

    def observe_franky(self, put: Callable[[str, str | None, float], None]) -> Callable[[], None]:
        """Subscribe without consuming the main window's queue. Callbacks must only enqueue."""
        def player_event(name: str, data: dict[str, Any]) -> None:
            if name in {"track", "resumed", "paused", "output", "stopped", "finished", "failed"}:
                put(name, getattr(data.get("track"), "key", None), monotonic())

        def completed(command: Command) -> None:
            if command.name == "seek":
                put("seek", None, monotonic())
            elif command.name == "next" and command.result is not None:
                put("next", getattr(command.result, "key", None), monotonic())

        detach = self.player.add_listener(player_event)
        self.dispatcher.add_completion_listener(completed)

        def unsubscribe() -> None:
            detach()
            self.dispatcher.remove_completion_listener(completed)

        return unsubscribe

    def on_event(self, name: str, payload: dict[str, Any] | None = None) -> None:
        """Вызывается из аудиопотока: только очередь, без виджетов."""
        data = dict(payload or {})
        if name in ("error", "failed") and data.get("error"):
            data["error"] = _sanitize_error_text(data["error"])
        self._events.put(PendingEvent(name, data, parse_event(name, data)))

    def _on_command_error(self, command: Command) -> None:
        """Ошибка команды из рабочего потока: очередь и `last_error`.

        Здесь нельзя трогать Qt: окно забирает событие через :meth:`drain`
        в GUI-потоке. Объект исключения в очередь не попадает.
        """
        if self._closed:
            return
        message = _command_error_message(command)
        seq = _command_seq(command)
        with self._state_lock:
            if seq and seq < self._last_seq:
                return  # запоздавший результат уже снятой команды
            self._last_seq = max(self._last_seq, seq)
            self._error_seq = seq
            self.last_error = message
        if not isinstance(command.error, NeuroWaveError):
            # Текст неизвестного исключения не публикуется: в нём бывают
            # токены, cookie и URL с авторизацией, а `exc_info` выводит
            # его целиком вместе с traceback. Для диагностики достаточно
            # типа исключения, имени и идентификатора команды.
            log.debug(
                "Команда %s (id=%s) завершилась неожиданной ошибкой %s; детали скрыты",
                _safe_command_name(command.name),
                command.id,
                type(command.error).__name__,
            )
        self._events.put(
            PendingEvent(
                name="command_error",
                payload={
                    "command": command.name,
                    "message": message,
                    "command_id": command.id,
                    "kind": error_kind(command.error),
                    "cause": _error_cause(command.error),
                },
            )
        )

    def _on_command_cancelled(self, command: Command) -> None:
        """Отменённая команда настроек/Sound Lab не должна оставлять страницу в ожидании.

        Устаревший `seek`/`toggle` отменяется молча (D-01).
        """
        if self._closed or command.name not in _TRACKED_DONE:
            return
        self._events.put(
            PendingEvent(
                name="command_error",
                payload={
                    "command": command.name,
                    "message": "команда отменена",
                    "command_id": command.id,
                },
            )
        )

    def _on_command_done(self, command: Command) -> None:
        """Успешное завершение команды — единственное подтверждение успеха.

        Отправка команды успехом не считается, поэтому ошибка снимается
        только здесь и только для команды новее той, что её вызвала.
        Запоздавший успех старой команды более новую ошибку не стирает.
        """
        if self._closed:
            return
        seq = _command_seq(command)
        if command.name in _TRACKED_DONE:
            # Подтверждение приходит всегда и по id: страница ждёт именно его.
            result = command.result
            self._events.put(
                PendingEvent(
                    name="command_done",
                    payload={
                        "command": command.name,
                        "command_id": command.id,
                        "fallback": bool(getattr(result, "fallback", False)),
                        "confirmed": bool(getattr(result, "confirmed", False)),
                    },
                )
            )
        with self._state_lock:
            if seq and seq < self._last_seq:
                return  # запоздавший результат уже снятой команды
            self._last_seq = max(self._last_seq, seq)
            if self._error_seq is None:
                return
            if self._error_seq and seq <= self._error_seq:
                return
            self._error_seq = None
            self.last_error = None
        self._events.put(
            PendingEvent(
                name="command_ok",
                payload={"command": command.name, "command_id": command.id},
            )
        )

    def report_error(self, title: str, error: BaseException) -> None:
        """Ошибка, найденная в GUI-потоке до создания команды.

        Диспетчер такую ошибку не увидит (команда не была поставлена),
        поэтому снимок состояния делается здесь: `last_error` и строка
        статуса остаются согласованными, а снимает сообщение первый же
        подтверждённый успех.
        """
        if self._closed:
            return
        message = _error_message(title, error)
        with self._state_lock:
            self.last_error = message
            self._error_seq = 0  # локальная ошибка: снимает любой следующий успех
        if not isinstance(error, NeuroWaveError):
            log.debug(
                "Действие %s завершилось неожиданной ошибкой %s; детали скрыты",
                _safe_command_name(title),
                type(error).__name__,
            )
        self._events.put(
            PendingEvent(
                name="command_error",
                payload={"command": "ui", "message": message, "command_id": 0, "kind": error_kind(error)},
            )
        )

    def drain(self) -> list[PendingEvent]:
        events: list[PendingEvent] = []
        while True:
            try:
                events.append(self._events.get_nowait())
            except queue.Empty:
                if events:
                    self._last_event = events[-1].name
                return events

    # --- позиция -------------------------------------------------------
    def set_position(self, position_ms: int) -> None:
        with self._position_lock:
            self._position_ms = max(0, int(position_ms))

    def position_ms(self) -> int:
        with self._position_lock:
            return self._position_ms

    def start_polling(self) -> None:
        if self._poller is not None and self._poller.is_alive():
            return
        self._stop.clear()
        self._poller = threading.Thread(target=self._poll, name="neurowave-position", daemon=True)
        self._poller.start()

    def stop_polling(self) -> None:
        self._stop.set()
        if self._poller is not None:
            self._poller.join(timeout=2.0)
            self._poller = None

    def _poll(self) -> None:
        while not self._stop.wait(self.poll_interval):
            try:
                get_token = getattr(self.player, "memory_poll_token", None)
                token = get_token() if callable(get_token) else None
                position = self.player.backend.position_ms()
                self.set_position(position)
                if token is not None:
                    self.player.memory_poll_sample(token, int(monotonic() * 1000), position)
            except Exception:
                # mpv мог закрыться: позиция просто не обновляется.
                log.debug("позиция не прочитана", exc_info=True)
                continue

    # --- снимок --------------------------------------------------------
    def snapshot(self) -> UiState:
        player = self.player
        track = player.current_track
        status = getattr(player.state.status, "value", str(player.state.status))
        dsp_status = getattr(player.dsp, "status", None)
        profile = getattr(dsp_status, "profile", None)
        dsp_mode = getattr(dsp_status, "mode", None)
        quality = player.current_quality
        settings = player.settings
        output_id = settings.audio_output or "auto"
        duration_ms, duration_known = _duration(track)
        return UiState(
            status=status,
            is_playing=status == "playing",
            title=track.title if track else "NeuroWave",
            subtitle=_subtitle(track),
            # До первого Play восстановленного сеанса mpv позиции не знает.
            position_ms=getattr(player, "resume_position_ms", 0) or self.position_ms(),
            duration_ms=duration_ms,
            duration_known=duration_known,
            volume=settings.volume,
            applied_volume=settings.effective_volume(),
            volume_limited=settings.volume_limited(),
            profile_id=profile.id if profile else settings.dsp_profile,
            profile_name=profile.name if profile else "Без обработки",
            profile_mode=dsp_mode.value if dsp_mode is not None else "pure",
            output_id=output_id,
            output_name=self._output_name(output_id),
            quality=quality.label() if quality else "",
            last_event=self._last_event,
            dsp_confirmed=bool(getattr(dsp_status, "confirmed", False)),
            dsp_reason=getattr(dsp_status, "reason", None) or "",
            dsp_fallback=bool(getattr(dsp_status, "fallback", False)),
            dsp_requested=getattr(dsp_status, "requested", None) or "",
            dsp_unknown=bool(getattr(dsp_status, "fallback", False)) and profile is None,
            wave_active=bool(getattr(player, "wave_active", False)),
            track=track,
        )

    def queue_view(self) -> QueueView:
        """Снимок очереди из памяти плеера: без IO, можно звать из GUI-потока."""
        view: QueueView = self.player.queue_snapshot()
        return view

    _last_event: str = ""

    def set_output_labels(self, items: Iterable[tuple[str, str]]) -> None:
        """Подписи выходов из фоновой загрузки; `snapshot()` сам плеер не опрашивает."""
        labels = {str(output_id): str(label) for output_id, label in items}
        with self._state_lock:
            self._output_labels = labels

    def _output_name(self, output_id: str) -> str:
        with self._state_lock:
            labels = self._output_labels
            if output_id not in labels and any(known != "auto" for known in labels):
                return "Отключён, звук в системном"  # выбранного устройства нет, mpv играет через auto
            return labels.get(output_id, output_id)

    # --- команды -------------------------------------------------------
    def _nav(self, name: str, action: Callable[[], Any]) -> None:
        """Навигация: новое поколение отменяет ещё не начатые команды."""
        generation = self.dispatcher.bump_generation()
        self.dispatcher.submit(name, action, generation=generation)

    def _cmd(self, name: str, action: Callable[[], Any]) -> int:
        """Поставить команду; возвращает её id (`command_done`/`command_error` несут его)."""
        command = self.dispatcher.submit(
            name,
            action,
            generation=self.dispatcher.generation,
            sticky=name not in _STALE_ON_NAV,
        )
        return int(command.id)

    def start_wave(self) -> None:
        self._nav("wave", self.player.start_wave)

    def play_tracks(self, tracks: Iterable[Track], start: int = 0) -> None:
        items = tuple(tracks)
        self._nav("play-tracks", lambda: self.player.play_tracks(items, start))

    def play_at(self, position: int, key: str) -> None:
        self._nav("play-at", lambda: self.player.play_at(position, key))

    def enqueue(self, tracks: Iterable[Track]) -> None:
        items = tuple(tracks)
        self._cmd("enqueue", lambda: self.player.enqueue(items))

    def play_next(self, track: Track) -> None:
        self._cmd("play-next", lambda: self.player.play_next(track))

    def remove_at(self, position: int, key: str) -> None:
        self._cmd("remove-at", lambda: self.player.remove_at(position, key))

    def move(self, from_position: int, to_position: int, key: str) -> None:
        self._cmd("move", lambda: self.player.move(from_position, to_position, key))

    def clear_upcoming(self) -> None:
        self._cmd("clear-upcoming", self.player.clear_upcoming)

    def toggle(self) -> None:
        self._cmd("toggle", self.player.toggle_pause)

    def retry(self) -> None:
        """Играть текущий трек; в отличие от `toggle`, играющий не ставит на паузу."""
        self._nav("play-current", self.player.play_current)

    def next(self) -> None:
        self._nav("next", self.player.next_track)

    def previous(self) -> None:
        self._nav("previous", self.player.previous_track)

    def stop(self) -> None:
        self._nav("stop", self.player.stop)

    def seek(self, position_ms: int) -> None:
        position = max(0, int(position_ms))
        self.set_position(position)  # слайдер не должен «прыгать» назад
        self._cmd("seek", lambda: self.player.seek(position))

    def set_volume(self, volume: int) -> None:
        self._cmd("volume", lambda: self.player.set_volume(volume))

    def adjust_volume(self, delta: int) -> None:
        self.set_volume(self.player.volume + int(delta))

    def profiles(self) -> list[tuple[str, str, bool]]:
        """(id, имя, встроенный) для списка в Sound Lab."""
        return list(self.player.profiles.describe())

    def baseline_profile(self) -> AudioProfile:
        """Профиль «A»: подтверждённый сохранённый, иначе из настроек. Без IO.

        Несохранённый предпросмотр базой не считается: после перезапуска
        вернётся именно сохранённый профиль.
        """
        player = self.player
        status = getattr(player.dsp, "status", None)
        current = getattr(status, "profile", None)
        if current is not None and getattr(status, "confirmed", False) and player.profiles.get(current.id) == current:
            return current
        return player.profiles.resolve(player.settings.dsp_profile)

    def is_saved_profile(self, profile: AudioProfile) -> bool:
        """Профиль совпадает со встроенным или сохранённым (в памяти, без IO)."""
        return bool(self.player.profiles.get(profile.id) == profile)

    def set_profile(self, profile_id: str) -> int:
        return self._cmd("profile", lambda: self.player.set_dsp_profile(profile_id))

    def apply_profile(self, profile: Any) -> int:
        """Применить собранный профиль; несохранённый ядро ставит как предпросмотр."""
        return self._cmd("apply-profile", lambda: self.player.set_dsp_profile(profile))

    def preview_profile(self, profile: Any) -> int:
        """Послушать профиль без записи в настройки (A/B)."""
        return self._cmd("preview-profile", lambda: self.player.preview_dsp_profile(profile))

    def save_profile(self, profile: Any) -> int:
        return self._cmd("save-profile", lambda: self.player.save_profile(profile))

    def delete_profile(self, profile_id: str) -> int:
        return self._cmd("delete-profile", lambda: self.player.delete_profile(profile_id))

    def memory_control(self, directory: Path) -> MemoryControl | None:
        """Create the optional memory gateway without I/O or player commands.

        Its operations are performed by the background page loader. Widgets
        do not access PlayerService or the audio backend directly.
        """
        if not callable(getattr(self.player, "memory_recorder", None)):
            return None
        return MemoryControl(
            self.player, directory,
            recording_supported=isinstance(getattr(self.player, "backend", None), MpvBackend),
        )

    def settings_snapshot(self) -> Settings:
        """Копия настроек для страницы: изменения идут только через :meth:`update_settings`."""
        return Settings.from_dict(self.player.settings.to_dict())

    def update_settings(self, changes: Mapping[str, Any]) -> int:
        """Изменить настройки страницы; успех подтверждает `command_done` с этим id."""
        items = dict(changes)
        return self._cmd("settings", lambda: self.player.update_settings(items))

    def set_mode(self, mode: str) -> int:
        return self._cmd("mode", lambda: self.player.set_dsp_mode(mode))

    def toggle_pure(self) -> None:
        current = getattr(self.player.dsp.status, "mode", None)
        mode = "pure" if current is DspMode.ENHANCED else "enhanced"
        self.set_mode(mode)

    def set_output(self, output_id: str) -> None:
        self._cmd("output", lambda: self.player.set_output(output_id))

    # --- жизненный цикл ------------------------------------------------
    def close(self) -> None:
        """Отписаться от ошибок и остановить фоновые потоки."""
        self._closed = True
        self.pcm.close()  # запись останавливается сразу, а не после очереди команд
        remove_listener = getattr(self.dispatcher, "remove_error_listener", None)
        if callable(remove_listener):
            remove_listener(self._on_command_error)
        remove_done = getattr(self.dispatcher, "remove_completion_listener", None)
        if callable(remove_done):
            remove_done(self._on_command_done)
        remove_cancel = getattr(self.dispatcher, "remove_cancel_listener", None)
        if callable(remove_cancel):
            remove_cancel(self._on_command_cancelled)
        self.stop_polling()
        self.dispatcher.shutdown()
        if callable(self._unsubscribe):
            self._unsubscribe()
        self.pcm.join()  # процесс записи не должен пережить программу
