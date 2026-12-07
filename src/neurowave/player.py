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
from typing import Any, Callable, Iterable, Protocol, TypeVar

from .audio.backend import AudioBackend
from .audio.dsp_controller import DspController, DspStatus
from .audio.devices import AudioOutput, build_outputs, classify, probe_default_sink, probe_sinks
from .audio.dsp_profiles import AudioProfile, resolve_profile
from .audio.profile_store import ProfileRegistry
from .config import SAFE_VOLUME, Settings
from .domain import Quality, StreamInfo, Track
from .events import (
    CacheHit,
    OutputChanged,
    Paused,
    PlaybackError,
    PlaybackFailed,
    PlayerEvent,
    Prefetched,
    QueueFinished,
    Resumed,
    Stopped,
    TrackStarted,
    VolumeChanged,
    VolumeLimited,
    WaveExtended,
    WaveRefillFailed,
    parse_event,
)
from .errors import NeuroWaveError, PlayerError, TrackUnavailable
from .providers.router import ProviderRouter, accepts_keyword
from .queue import Queue
from .state import Overlay, PlayerStateMachine, PlayerStatus
from .storage.cache import MediaCache, download_to_cache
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

MAX_CONSECUTIVE_FAILURES = 2
#: Трек, проигравший дольше этого, считается рабочим: его поздний обрыв
#: (сеть, CDN) начинает новый счёт отказов, а не продолжает старый.
PLAYED_ENOUGH_SECONDS = 10.0
#: Волна догружается, когда впереди осталось не больше стольких треков.
WAVE_REFILL_THRESHOLD = 1
#: Сколько последних треков волны не повторять при догрузке.
WAVE_DEDUP_WINDOW = 30
#: Сколько сыгранных треков волны держать в очереди (для «назад»).
WAVE_KEEP_PLAYED = 50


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
        self._prefetch_enabled = prefetch and cache is not None
        self._prefetch_thread: threading.Thread | None = None
        self._failures = 0
        self._wave_active = False
        # Автопереход идёт из потока аудиособытий, а команды — из CLI/MPRIS.
        # Старт трека должен выполняться целиком, иначе события перепутаются.
        self._lock = threading.RLock()
        self._current_history_id: int | None = None
        self._current_quality: Quality | None = None
        self._current_from_cache = False
        # Идентификатор загрузки, который вернул аудиовыход: по нему конец
        # файла прошлого трека отличается от конца текущего.
        self._load_token: Any = None
        self._closed = False
        self._started_at: float | None = None
        self._boost_notice_shown = False
        backend.on_end = self._handle_end
        self.profiles = ProfileRegistry.from_settings(self.settings)
        self.dsp = dsp if dsp is not None else DspController(
            backend, settings=self.settings, listener=self._notify_dsp, registry=self.profiles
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
        tracks = self._fetch_wave()
        if not tracks:
            raise TrackUnavailable("«Моя волна» не вернула треки")
        self._wave_active = True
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
        self._wave_active = False
        self.queue.clear()
        self.queue.extend(items)
        self.queue.jump(start)
        return self._start_session()

    def play_track(self, track: Track) -> Track | None:
        return self.play_tracks([track])

    # --- управление ---------------------------------------------------
    @serialized
    def toggle_pause(self) -> PlayerStatus:
        if self.state.status is PlayerStatus.PLAYING:
            self.backend.pause()
            self.state.transition(PlayerStatus.PAUSED)
            self._emit(Paused(track=self.current_track))
        elif self.state.status is PlayerStatus.PAUSED:
            self.backend.play()
            self.state.transition(PlayerStatus.PLAYING)
            self._emit(Resumed(track=self.current_track))
        else:
            raise PlayerError(f"Пауза недоступна в состоянии {self.state.status.value}")
        return self.state.status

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
        self.backend.seek(position_ms)

    @serialized
    def next_track(self, automatic: bool = False) -> Track | None:
        if not automatic:
            self._failures = 0  # действие пользователя — новый счёт отказов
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
            track = self.queue.previous()
            if track is None:
                return None
            self._failures = 0
            if self._play_current_or_skip() is not None:
                return None
            return self.current_track

    @serialized
    def stop(self) -> None:
        self.backend.stop()
        self.state.clear_overlay()
        if self.state.status is not PlayerStatus.STOPPED:
            self.state.transition(PlayerStatus.STOPPED)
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
        """Выбрать профиль звука: применить сейчас или сохранить до старта."""
        chosen = (
            profile
            if isinstance(profile, AudioProfile)
            else (self.profiles.get(profile) or resolve_profile(profile))
        )
        self.settings.dsp_profile = chosen.id
        if getattr(self.backend, "is_running", False):
            return self.dsp.apply(chosen)
        # mpv ещё не запущен: не поднимаем процесс ради фильтра, но интерфейс
        # должен видеть выбранный профиль, а не предыдущий.
        self.dsp.status = DspStatus(profile=chosen, mode=chosen.mode, graph=None, confirmed=False)
        return self.dsp.status

    # --- аудиовыход ---------------------------------------------------
    def outputs(self) -> list[AudioOutput]:
        """Выходы с типами и кодеками; без запущенного mpv — только настройка."""
        running = bool(getattr(self.backend, "is_running", False))
        devices = self.backend.audio_devices() if running else []
        current = self.backend.audio_device() if running else None
        return build_outputs(
            devices, probe_sinks(), current or (self.settings.audio_output or None), probe_default_sink()
        )

    @serialized
    def set_output(self, device_id: str) -> AudioOutput:
        """Выбрать выход. Несуществующий id отвергается до отправки в mpv.

        mpv молча принимает любой id и продолжает играть «в никуда», поэтому
        проверка по списку обязательна — иначе пользователь думает, что звук
        переключился.
        """
        device_id = (device_id or "auto").strip()
        running = bool(getattr(self.backend, "is_running", False))
        available = self.backend.audio_devices() if running else []
        known = {str(item.get("name")) for item in available if isinstance(item, dict)}
        if known and device_id not in known:
            options = ", ".join(sorted(known))
            raise PlayerError(f"Нет такого аудиовыхода: {device_id}. Доступны: {options}")
        previous = self.settings.audio_output
        self.settings.audio_output = device_id
        if not running:
            return AudioOutput(id=device_id, name=device_id, kind=classify(device_id), current=True)
        try:
            self.backend.set_audio_device(device_id)
            actual = self.backend.audio_device()
            if actual is not None and actual != device_id:
                raise PlayerError(f"mpv оставил другой выход: {actual}")
        except PlayerError:
            self.settings.audio_output = previous
            if previous:
                try:
                    self.backend.set_audio_device(previous)
                except PlayerError:
                    pass
            raise
        chosen = next((item for item in self.outputs() if item.id == device_id), None)
        output = chosen or AudioOutput(id=device_id, name=device_id, kind=classify(device_id), current=True)
        self._emit(OutputChanged(output=output.to_dict()))
        return output

    def _sync_output(self) -> None:
        """Применить сохранённый выход. Исчезнувшее устройство не ломает звук."""
        desired = (self.settings.audio_output or "").strip()
        if not desired or desired == "auto":
            return
        if self.backend.audio_device() == desired:
            return
        known = {str(item.get("name")) for item in self.backend.audio_devices() if isinstance(item, dict)}
        if desired not in known:
            return
        try:
            self.backend.set_audio_device(desired)
        except PlayerError:
            pass

    @serialized
    def set_dsp_mode(self, mode: str) -> DspStatus:
        from .audio.dsp_profiles import DspMode

        parsed = DspMode.parse(mode)
        if not getattr(self.backend, "is_running", False):
            self.settings.dsp_profile = (
                "flat" if parsed is DspMode.PURE else self.profiles.resolve(self.settings.dsp_profile).id
            )
            chosen = self.profiles.resolve(self.settings.dsp_profile)
            self.dsp.status = DspStatus(profile=chosen, mode=parsed)
            return self.dsp.status
        return self.dsp.set_mode(parsed)

    def close(self) -> None:
        # Флаг без замка: запоздавший автопереход, ждущий замка, после
        # закрытия не должен заново поднять mpv.
        self._closed = True
        try:
            self.dsp.invalidate()
            self.backend.shutdown()
        finally:
            if self.store is not None:
                self.store.save_queue(self.queue.snapshot())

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

    def _start_current(self) -> None:
        track = self.queue.current
        if track is None:
            raise PlayerError("Очередь пуста")
        if not track.available:
            raise TrackUnavailable(f"Трек «{track.title}» недоступен")
        self.state.transition(PlayerStatus.BUFFERING)
        self._current_quality = None
        url, from_cache = self._resolve_url(track)
        self._current_from_cache = from_cache
        quality = self._current_quality  # снимок: диспетчер может уже уйти вперёд
        self._load_token = self.backend.load(url)
        self.backend.set_volume(self._apply_volume_policy())
        # Фильтры и выход живут в mpv между треками, поэтому обычно no-op.
        self.dsp.sync()
        self._sync_output()
        self.backend.play()
        self.state.transition(PlayerStatus.PLAYING)
        self.state.clear_overlay(Overlay.TRACK_UNAVAILABLE)
        # Счётчик отказов здесь не сбрасывается: mpv принимает loadfile сразу,
        # а битая ссылка проявляется позже событием end-file/error (R-03).
        # Трек считается рабочим, когда доиграл или играл достаточно долго.
        self._started_at = time.monotonic()
        if self.store is not None:
            self._current_history_id = self.store.record_play(track)
        log.info(
            "играет %s%s%s",
            track.key,
            f" [{quality.label()}]" if quality else "",
            " (кеш)" if from_cache else "",
        )
        self._send_feedback("started")
        self._emit(TrackStarted(track=track, quality=quality, from_cache=from_cache))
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
        if not self._wave_active:
            return
        track_key = self._current_id()
        if track_key is None:
            return
        played = self._played_seconds(kind) if kind in ("finished", "skip") else None
        try:
            if self._router is not None:
                self._router.wave_feedback(kind, track_key, total_played_seconds=played)
            else:
                self.adapter.wave_feedback(kind, track_key, total_played_seconds=played)
        except Exception:
            log.debug("feedback волны %s для %s не отправлен", kind, track_key, exc_info=True)
            return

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
        """Догрузить волну, пока очередь не закончилась (R-01).

        Возвращает ``True``, если в очередь добавились треки. Сбой сети не
        останавливает текущий трек: следующая попытка будет на следующем
        переходе.
        """
        if not self._wave_active:
            return False
        if not force and len(self.queue.upcoming) > WAVE_REFILL_THRESHOLD:
            return False
        current = self.queue.current
        after = self._current_id() if current is not None else None
        try:
            tracks = self._fetch_wave(after)
        except Exception as exc:
            log.warning("волна не догрузилась: %s: %s", type(exc).__name__, exc)
            self._emit(WaveRefillFailed(error=str(exc)))
            return False
        items = self.queue.items
        position = max(self.queue.position, 0)
        recent = {track.key for track in items[max(0, position - WAVE_DEDUP_WINDOW) :]}
        fresh: list[Track] = []
        for track in tracks:
            if track.available and track.key not in recent:
                recent.add(track.key)
                fresh.append(track)
        if not fresh:
            return False
        self.queue.extend(fresh)
        self.queue.trim_played(WAVE_KEEP_PLAYED)
        log.info("волна догружена: +%s треков, в очереди %s", len(fresh), len(self.queue))
        self._emit(WaveExtended(count=len(fresh)))
        return True

    def _handle_failure(self, exc: NeuroWaveError) -> bool:
        """Обработать отказ запуска: посчитать, показать и перейти дальше.

        Возвращает ``True``, если очередь продолжилась и трек играет. Сюда
        приходят и стартовые отказы, и автопереходы — отдельной ветки логики
        для первого трека нет.
        """
        self._failures += 1
        log.warning(
            "отказ %s/%s: %s: %s",
            self._failures,
            MAX_CONSECUTIVE_FAILURES,
            type(exc).__name__,
            exc,
        )
        self._emit(PlaybackError(error=str(exc)))
        self.state.set_overlay(Overlay.TRACK_UNAVAILABLE, str(exc))
        if self._failures >= MAX_CONSECUTIVE_FAILURES:
            self._emit(PlaybackFailed(error=str(exc)))
            self._finish()
            return False
        if self.queue.next(automatic=True) is None:
            if not (self._refill_wave(force=True) and self.queue.next(automatic=True) is not None):
                self._finish()
                return False
        return self._play_current_or_skip() is None

    def _finish(self) -> None:
        log.info("очередь завершена")
        self.backend.stop()
        self._current_quality = None
        if self.state.status is not PlayerStatus.STOPPED:
            self.state.transition(PlayerStatus.STOPPED)
        self._emit(QueueFinished(track=self.queue.current))

    def _handle_end(self, reason: str = "eof", token: Any = None) -> None:
        """Конец текущего файла по данным аудиовыхода.

        ``eof`` — трек доиграл. ``error`` (mpv не смог открыть или дочитать
        поток) и ``crash`` (процесс mpv упал) — это отказы: они считаются
        так же, как отказ запуска, и при ``MAX_CONSECUTIVE_FAILURES`` подряд
        очередь останавливается, а не крутится бесконечно (R-03, R-04).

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
                self._mark_finished()
                self.next_track(automatic=True)
                return
            track = self.queue.current
            if self._played_enough():
                self._failures = 0
            if self._current_from_cache and track is not None and self.cache is not None:
                # Испорченный файл кеша не должен ломать трек при следующем запуске.
                self.cache.discard(track.key)
            self._send_feedback("skip")
            title = track.title if track is not None else "трек"
            if reason == "crash":
                error: NeuroWaveError = PlayerError(f"Аудиовыход mpv завершился во время «{title}»")
            else:
                error = TrackUnavailable(f"Не удалось воспроизвести «{title}»: поток недоступен")
            self._handle_failure(error)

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

    def _played_enough(self) -> bool:
        if self._started_at is None:
            return False
        return time.monotonic() - self._started_at >= PLAYED_ENOUGH_SECONDS

    def _current_id(self) -> str | None:
        """С ``router`` — квалифицированный ключ, иначе сырой id адаптера."""
        track = self.queue.current
        if track is None:
            return None
        return track.key if self._router is not None else track.id

    def _prefetch_next(self) -> None:
        cache = self.cache  # присваивается один раз в __init__; локальная копия — для сужения Optional
        if not self._prefetch_enabled or cache is None:
            return
        if self._prefetch_thread is not None and self._prefetch_thread.is_alive():
            return
        upcoming = self.queue.preview_next()
        if upcoming is None or not self._cache_allowed(upcoming):
            return
        if cache.has(upcoming.key):
            return

        def worker() -> None:
            try:
                stream = self._stream_url(upcoming)
                download_to_cache(cache, upcoming.key, stream.url, timeout=20.0)
                self._emit(Prefetched(track=upcoming))
            except Exception as exc:
                # Предзагрузка необязательна: пользователю не показываем, в журнал — да.
                log.debug("предзагрузка %s не удалась: %s: %s", upcoming.key, type(exc).__name__, exc)
                return

        self._prefetch_thread = threading.Thread(target=worker, daemon=True)
        self._prefetch_thread.start()

    def _emit(self, event: PlayerEvent) -> None:
        self._dispatch(event.name.value, event.payload())

    def _dispatch(self, name: str, payload: dict[str, Any]) -> None:
        for listener in list(self._listeners):
            try:
                listener(name, payload)
            except Exception:
                log.exception("слушатель упал на событии %s", name)
