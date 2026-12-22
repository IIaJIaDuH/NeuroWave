# WO-16. Разгрузить `PlayerService` (A-4)

> **Выполнено** (декабрь 2026). Исполнение шло в два захода (первый
> исполнитель остановлен на шаге 4, второй проверил сделанное и закончил).
> Отклонение от плана: ошибки трея ловит обёртка вокруг действия, а не
> `on_error` диспетчера — так они доходят и при переданном снаружи
> диспетчере. `player.py`: 752 → 649 строк.

Ревью: [REVIEW-2026-12-07.md](../REVIEW-2026-12-07.md), разделы A-4 и 7.4.

## Цель

`PlayerService` (752 строки) остаётся оркестратором с единым замком, а три
обособленные обязанности уходят в отдельные классы без Qt и без mpv:

| Класс | Модуль | Что забирает из `player.py` |
|---|---|---|
| `WaveSession` | `src/neurowave/playback/wave.py` | `_wave_active`, `_fetch_wave`, `_refill_wave`, отправку feedback |
| `Prefetcher` | `src/neurowave/playback/prefetch.py` | `_prefetch_next`, `_prefetch_thread`; **новое:** отмена устаревшей загрузки |
| `OutputManager` | `src/neurowave/playback/outputs.py` | `outputs`, `set_output`, `_sync_output` |

Плюс:

- `DspController.preselect(profile, mode=None)` вместо присваивания
  `self.dsp.status = …` в `set_dsp_profile` и `set_dsp_mode`.
- Трей отправляет команды через `CommandDispatcher`, как окно, и больше не
  вызывает плеер из Qt-потока.
- В `ARCHITECTURE.md` описаны настоящие роли диспетчера и замка плеера.

**Поведение снаружи не меняется**:

- те же события в том же порядке;
- тот же вывод CLI, байт в байт;
- те же публичные методы и атрибуты `PlayerService` (`outputs`,
  `set_output`, `set_dsp_profile`, `set_dsp_mode`, `dsp`, `profiles`, `queue`,
  `cache` и др.).

Единственное намеренное изменение: предзагрузка теперь отменяется при смене
трека, и после этого следующий трек предзагружается.

## Правила для исполнителя

1. Сначала тест, потом код. Новые тесты должны падать до изменения.
2. Не коммитить и не пушить: проверку и коммит делает оркестратор.
3. Не менять `tests/cli_snapshot.json`. Существующие тесты не переписывать.
   Если тест обращается к внутренности, которая переехала, остановиться и
   описать это в отчёте, а не подгонять тест.
4. Сообщения пользователю — на русском. В логи не попадают токены и тела
   ответов.
5. Новые модули `playback/*` входят в **строгий** уровень mypy. Добавить
   `"neurowave.playback.*"` в список строгих модулей в `pyproject.toml`,
   рядом с `neurowave.net.*`. `python3 -m mypy` должен остаться зелёным.
6. Не трогать провайдеров, CLI-команды (кроме случаев, описанных ниже), UI
   окна, `cli_snapshot.json`.

## Шаги

### Шаг 1. `DspController.preselect`

Файл `src/neurowave/audio/dsp_controller.py`.

```python
def preselect(self, profile: AudioProfile, mode: DspMode | None = None) -> DspStatus:
    """Запомнить выбор, пока mpv не запущен: без IPC и без событий.

    Интерфейс сразу видит выбранный профиль; применится он при старте
    трека через ``sync()``.
    """
```

- Записывает
  `self.status = DspStatus(profile=profile, mode=mode or profile.mode, graph=None, confirmed=False)`
  и возвращает его.
- `settings.dsp_profile` не трогает: это по-прежнему делает плеер, как
  сейчас.
- `_verified`, `_graph` и `_last_attempt` не трогает, чтобы следующий
  `sync()` вёл себя как сейчас.

В `player.py` заменить две записи `self.dsp.status = DspStatus(...)` на
`return self.dsp.preselect(...)`:

- в `set_dsp_profile` — `preselect(chosen)`;
- в `set_dsp_mode` — `preselect(chosen, parsed)`.

Значения полей должны совпасть с нынешними. Сейчас в `set_dsp_mode` не
передаются `graph` и `confirmed`, но по умолчанию у `DspStatus` они те же
`None`/`False`: проверить по dataclass.

Тесты в `tests/test_dsp_runtime.py` или в новом `tests/test_player_split.py`:

- `preselect` не вызывает backend (в фейке нет IPC-вызовов) и не шлёт
  событий;
- статус после `player.set_dsp_profile("hifi")` без запущенного mpv совпадает
  с прежним;
- архитектурный тест: в `src/neurowave` нет `dsp.status =` вне
  `audio/dsp_controller.py`, по grep текста модулей.

### Шаг 2. `OutputManager`

Файл `src/neurowave/playback/outputs.py` (и `playback/__init__.py`).

```python
class OutputManager:
    def __init__(self, backend: AudioBackend, settings: Settings,
                 emit: Callable[[PlayerEvent], None]) -> None: ...
    def outputs(self) -> list[AudioOutput]: ...
    def set_output(self, device_id: str) -> AudioOutput: ...
    def sync(self) -> None: ...   # бывший _sync_output
```

- Тела методов переносятся **без изменений логики**.
- `probe_sinks` и `probe_default_sink` импортируются там же, где сейчас в
  `player.py`. Проверить, не патчат ли тесты `neurowave.player.probe_sinks`
  (`grep -rn "probe_sinks\|probe_default_sink" tests`).
  - Если патчат — `OutputManager` должен читать эти функции через модуль
    `player` или принимать их параметрами. Тесты не трогать.
  - Простейший безопасный вариант: в `playback/outputs.py` вызывать
    `outputs_module.probe_sinks()` через импорт модуля и проверить, что тесты
    зелёные. Выбор описать в отчёте.
- В `PlayerService`:
  - `self._outputs = OutputManager(backend, self.settings, self._emit)`;
  - `outputs()` делегирует напрямую;
  - `set_output()` остаётся `@serialized` и делегирует;
  - `_start_current` вызывает `self._outputs.sync()`.
- Тесты `OutputManager` без плеера, на фейковом backend:
  - неизвестный id отвергается до `set_audio_device`;
  - при отказе mpv выход откатывается;
  - `sync()` молчит, если устройство исчезло.

  Можно взять сценарии из `tests/test_devices.py` и прогнать их на классе
  напрямую.

### Шаг 3. `WaveSession`

Файл `src/neurowave/playback/wave.py`.

```python
class WaveSession:
    def __init__(
        self,
        queue: Callable[[], Queue],          # плеер может держать другую очередь в тестах
        fetch: Callable[[str | None], list[Track]],
        send_feedback: Callable[[str, str, float | None], None],
        emit: Callable[[PlayerEvent], None],
    ) -> None: ...
    active: bool                         # бывший _wave_active
    def start(self) -> list[Track]: ...  # fetch(None); пустой список — решает плеер
    def refill(self, current_id: str | None, force: bool = False) -> bool: ...
    def feedback(self, kind: str, track_key: str | None, played: float | None) -> None: ...
```

- `refill` переносит `_refill_wave` без изменений: порог
  `WAVE_REFILL_THRESHOLD`, окно дедупликации `WAVE_DEDUP_WINDOW`,
  `trim_played(WAVE_KEEP_PLAYED)`, события `WaveRefillFailed` и
  `WaveExtended`, те же тексты в логах.
  - Константы остаются доступными как `neurowave.player.WAVE_*`.
  - Если тесты их импортируют из `player`, там нужен реэкспорт.
- `feedback` ничего не делает при `active == False` или `track_key is None`.
  Исключение из `send_feedback` гасится с `log.debug`, как сейчас.
- Роутинг «router или adapter» и `accepts_keyword(..., "after")` остаются в
  `PlayerService._fetch_wave` и в новом методе
  `PlayerService._wave_feedback_call(kind, key, played)`. Плеер передаёт их в
  `WaveSession` как `fetch` и `send_feedback`. Так `WaveSession` не знает о
  провайдерах.
- `_played_seconds` и `_current_id` остаются в плеере: им нужны backend и
  router. Плеер вычисляет `played` до вызова `feedback`, только для
  `finished` и `skip`, как сейчас. Порядок вызовов в `_send_feedback`:
  1. `if not self._wave.active: return`;
  2. `key = self._current_id()`;
  3. `played = ...`;
  4. `self._wave.feedback(kind, key, played)`.

  Позиция не должна читаться у backend, когда волна выключена: сейчас
  `_played_seconds` не вызывается при неактивной волне.
- Заменить в `player.py` все `self._wave_active` на `self._wave.active`
  (`start_wave`, `play_tracks`) и `self._refill_wave(...)` на
  `self._wave.refill(self._current_id() if self.queue.current is not None else None, force=...)`.
  Лучше оставить в плеере тонкий `_refill_wave(force=False)`, который
  делегирует.
- Тесты `WaveSession` без плеера:
  - порог;
  - дедупликация;
  - событие при сбое сети;
  - `feedback` при `active=False` не вызывает `send_feedback`.

  Существующий `tests/test_wave_session.py` должен проходить без изменений.

### Шаг 4. `Prefetcher` с отменой

#### 4a. Отмена в `download_to_cache`

Файл `src/neurowave/storage/cache.py`.

- Новый необязательный параметр `cancel: threading.Event | None = None`.
- Перед каждым `response.read` и после цикла: если `cancel` взведён —
  `raise CacheCancelled("Загрузка в кеш отменена")`.
- `class CacheCancelled(CacheError)` объявить в `storage/cache.py`.
- Временный файл удаляется уже существующей веткой `except BaseException`.
- Без `cancel` поведение прежнее. Тест: отмена до первого чанка и посреди
  загрузки, на локальном HTTP-сервере, как в `tests/test_cache.py`.
  Проверить, что временный файл удалён, ключа в кеше нет и **сервер закрыт**
  (`with`/`shutdown`, без нового `ResourceWarning`).

#### 4b. Класс `Prefetcher`

Файл `src/neurowave/playback/prefetch.py`.

```python
class Prefetcher:
    def __init__(
        self,
        cache: MediaCache | None,
        stream_url: Callable[[Track], StreamInfo],
        cache_allowed: Callable[[Track], bool],
        emit: Callable[[PlayerEvent], None],
        enabled: bool = True,
        download: Callable[..., Path] = download_to_cache,  # для тестов
    ) -> None: ...
    def schedule(self, track: Track | None) -> None: ...
    def cancel(self) -> None: ...
    @property
    def pending_key(self) -> str | None: ...   # ключ живой загрузки или None
    def close(self, timeout: float = 1.0) -> None: ...  # cancel + join с таймаутом
```

Правила `schedule(track)`, все под собственным `threading.Lock`
(`Prefetcher`):

1. Выключен, нет кеша, `track is None`, `not cache_allowed(track)` или
   `cache.has(track.key)`: отменить живую загрузку, **если её ключ не равен
   `track.key`**, и выйти.
2. Живая загрузка того же ключа — ничего не делать (не перезапускать).
3. Живая загрузка другого ключа — `event.set()`, не ждать (не `join`: поток
   может висеть в `urlopen` до таймаута). Затем запустить новую.
4. Новая загрузка: `threading.Event`, daemon-поток с рабочей функцией:
   - `stream = stream_url(track)`;
   - если `event.is_set()` — выйти без загрузки;
   - `download(cache, track.key, stream.url, timeout=20.0, cancel=event)`;
   - событие `Prefetched(track=track)` только если `event` не взведён;
   - `CacheCancelled` — `log.debug("предзагрузка %s отменена", key)`;
   - любое другое исключение — `log.debug` с типом и текстом, как сейчас.
     Наружу ничего не выходит.

`close()` и `cancel()` идемпотентны.

#### 4c. Подключение в `PlayerService`

- В `__init__`:
  `self._prefetcher = Prefetcher(cache, self._stream_url, self._cache_allowed, self._emit, enabled=prefetch)`.
  Сейчас флаг `prefetch and cache is not None` — `Prefetcher` сам проверяет
  `cache is None`.
- `_prefetch_next()` превращается в
  `self._prefetcher.schedule(self.queue.preview_next())`.
- `stop()`: после `backend.stop()` — `self._prefetcher.cancel()`.
  После остановки предзагрузка не нужна.
- `close()`: `self._prefetcher.close()` до `backend.shutdown()`, внутри того
  же `try`.
- Предзагрузка в кеш из импорта `neurowave.player` больше не используется.
  Импорт `download_to_cache` из `player.py` убрать, если на него никто не
  ссылается (`grep -rn "player.download_to_cache\|from neurowave.player import" tests src`).

Тесты `Prefetcher`, в `tests/test_prefetch.py`, без сети: фейковые `download`
и `stream_url`, синхронизация через `threading.Event`, без `sleep`, кроме
коротких `wait(timeout)`.

- смена следующего трека A→B отменяет A (его event взведён) и запускает B;
- повторный `schedule(A)` при живой A не создаёт второй поток (`download`
  вызван один раз);
- `Prefetched` не шлётся для отменённой загрузки и шлётся для завершённой;
- уже закешированный трек не загружается;
- `cache_allowed=False` не загружается;
- исключение в `stream_url` или `download` не выходит наружу;
- `close()` отменяет и возвращается не позже таймаута даже при висящем
  `download`.

Интеграционный тест на `PlayerService` (фейковый backend, `MediaCache` в
`tmp_path`, `prefetch=True`, `download` подменён через
`player._prefetcher._download` или параметр — выбрать без monkeypatch
модулей): после `next_track()` предзагружается новый следующий трек, а
старая загрузка отменена.

### Шаг 5. Трей через диспетчер

Файл `src/neurowave/integrations/tray.py`.

Выделить чистый класс без Qt, чтобы тестировать без PySide6:

```python
class TrayController:
    """Команды трея через CommandDispatcher; Qt-поток не ждёт плеер."""

    def __init__(self, player: Any, dispatcher: CommandDispatcher | None = None) -> None: ...
    def toggle_pause(self) -> None: ...   # _cmd
    def next_track(self) -> None: ...     # _nav: bump_generation
    def previous_track(self) -> None: ... # _nav
    def drain_errors(self) -> list[str]: ...  # "Пауза: <текст>" и т. п.
    def snapshot(self) -> TraySnapshot: ...   # play_label, quality_label, tooltip
    def shutdown(self) -> None: ...
```

- Ошибки команд приходят в `on_error` диспетчера, а он вызывается **в потоке
  диспетчера**. Их нужно складывать в `queue.SimpleQueue`, а показывать в
  `refresh()` по таймеру в Qt-потоке (`drain_errors()` → `tray.showMessage`).
  Вызывать Qt из потока диспетчера нельзя.
  - Проверить сигнатуру `on_error(command)` в `dispatcher.py`.
  - Имя действия для сообщения брать из `command.name`: «Пауза»,
    «Следующий», «Предыдущий» — как сейчас в `guard`.
- `snapshot()` переносит логику `refresh()` (тексты «Пауза»/«Играть»,
  «Источник: …», подсказка) без изменений. Тест сравнивает тексты.
- `run_tray(player, on_quit=None, dispatcher=None)` создаёт
  `TrayController` и подключает действия меню к его методам. В конце
  вызывает `controller.shutdown()`, до `on_quit`.
- Если сигнатура `run_tray` расширяется, то только необязательным
  параметром. `cli_commands/playback.py` не меняется.

Тесты, в `tests/test_tray_controller.py`, работают без PySide6 (модуль `tray`
импортирует его лениво, это уже проверяется):

- команды попадают в диспетчер и выполняются в его потоке, а не в
  вызывающем: сравнить `threading.get_ident()`;
- `next_track` поднимает поколение;
- ошибка команды появляется в `drain_errors()` с префиксом действия, второй
  `drain_errors()` пуст;
- тексты `snapshot()` для playing, paused и без трека.

### Шаг 6. Документация

`docs/ARCHITECTURE.md`, пункт 2 «Диспетчер команд»: сейчас там написано, что
MPRIS и CLI идут через диспетчер. Это неправда. Переписать честно:

- **Замок плеера** (`@serialized`, `RLock`) отвечает за корректность. Любой
  вызов — из CLI, MPRIS, окна, трея или события mpv — выполняется целиком,
  без гонок.
- **Диспетчер** отвечает за отзывчивость. Окно и трей не ждут плеер в
  Qt-потоке. Навигация поднимает поколение, и устаревшие команды отменяются
  до старта. MPRIS вызывает плеер из своего потока D-Bus напрямую: замка
  достаточно, Qt-цикла там нет.
- Новый короткий пункт про `playback/`: `WaveSession`, `Prefetcher` с
  отменой, `OutputManager`. `PlayerService` — оркестратор.

## Проверка (выполняет исполнитель перед отчётом)

```
NEUROWAVE_KEYRING=off QT_QPA_PLATFORM=offscreen python3 -m pytest -m "not integration" -q
NEUROWAVE_KEYRING=off QT_QPA_PLATFORM=offscreen python3 -m pytest -m integration -q
ruff check src tests
python3 -m mypy
wc -l src/neurowave/player.py      # ожидается заметно меньше 752
```

## Отчёт исполнителя

- список изменённых и новых файлов;
- какие тесты добавлены и что каждый проверяет;
- что пришлось решить самому (`probe_sinks`, импорты, реэкспорты констант);
- где поведение могло измениться и почему, по мнению исполнителя, не
  изменилось;
- полный вывод команд проверки (последние строки).

## Вне объёма

- Потоковая загрузка в кеш во время воспроизведения (R-06, вторая часть).
- MPRIS через диспетчер.
- Разрешение URL текущего трека вне замка (ожидание до 4 с у SoundCloud).
  `Prefetcher` лишь уменьшает частоту: следующий трек чаще берётся из кеша.
