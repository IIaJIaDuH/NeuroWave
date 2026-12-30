"""Сервис плеера: связывает очередь, сервис, кеш и аудиовыход.

Правила:
* аудиопоток не ждёт сеть дольше, чем нужно для загрузки текущего трека;
* ошибка одного трека не останавливает сессию сразу;
* ИИ и UI не участвуют в воспроизведении.
"""

from __future__ import annotations

import functools
import logging
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable, Iterable, Mapping, Protocol, TypeVar

from .audio.backend import AudioBackend
from .audio.dsp_controller import DspController, DspStatus
from .audio.devices import AudioOutput
from .audio.dsp_profiles import AudioProfile, resolve_profile
from .audio.profile_store import ProfileRegistry
from .config import SAFE_VOLUME, Settings, checked_update
from .domain import Quality, StreamInfo, Track
from .events import (
    CacheHit,
    OutputLost,
    Paused,
    PlaybackError,
    PlaybackFailed,
    PlayerEvent,
    QueueFinished,
    Resumed,
    Stopped,
    TrackStarted,
    VolumeChanged,
    VolumeLimited,
    parse_event,
)
from .errors import NeuroWaveError, PlayerError, TrackUnavailable, error_kind
from .franky.recorder import ListeningRecorder
from .franky.taste import Outcome
from .playback.output_loss import OutputWatcher
from .playback.outputs import OutputManager
from .playback.prefetch import Prefetcher
from .playback.session import Capture, SessionKeeper, decode as decode_session, encode as encode_session
from .playback.wave import (
    WAVE_DEDUP_WINDOW as WAVE_DEDUP_WINDOW,
    WAVE_KEEP_PLAYED as WAVE_KEEP_PLAYED,
    WAVE_REFILL_THRESHOLD as WAVE_REFILL_THRESHOLD,
    WaveSession,
)
from .providers.router import ProviderRouter, accepts_keyword
from .queue import Queue
from .state import Overlay, PlayerStateMachine, PlayerStatus
from .storage.cache import MediaCache
from .storage.db import Database

log = logging.getLogger(__name__)

EventListener = Callable[[str, dict[str, Any]], None]
_F = TypeVar("_F", bound=Callable[..., Any])


def serialized(method: _F) -> _F:
    """Выполнить метод под единым замком плеера.

    Плеер вызывают CLI, поток событий mpv (автопереход), D-Bus-поток MPRIS,
    Qt-поток трея и диспетчер окна. Без общего замка два «следующий трек»
    одновременно сдвигали очередь дважды и посылали два ``loadfile`` (R-02).
    Замок реентерабельный: методы могут вызывать друг друга.
    """

    @functools.wraps(method)
    def wrapper(self: "PlayerService", *args: Any, **kwargs: Any) -> Any:
        with self._lock:
            return method(self, *args, **kwargs)

    return wrapper  # type: ignore[return-value]

STALE_QUEUE_MESSAGE = "Очередь изменилась — обновите список"


@dataclass(frozen=True)
class QueueView:
    """Неизменяемый снимок очереди для интерфейса."""

    items: tuple[Track, ...]
    position: int
    wave_active: bool


MAX_CONSECUTIVE_FAILURES = 2
#: Трек, реально проигравший дольше этого (по позиции, а не по времени
#: с запуска), считается рабочим: его поздний обрыв (сеть, CDN) начинает
#: новый счёт отказов. Время с запуска не годится: зависший сервер долго
#: открывает поток, и ошибка приходит поздно при нулевой позиции.
PLAYED_ENOUGH_SECONDS = 10.0


class MusicAdapterProtocol(Protocol):
    def wave_tracks(self, after: str | None = ...) -> list[Track]: ...
    def wave_feedback(
        self, kind: str, track_id: str | None = ..., total_played_seconds: float | None = ...
    ) -> bool: ...
    def stream_url(self, track_id: str) -> StreamInfo: ...


class PlayerService:
    def __init__(
        self,
        adapter: MusicAdapterProtocol,
        backend: AudioBackend,
        state: PlayerStateMachine | None = None,
        queue: Queue | None = None,
        settings: Settings | None = None,
        store: Database | None = None,
        cache: MediaCache | None = None,
        listener: EventListener | None = None,
        router: ProviderRouter | None = None,
        prefetch: bool = True,
        dsp: DspController | None = None,
    ):
        self.adapter = adapter
        self._router = router
        self.backend = backend
        self.settings = settings or Settings()
        self.state = state or PlayerStateMachine()
        # Не `queue or …`: пустая очередь ложна из-за __len__, и переданная
        # очередь с repeat/shuffle молча терялась бы.
        self.queue = (
            queue
            if queue is not None
            else Queue(repeat=self.settings.repeat, shuffle=self.settings.shuffle)
        )
        self.store = store
        self.cache = cache
        self._listeners: list[EventListener] = [listener] if listener is not None else []
        self._prefetcher = Prefetcher(
            cache, self._stream_url, self._cache_allowed, self._emit, enabled=prefetch
        )
        self._failures = 0
        self._wave = WaveSession(
            lambda: self.queue, self._fetch_wave, self._wave_feedback_call, self._emit
        )
        # Автопереход идёт из потока аудиособытий, а команды — из CLI/MPRIS.
        # Старт трека должен выполняться целиком, иначе события перепутаются.
        self._lock = threading.RLock()
        self._queue_view: QueueView | None = None
        self._current_history_id: int | None = None
        self._current_quality: Quality | None = None
        self._current_from_cache = False
        # Идентификатор загрузки, который вернул аудиовыход: по нему конец
        # файла прошлого трека отличается от конца текущего.
        self._load_token: Any = None
        self._closed = False
        self._memory: ListeningRecorder | None = None
        self._started_at: float | None = None
        # Повтор после падения mpv: один раз тот же трек с той же позиции.
        # Флаг сбрасывается обычным стартом трека, а не повторным.
        self._crash_retried = False
        self._crash_resume_ms = 0
        # Доказан ли звуковой выход в этой сессии (трек доиграл или реально
        # играл): без этого ошибка открытия не доказывает, что файл кеша
        # битый, — мог отсутствовать звуковой сервер.
        self._output_proven = False
        # Сеанс окна (open_session): позиция восстановленного трека ждёт первого
        # Play; смещение не считается прослушанным при разборе отказов.
        self._keeper: SessionKeeper | None = None
        self._pending_resume: tuple[str, int] | None = None
        self._restored_offset_ms = 0
        self._boost_notice_shown = False
        backend.on_end = self._handle_end
        self.profiles = ProfileRegistry.from_settings(self.settings)
        self.dsp = dsp if dsp is not None else DspController(
            backend, settings=self.settings, listener=self._notify_dsp, registry=self.profiles
        )
        self._outputs = OutputManager(backend, self.settings, self._emit)
        self._output_watch = OutputWatcher(
            lambda: getattr(backend, "audio_process_id", None), self._on_output_lost
        )
        self.backend.set_volume(self._apply_volume_policy())

    # --- свойства -----------------------------------------------------
    @property
    def current_track(self) -> Track | None:
        return self.queue.current

    @property
    def current_quality(self) -> Quality | None:
        return self._current_quality

    @property
    def volume(self) -> int:
        """Запрошенная пользователем громкость (может быть больше применяемой)."""
        return self.settings.volume

    @property
    def applied_volume(self) -> int:
        """Фактически применяемая громкость с учётом политики безопасности."""
        return self.settings.effective_volume()

    def add_listener(self, listener: EventListener) -> Callable[[], None]:
        """Подписаться на события. Возвращает функцию отписки.

        Слушатели накапливаются: окно, консоль и MPRIS получают события
        одновременно, второй подписчик не отключает первого.
        """
        self._listeners.append(listener)
        return lambda: self.remove_listener(listener)

    def remove_listener(self, listener: EventListener) -> None:
        try:
            self._listeners.remove(listener)
        except ValueError:
            pass

    def attach_memory(self, recorder: ListeningRecorder) -> None:
        """Opt-in; the recorder starts observing at the next track start."""
        with self._lock:
            if self._memory is not None or self._closed:
                raise PlayerError("Память Франки уже подключена или плеер закрыт")
            self._memory = recorder

    def memory_recorder(self) -> ListeningRecorder | None:
        with self._lock:
            return self._memory

    def detach_memory(self) -> ListeningRecorder | None:
        """Remove under the player lock; caller drains worker outside the lock."""
        with self._lock:
            if self._closed:
                raise PlayerError("Плеер закрывается")
            recorder, self._memory = self._memory, None
            return recorder

    def _memory_action(self, action: str, *args: Any) -> None:
        if self._memory is not None:
            try:
                getattr(self._memory, action)(*args)
            except Exception:
                log.warning("Franky memory lifecycle failed")

    def memory_poll_token(self) -> tuple[ListeningRecorder, int] | None:
        """GUI poller: never wait for network commands or take an extra IPC sample."""
        if self._memory is None or not self._lock.acquire(blocking=False):
            return None
        try:
            if self._closed or self.state.status is not PlayerStatus.PLAYING:
                return None
            recorder = self._memory
            if recorder is None:
                return None
            token = recorder.token()
            return (recorder, token) if token is not None else None
        finally:
            self._lock.release()

    def memory_poll_sample(self, token: tuple[ListeningRecorder, int], at_ms: int, position_ms: int) -> None:
        if self._memory is None or not self._lock.acquire(blocking=False):
            return
        try:
            if not self._closed and self.state.status is PlayerStatus.PLAYING and self._memory is token[0]:
                self._memory_action("sample", token[1], at_ms, position_ms)
        finally:
            self._lock.release()

    # --- сеанс окна ---------------------------------------------------
    def open_session(self) -> None:
        """Восстановить очередь прошлого запуска и дальше сохранять её.

        Музыка не начинается: состояние ``stopped``, Play продолжит с
        сохранённой позиции. Без этого вызова (терминальные команды) снимок
        не читается и не переписывается.
        """
        store = self.store
        if store is None or self._keeper is not None:
            return
        try:
            self._restore_session(store.load_queue())
        except Exception as exc:
            log.warning("сеанс не восстановлен: %s", type(exc).__name__)
        self._keeper = SessionKeeper(self._capture_session, store.save_queue)
        self._keeper.start()

    @serialized
    def _restore_session(self, data: object) -> None:
        decoded = decode_session(data)
        if decoded is None or self.queue.items:
            return
        queue, position, wave = decoded
        queue.set_repeat(self.queue.repeat)  # режимы задают настройки, не снимок
        queue.set_shuffle(self.queue.shuffle)
        self.queue = queue
        track = queue.current
        assert track is not None
        self._pending_resume = (track.key, position) if position > 0 else None
        # Волну продолжает только тот же провайдер: догрузка идёт у основного.
        default = self._router.default if self._router is not None else None
        self._wave.active = wave and track.provider in (None, default)
        self.state.transition(PlayerStatus.STOPPED)

    @property
    def resume_position_ms(self) -> int:
        """Позиция восстановленного трека до первого Play, иначе 0."""
        pending, track = self._pending_resume, self.queue.current
        if pending is None or track is None or pending[0] != track.key:
            return 0
        return pending[1]

    def _capture_session(self, timeout: float = 0.0) -> Capture | None:
        """Снимок для записи; опрос mpv идёт вне замка."""
        acquired = self._lock.acquire(timeout=timeout) if timeout else self._lock.acquire(blocking=False)
        if not acquired:
            return None
        try:
            queue = self.queue.snapshot()
            track, token, status = self.queue.current, self._load_token, self.state.status
            position = self.resume_position_ms
            wave = self.wave_active
        finally:
            self._lock.release()
        if status in (PlayerStatus.PLAYING, PlayerStatus.PAUSED):
            position = self._position_snapshot()
            if self.queue.current is not track or self._load_token != token:
                return None  # пока спрашивали позицию, трек сменился
        return status.value, encode_session(queue, position, wave)

    # --- запуск -------------------------------------------------------
    @serialized
    def start_wave(self) -> Track | None:
        """Включить «Мою волну».

        Недоступный трек не останавливает сессию, даже если он первый:
        очередь идёт дальше тем же механизмом, что и автопереход (QA D-04).
        ``TrackUnavailable`` остаётся для пустой волны и для случая, когда не
        запустилось ничего — тогда состояние ``stopped``, overlay
        ``track_unavailable``, а причина уходит в события.
        """
        if self.state.status in (PlayerStatus.IDLE, PlayerStatus.STOPPED):
            self.state.transition(PlayerStatus.READY)
        tracks = self._wave.start()
        self._pending_resume = None
        if not tracks:
            raise TrackUnavailable("«Моя волна» не вернула треки")
        self._wave.active = True
        self.queue.clear()
        self.queue.extend(tracks)
        self.queue.jump(0)
        return self._start_session()

    @serialized
    def play_tracks(self, tracks: Iterable[Track], start: int = 0) -> Track | None:
        """Поставить треки в очередь и начать с позиции ``start``.

        Сбой разрешения потока не прерывает сессию на первом же треке:
        очередь пропускает его так же, как при автопереходе (QA D-04).
        Доменная ошибка остаётся только там, где продолжать нечем: пустой
        список, некорректный индекс и исчерпанный лимит последовательных
        отказов (состояние ``stopped`` с overlay ``track_unavailable``).
        """
        items = [track for track in tracks if track.available]
        if not items:
            raise TrackUnavailable("Нет доступных треков для воспроизведения")
        if not 0 <= start < len(items):
            raise PlayerError(f"Некорректный индекс старта: {start}")
        if self.state.status in (PlayerStatus.IDLE, PlayerStatus.STOPPED):
            self.state.transition(PlayerStatus.READY)
        self._pending_resume = None
        self._wave.active = False
        self.queue.clear()
        self.queue.extend(items)
        self.queue.jump(start)
        return self._start_session()

    def play_track(self, track: Track) -> Track | None:
        return self.play_tracks([track])

    # --- операции очереди (UI-02) -------------------------------------
    @property
    def wave_active(self) -> bool:
        return bool(self._wave.active)

    @serialized
    def enqueue(self, tracks: Iterable[Track]) -> int:
        """Добавить доступные треки в конец; возвращает, сколько добавлено."""
        items = [track for track in tracks if track.available]
        self.queue.extend(items)
        return len(items)

    @serialized
    def play_next(self, track: Track) -> int:
        """Поставить трек сразу после текущего; возвращает его позицию."""
        if not track.available:
            raise TrackUnavailable(f"Трек «{track.title}» недоступен")
        return self.queue.insert_next(track)

    @serialized
    def remove_at(self, position: int, expected_key: str) -> None:
        """Удалить трек с позиции; играющий трек удалить нельзя."""
        self._check_queue_slot(position, expected_key)
        if position == self.queue.position:
            raise PlayerError("Нельзя удалить текущий трек: сначала включите другой")
        self.queue.remove_at(position)

    @serialized
    def move(self, from_position: int, to_position: int, expected_key: str) -> None:
        """Переставить трек; ``expected_key`` — ключ трека на ``from_position``."""
        self._check_queue_slot(from_position, expected_key)
        if not 0 <= to_position < len(self.queue):
            raise PlayerError(STALE_QUEUE_MESSAGE)
        self.queue.move(from_position, to_position)

    @serialized
    def play_at(self, position: int, expected_key: str) -> Track | None:
        """Перейти к треку очереди и играть; недоступный трек пропускается (D-04)."""
        self._check_queue_slot(position, expected_key)
        if self.state.status in (PlayerStatus.IDLE, PlayerStatus.STOPPED):
            self.state.transition(PlayerStatus.READY)
        self._failures = 0  # действие пользователя — новый счёт отказов
        self._pending_resume = None
        self._send_feedback("skip")
        self.queue.jump(position)
        if self._play_current_or_skip() is not None:
            return None
        return self.current_track

    @serialized
    def clear_upcoming(self) -> int:
        """Удалить все треки после текущего; возвращает их число."""
        return self.queue.clear_upcoming()

    def queue_snapshot(self) -> QueueView:
        """Снимок очереди для GUI: не ждёт замок плеера.

        Окно зовёт его по таймеру из GUI-потока, а команда под замком может
        ждать сеть (разрешение потока). Если замок занят, отдаём последний
        согласованный снимок: устаревший вид безопасен, потому что каждая
        операция над позицией сверяет ``expected_key``.
        """
        if not self._lock.acquire(blocking=False):
            cached = self._queue_view
            if cached is not None:
                return cached
            return QueueView(self.queue.items, self.queue.position, self.wave_active)
        try:
            view = QueueView(
                items=self.queue.items,
                position=self.queue.position,
                wave_active=self.wave_active,
            )
            self._queue_view = view
            return view
        finally:
            self._lock.release()

    def _check_queue_slot(self, position: int, expected_key: str) -> None:
        """Отклонить операцию, если на позиции уже другой трек (устаревший снимок)."""
        items = self.queue.items
        if not 0 <= position < len(items) or items[position].key != expected_key:
            raise PlayerError(STALE_QUEUE_MESSAGE)

    # --- управление ---------------------------------------------------
    @serialized
    def play_current(self) -> Track | None:
        """Продолжить с текущего трека, не теряя очередь.

        Одна команда для окна, трея и системной панели (MPRIS): после Stop
        и на первом запуске Play запускает текущий трек очереди, а не
        ошибку и не очередь из одного трека. Пустая очередь — понятная
        ошибка, состояние при этом не меняется.
        """
        if self.state.status in (PlayerStatus.PLAYING, PlayerStatus.BUFFERING):
            return self.current_track
        if self.state.status is PlayerStatus.PAUSED:
            if getattr(self.backend, "is_running", True):
                self._memory_action("invalidate")
                self._outputs.follow()  # выбранный выход мог вернуться или пропасть
                self.backend.play()
                self.state.transition(PlayerStatus.PLAYING)
                self._emit(Resumed(track=self.current_track))
                return self.current_track
            # mpv умер на паузе, а событие падения уже обработано или
            # потеряно: продолжать некому, трек запускается заново с
            # последней известной позиции, а не ошибкой по кругу.
            self.dsp.invalidate()
            self._failures = 0
            position = self._position_snapshot()
            failure = None
            try:
                self._start_current(resume_ms=position)
            except NeuroWaveError as exc:
                failure = exc if not self._handle_failure(exc) else None
            if failure is not None:
                raise type(failure)("Не удалось запустить ни один трек") from failure
            return self.current_track
        if not self.queue.items:
            raise PlayerError("Очередь пуста — сначала выберите трек")
        if self.queue.current is None:
            self.queue.jump(0)
        if self.state.status in (PlayerStatus.IDLE, PlayerStatus.STOPPED):
            self.state.transition(PlayerStatus.READY)
        self._failures = 0  # действие пользователя — новый счёт отказов
        failure = self._play_current_or_skip()
        if failure is not None:
            raise type(failure)("Не удалось запустить ни один трек") from failure
        return self.current_track

    @serialized
    def pause(self) -> None:
        """Только пауза. Если музыка уже стоит (например, пропал выход), ничего не делает."""
        if self.state.status is not PlayerStatus.PLAYING:
            return
        self._memory_action("invalidate")
        self.backend.pause()
        self.state.transition(PlayerStatus.PAUSED)
        self._emit(Paused(track=self.current_track))

    @serialized
    def toggle_pause(self) -> PlayerStatus:
        if self.state.status is PlayerStatus.PLAYING:
            self.pause()
        else:
            # Пауза, Stop и первый запуск: главная кнопка продолжает с
            # текущего трека, а не выдаёт «Пауза недоступна».
            self.play_current()
        return self.state.status

    @serialized
    def update_settings(self, changes: Mapping[str, Any]) -> Settings:
        """Применить изменённые настройки страницы «Настройки».

        Только ключи ``UPDATABLE_SETTINGS``; всё проверяется на копии, и при
        любой ошибке (``ConfigError``) не применяется ничего.
        """
        candidate = checked_update(self.settings, changes)
        for key in changes:
            setattr(self.settings, key, getattr(candidate, key))
        return self.settings

    @serialized
    def set_volume(self, volume: int) -> int:
        requested = self.settings.clamp_volume(volume)
        self.settings.volume = requested
        applied = self._apply_volume_policy()
        self.backend.set_volume(applied)
        self._emit(VolumeChanged(volume=applied, requested=requested))
        return applied

    def _apply_volume_policy(self) -> int:
        """Вернуть безопасную громкость и один раз предупредить об ограничении.

        Пока в цепи нет проверенного лимитера, усиление выше 100 % не
        применяется: запись в настройках сохраняется, но фактический уровень
        ограничивается и пользователь узнаёт причину.
        """
        applied = self.settings.effective_volume()
        if applied != int(self.settings.volume) and not self._boost_notice_shown:
            self._boost_notice_shown = True
            self._emit(
                VolumeLimited(
                    requested=int(self.settings.volume),
                    applied=applied,
                    limit=SAFE_VOLUME,
                )
            )
        return applied

    @serialized
    def seek(self, position_ms: int) -> None:
        """Перемотать трек.

        Пока mpv загружает файл, бэкенд откладывает команду до готовности:
        сам mpv такой seek отклоняет (QA D-01). Сигнатура и семантика для
        вызывающего не меняются.
        """
        self._memory_action("invalidate")
        if self._pending_resume is not None and self.state.status is PlayerStatus.STOPPED:
            # Перемотка до первого Play: mpv ещё нечего перематывать.
            self._pending_resume = (self._pending_resume[0], max(0, int(position_ms)))
            return
        self._restored_offset_ms = min(self._restored_offset_ms, max(0, int(position_ms)))
        self.backend.seek(position_ms)

    @serialized
    def next_track(self, automatic: bool = False) -> Track | None:
        if not automatic:
            self._failures = 0  # действие пользователя — новый счёт отказов
        # Трек, продолженный с середины, пропускают, потому что уже слышали: это не нелюбовь.
        resumed = self._restored_offset_ms > 0
        self._memory_action("finish", Outcome.STOPPED if automatic or resumed else Outcome.USER_SKIP)
        self._pending_resume = None
        self._send_feedback("finished" if automatic else "skip")
        track = self.queue.next(automatic=automatic)
        if track is None and self._refill_wave(force=True):
            track = self.queue.next(automatic=automatic)
        if track is None:
            self._finish()
            return None
        if self._play_current_or_skip() is not None:
            return None
        # При отказе очередь могла уйти дальше: вернуть то, что играет.
        return self.current_track

    @serialized
    def previous_track(self) -> Track | None:
        """Предыдущий трек; отказ потока восстанавливается, как у ``next_track``."""
        with self._lock:
            self._pending_resume = None
            track = self.queue.previous()
            if track is None:
                return None
            self._failures = 0
            if self._play_current_or_skip() is not None:
                return None
            return self.current_track

    @serialized
    def stop(self) -> None:
        self._memory_action("finish", Outcome.STOPPED)
        self._pending_resume = None  # после Stop трек начинается сначала
        try:
            self.backend.stop()
        finally:
            # Зависший mpv убит по таймауту внутри stop: ошибка уйдёт
            # вызывающему, но состояние обязано стать «остановлен», а не
            # остаться в загрузке или воспроизведении мёртвого процесса.
            self._prefetcher.cancel()
            self.state.clear_overlay()
            if self.state.status is not PlayerStatus.STOPPED and self.state.can_transition(
                PlayerStatus.STOPPED
            ):
                self.state.transition(PlayerStatus.STOPPED)
            if not getattr(self.backend, "is_running", True):
                self.dsp.invalidate()
            self._emit(Stopped(track=self.current_track))

    def available_profiles(self) -> list[AudioProfile]:
        return self.profiles.all()

    @serialized
    def save_profile(self, profile: AudioProfile) -> AudioProfile:
        """Сохранить пользовательский профиль в настройках плеера."""
        existing = profile.id in self.profiles.custom
        saved = self.profiles.update(profile) if existing else self.profiles.add(profile)
        self.profiles.save(self.settings)
        return saved

    @serialized
    def delete_profile(self, profile_id: str) -> bool:
        removed = self.profiles.remove(profile_id)
        self.profiles.save(self.settings)
        if self.settings.dsp_profile == profile_id:
            self.settings.dsp_profile = "flat"
        return removed

    @serialized
    def set_dsp_profile(self, profile: AudioProfile | str) -> DspStatus:
        """Выбрать профиль звука: применить сейчас или сохранить до старта.

        В настройки попадает только профиль из реестра (или встроенный) —
        тот же, что в реестре. Несохранённый или изменённый черновик ведёт
        себя как предпросмотр: иначе после перезапуска `sync()` не найдёт его.
        """
        if isinstance(profile, AudioProfile):
            chosen = profile
            persist = self.profiles.get(profile.id) == profile
        else:
            chosen = self.profiles.get(profile) or resolve_profile(profile)
            persist = True
        if persist:
            self.settings.dsp_profile = chosen.id
        if getattr(self.backend, "is_running", False):
            return self.dsp.apply(chosen, persist=persist)
        # mpv ещё не запущен: не поднимаем процесс ради фильтра, но интерфейс
        # должен видеть выбранный профиль, а не предыдущий.
        return self.dsp.preselect(chosen)

    @serialized
    def preview_dsp_profile(self, profile: AudioProfile) -> DspStatus:
        """Послушать профиль, не меняя `settings.dsp_profile` (A/B в Sound Lab)."""
        if getattr(self.backend, "is_running", False):
            return self.dsp.apply(profile, persist=False)
        return self.dsp.preselect(profile)

    # --- аудиовыход ---------------------------------------------------
    def outputs(self) -> list[AudioOutput]:
        """Выходы с типами и кодеками; без запущенного mpv — только настройка."""
        return self._outputs.outputs()

    @serialized
    def set_output(self, device_id: str) -> AudioOutput:
        """Выбрать выход; проверка и откат — в :class:`OutputManager`."""
        self._memory_action("invalidate")
        return self._outputs.set_output(device_id)

    @serialized
    def set_dsp_mode(self, mode: str) -> DspStatus:
        from .audio.dsp_profiles import DspMode

        parsed = DspMode.parse(mode)
        if not getattr(self.backend, "is_running", False):
            self.settings.dsp_profile = (
                "flat" if parsed is DspMode.PURE else self.profiles.resolve(self.settings.dsp_profile).id
            )
            chosen = self.profiles.resolve(self.settings.dsp_profile)
            return self.dsp.preselect(chosen, parsed)
        return self.dsp.set_mode(parsed)

    def close(self) -> None:
        # Флаг без замка: запоздавший автопереход, ждущий замка, после
        # закрытия не должен заново поднять mpv.
        self._closed = True
        keeper, self._keeper = self._keeper, None
        captured = None
        if keeper is not None:
            keeper.stop()
            captured = self._capture_session(timeout=2.0)  # пока mpv жив
        try:
            self._output_watch.close()
            self.dsp.invalidate()
            self._prefetcher.close()
            self.backend.shutdown()
        finally:
            if keeper is not None and captured is not None:
                keeper.save(captured[1])
            self._memory_action("close")

    def _notify_dsp(self, event: str, payload: dict[str, Any]) -> None:
        parsed = parse_event(event, payload)
        if parsed is not None:
            self._emit(parsed)
            return
        # Неожиданное имя: отдаём слушателям как есть, поведение прежнее.
        log.warning("неизвестное событие DSP %r передано без типа", event)
        self._dispatch(event, payload)

    # --- внутреннее ---------------------------------------------------
    def _start_session(self) -> Track | None:
        """Запустить первый трек сессии, не останавливаясь на отказах.

        Возвращает фактически играющий трек. Если не запустилось ничего,
        поднимает доменную ошибку: состояние уже ``stopped``, overlay и
        события ``error``/``failed`` объясняют причину.
        """
        with self._lock:
            # Новая сессия: лимит последовательных отказов считается заново,
            # иначе исчерпанный лимит прошлой сессии блокировал бы старт.
            self._failures = 0
            failure = self._play_current_or_skip()
            if failure is not None:
                # Тип ошибки сохраняется: отказ mpv не выдаётся за
                # недоступность трека. Точная причина каждого шага уже ушла
                # в события; здесь важнее, что сессия не началась.
                raise type(failure)(
                    "Не удалось запустить ни один трек"
                ) from failure
            return self.current_track

    def _play_current_or_skip(self) -> NeuroWaveError | None:
        """Запустить текущий трек, а при отказе продолжить очередь.

        Единая точка восстановления для старта сессии, автоперехода и
        ``next_track``: ``None`` — трек играет, иначе последняя доменная
        ошибка. Рекурсия ограничена ``MAX_CONSECUTIVE_FAILURES``, поэтому
        перебор очереди конечен даже при repeat/shuffle.
        """
        with self._lock:
            try:
                self._start_current()
            except NeuroWaveError as exc:
                return None if self._handle_failure(exc) else exc
            return None

    def _start_current(
        self, *, resume_ms: int = 0, crash_retry: bool = False, paused: bool = False
    ) -> None:
        track = self.queue.current
        if track is None:
            raise PlayerError("Очередь пуста")
        if not track.available:
            raise TrackUnavailable(f"Трек «{track.title}» недоступен")
        if not crash_retry:
            # Обычный старт — новый трек или действие пользователя: бюджет
            # одного повтора после падения mpv считается заново.
            self._crash_retried = False
            self._crash_resume_ms = 0
            self._restored_offset_ms = self.resume_position_ms
            resume_ms = resume_ms or self._restored_offset_ms
        self._memory_action("finish", Outcome.FAILED if crash_retry else Outcome.STOPPED)
        self.state.transition(PlayerStatus.BUFFERING)
        self._current_quality = None
        url, from_cache = self._resolve_url(track)
        self._current_from_cache = from_cache
        quality = self._current_quality  # снимок: диспетчер может уже уйти вперёд
        self._load_token = (
            self.backend.load(url, resume_ms) if resume_ms > 0 else self.backend.load(url)
        )
        self.backend.set_volume(self._apply_volume_policy())
        # Фильтры и выход живут в mpv между треками, поэтому обычно no-op.
        # После падения mpv dsp.invalidate() уже сбросил подтверждение, и
        # sync() здесь применяет профиль заново в новом процессе.
        self.dsp.sync()
        self._outputs.sync()
        self.backend.play()
        self._output_watch.start()
        self.state.transition(PlayerStatus.PLAYING)
        if paused:
            # Падение на паузе не должно превращаться в громкий рестарт.
            self.backend.pause()
            self.state.transition(PlayerStatus.PAUSED)
        self._pending_resume = None
        self.state.clear_overlay(Overlay.TRACK_UNAVAILABLE)
        # Счётчик отказов здесь не сбрасывается: mpv принимает loadfile сразу,
        # а битая ссылка проявляется позже событием end-file/error (R-03).
        # Трек считается рабочим, когда доиграл или играл достаточно долго.
        self._started_at = time.monotonic()
        self._memory_action("begin", track)
        if self.store is not None and not crash_retry:
            # Повтор после падения — то же прослушивание, не новая запись.
            self._current_history_id = self.store.record_play(track)
        log.info(
            "играет %s%s%s",
            track.key,
            f" [{quality.label()}]" if quality else "",
            " (кеш)" if from_cache else "",
        )
        if not crash_retry:
            self._send_feedback("started")
        self._emit(TrackStarted(track=track, quality=quality, from_cache=from_cache))
        if paused:
            self._emit(Paused(track=track))
        if not crash_retry:
            # Музыка уже играет: сетевой запрос волны не задерживает старт трека.
            self._refill_wave()
            self._prefetch_next()

    def _resolve_url(self, track: Track) -> tuple[str, bool]:
        if self.cache is not None and self._cache_allowed(track):
            cached = self.cache.get(track.key)
            if cached is not None:
                self._emit(CacheHit(track=track))
                return str(cached), True
        stream = self._stream_url(track)
        self._current_quality = stream.quality
        return stream.url, False

    def _stream_url(self, track: Track) -> StreamInfo:
        """Ссылка у того провайдера, которому принадлежит трек."""
        if self._router is not None:
            return self._router.stream_url(track)
        return self.adapter.stream_url(track.id)

    def _cache_allowed(self, track: Track) -> bool:
        if self._router is not None:
            return self._router.cache_allowed(track)
        return True

    def _send_feedback(self, kind: str) -> None:
        """Обратная связь «Моей волне» по провайдеру трека; сбой не ломает звук.

        Для ``finished`` и ``skip`` передаётся, сколько секунд трек играл:
        без этого сервис не отличает пропуск на первой секунде от пропуска
        в конце (R-10).
        """
        if not self._wave.active or not self.settings.autoplay_wave_feedback:
            return
        if kind == "skip" and self._started_at is None:
            return  # восстановленный трек в этом запуске ещё не звучал
        track_key = self._current_id()
        if track_key is None:
            return
        played = self._played_seconds(kind) if kind in ("finished", "skip") else None
        self._wave.feedback(kind, track_key, played)

    def _wave_feedback_call(self, kind: str, track_key: str, played: float | None) -> None:
        """Отправить feedback тому, кто владеет волной: router или адаптер."""
        if self._router is not None:
            self._router.wave_feedback(kind, track_key, total_played_seconds=played)
        else:
            self.adapter.wave_feedback(kind, track_key, total_played_seconds=played)

    def _played_seconds(self, kind: str) -> float | None:
        """Сыгранное время: длительность для доигравшего, позиция для пропуска."""
        track = self.queue.current
        if kind == "finished" and track is not None and track.duration_ms:
            return round(track.duration_ms / 1000, 1)
        try:
            position = int(self.backend.position_ms())
        except Exception:
            log.debug("позиция для feedback не прочитана", exc_info=True)
            position = 0
        if position > 0:
            return round(position / 1000, 1)
        if self._started_at is None:
            return None
        return round(time.monotonic() - self._started_at, 1)

    # --- «Моя волна» ----------------------------------------------------
    def _fetch_wave(self, after: str | None = None) -> list[Track]:
        if self._router is not None:
            return self._router.wave_tracks(after=after) if after else self._router.wave_tracks()
        if after and accepts_keyword(self.adapter.wave_tracks, "after"):
            return self.adapter.wave_tracks(after=after)
        return self.adapter.wave_tracks()  # адаптер со старым контрактом без ``after``

    def _refill_wave(self, force: bool = False) -> bool:
        """Догрузить волну (см. :meth:`WaveSession.refill`)."""
        return self._wave.refill(self._current_id() if self.queue.current is not None else None, force=force)

    def _handle_failure(self, exc: NeuroWaveError) -> bool:
        """Обработать отказ запуска: посчитать, показать и перейти дальше.

        Возвращает ``True``, если очередь продолжилась и трек играет. Сюда
        приходят и стартовые отказы, и автопереходы — отдельной ветки логики
        для первого трека нет.
        """
        if not getattr(self.backend, "is_running", True):
            # mpv мёртв (падение или таймаут): фильтров в следующем процессе
            # нет, и статус DSP не должен оставаться «применён».
            self.dsp.invalidate()
        self._memory_action("finish", Outcome.FAILED)
        self._failures += 1
        log.warning(
            "отказ %s/%s: %s: %s",
            self._failures,
            MAX_CONSECUTIVE_FAILURES,
            type(exc).__name__,
            exc,
        )
        self._emit(PlaybackError(error=str(exc), kind=error_kind(exc)))
        self.state.set_overlay(Overlay.TRACK_UNAVAILABLE, str(exc))
        if self._failures >= MAX_CONSECUTIVE_FAILURES:
            self._emit(PlaybackFailed(error=str(exc), kind=error_kind(exc)))
            self._finish()
            return False
        if self.queue.next(automatic=True) is None:
            if not (self._refill_wave(force=True) and self.queue.next(automatic=True) is not None):
                self._finish()
                return False
        return self._play_current_or_skip() is None

    def _finish(self) -> None:
        self._memory_action("finish", Outcome.STOPPED)
        log.info("очередь завершена")
        try:
            self.backend.stop()
        except NeuroWaveError as exc:
            # Зависший mpv уже убит по таймауту внутри stop. Очередь всё
            # равно завершена: состояние не застревает в загрузке.
            log.warning("остановка аудиовыхода не удалась: %s", exc)
        finally:
            self._current_quality = None
            if self.state.status is not PlayerStatus.STOPPED and self.state.can_transition(
                PlayerStatus.STOPPED
            ):
                self.state.transition(PlayerStatus.STOPPED)
            if not getattr(self.backend, "is_running", True):
                self.dsp.invalidate()
            self._emit(QueueFinished(track=self.queue.current))

    def _handle_end(self, reason: str = "eof", token: Any = None) -> None:
        """Конец текущего файла по данным аудиовыхода.

        ``eof`` — трек доиграл. ``error`` (mpv не смог открыть или дочитать
        поток) — отказ трека и считается так же, как отказ запуска.
        ``crash`` (процесс mpv упал или убит по таймауту) — не отказ трека:
        тот же трек один раз возвращается с той же позиции в новом mpv, с
        заново применённым профилем звука. Повторное падение подряд уже
        считается отказом, и при ``MAX_CONSECUTIVE_FAILURES`` очередь
        останавливается, а не крутится бесконечно (R-03, R-04).

        ``token`` — идентификатор загрузки, к которой относится событие. Если
        пользователь успел переключить трек, событие устарело и очередь не
        двигается: иначе ручной «следующий» и запоздавший eof пропускали трек.
        """
        with self._lock:
            if self._closed:
                return
            if token is not None and self._load_token is not None and token != self._load_token:
                return
            if self.state.status not in (PlayerStatus.PLAYING, PlayerStatus.BUFFERING, PlayerStatus.PAUSED):
                return
            if reason == "eof":
                self._failures = 0
                self._output_proven = True
                self._memory_action("finish", Outcome.FINISHED)
                self._mark_finished()
                self.next_track(automatic=True)
                return
            self._memory_action("finish", Outcome.FAILED)
            track = self.queue.current
            position = self._position_snapshot()
            played_enough = position - self._restored_offset_ms >= PLAYED_ENOUGH_SECONDS * 1000
            if played_enough:
                self._failures = 0
                self._output_proven = True
            title = track.title if track is not None else "трек"
            if reason == "crash":
                # Фильтров в новом mpv нет: честно сбросить подтверждение,
                # sync() при повторном старте применит профиль заново.
                self.dsp.invalidate()
                error = PlayerError(f"Аудиовыход mpv завершился во время «{title}»")
                if self._crash_retried and position >= self._crash_resume_ms + (
                    PLAYED_ENOUGH_SECONDS * 1000
                ):
                    # После повтора трек реально играл: это новое падение,
                    # а не тот же бесконечный цикл.
                    self._crash_retried = False
                if not self._crash_retried and track is not None:
                    self._crash_retried = True
                    self._crash_resume_ms = position
                    self._failures += 1
                    log.warning(
                        "mpv упал во время «%s», повторяю трек с %s мс",
                        title,
                        position,
                    )
                    self._emit(PlaybackError(error=str(error), kind=error_kind(error)))
                    self.state.set_overlay(Overlay.TRACK_UNAVAILABLE, str(error))
                    try:
                        self._start_current(
                            resume_ms=position,
                            crash_retry=True,
                            paused=self.state.status is PlayerStatus.PAUSED,
                        )
                    except NeuroWaveError as exc:
                        # Повтор не запустился (нет звукового сервера и т.п.):
                        # дальше обычная логика отказов, без пропуска кеша.
                        self._handle_failure(exc)
                    return
                self._send_feedback("skip")
                self._handle_failure(error)
                return
            if (
                self._current_from_cache
                and track is not None
                and self.cache is not None
                and self._output_proven
                and not played_enough
            ):
                # Файл кеша удаляется, только когда виноват именно он: выход
                # доказанно работает, а файл не открывается. Без звукового
                # сервера или после реального прослушивания исправный файл
                # не трогаем.
                self.cache.discard(track.key)
            self._send_feedback("skip")
            self._handle_failure(
                TrackUnavailable(f"Не удалось воспроизвести «{title}»: поток недоступен")
            )

    def _on_output_lost(self) -> None:
        """Выход, на котором играла музыка, исчез: пауза (поток слежения).

        Замок может быть занят сетевым запросом следующего трека, поэтому
        тишина ставится сразу, а состояние обновляется уже под замком.
        """
        active = (PlayerStatus.PLAYING, PlayerStatus.BUFFERING)
        if not self.settings.pause_on_output_loss or self.state.status not in active:
            return
        try:
            self.backend.pause()
        except NeuroWaveError as exc:
            log.warning("пауза после отключения выхода не удалась: %s", exc)
        with self._lock:
            if self._closed or self.state.status is not PlayerStatus.PLAYING:
                return
            try:
                self.backend.pause()
            except NeuroWaveError as exc:
                log.warning("пауза после отключения выхода не удалась: %s", exc)
                return
            self._memory_action("invalidate")
            self.state.transition(PlayerStatus.PAUSED)
            self._emit(Paused(track=self.current_track))
            self._emit(OutputLost())
            self._outputs.follow()

    def _mark_finished(self) -> None:
        """Отметить в истории, что трек дослушан (поле history.finished)."""
        if self.store is None or self._current_history_id is None:
            return
        mark = getattr(self.store, "mark_finished", None)
        if mark is None:
            return
        try:
            mark(self._current_history_id)
        except Exception:
            log.debug("история: отметка «дослушан» не записана", exc_info=True)

    def _position_snapshot(self) -> int:
        """Позиция трека, включая случай мёртвого mpv.

        Упавший процесс на опрос не отвечает, поэтому берётся максимум из
        живого опроса и последней известной бэкенду позиции.
        """
        position = 0
        try:
            position = int(self.backend.position_ms())
        except Exception:
            log.debug("позиция не прочитана", exc_info=True)
        last = getattr(self.backend, "last_position_ms", None)
        if isinstance(last, (int, float)) and not isinstance(last, bool):
            position = max(position, int(last))
        return max(0, position)

    def _played_enough(self) -> bool:
        """Играл ли трек реально, по позиции, а не по времени с запуска."""
        return self._position_snapshot() >= PLAYED_ENOUGH_SECONDS * 1000

    def _current_id(self) -> str | None:
        """С ``router`` — квалифицированный ключ, иначе сырой id адаптера."""
        track = self.queue.current
        if track is None:
            return None
        return track.key if self._router is not None else track.id

    def _prefetch_next(self) -> None:
        self._prefetcher.schedule(self.queue.preview_next())

    def _emit(self, event: PlayerEvent) -> None:
        self._dispatch(event.name.value, event.payload())

    def _dispatch(self, name: str, payload: dict[str, Any]) -> None:
        for listener in list(self._listeners):
            try:
                listener(name, payload)
            except Exception:
                log.exception("слушатель упал на событии %s", name)
