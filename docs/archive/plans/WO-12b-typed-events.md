# WO-12b. Типизированные события плеера (A-6)

> **Выполнено** (декабрь 2026). Сверх плана: цикл по слушателям вынесен в
> `PlayerService._dispatch(name, payload)` — им же пользуется путь
> «нераспознанное событие DSP»; добавлены тесты порядка событий и ключей.

План для исполнителя. Ревью: раздел A-6 и правила раздела 7. Шаг 2 из 3 для
WO-12 (12a — протоколы, 12b — этот план, 12c — mypy).

## Цель

События плеера — строки со словарём произвольных полей:
`self._emit("track", track=…, quality=…, from_cache=…)`. Опечатка в имени
или ключе молча ломает консоль, окно или тест. Ввести перечисление имён и
dataclass на каждое событие; **контракт слушателя не меняется**:
`listener(name: str, payload: dict)` получает ту же строку и тот же словарь,
что сейчас (на это рассчитаны тесты, окно, консоль и сторонний код).

## Все события сейчас

| Имя | Откуда | Поля payload |
|---|---|---|
| `paused` | `player.toggle_pause` | `track` |
| `resumed` | `player.toggle_pause` | `track` |
| `volume` | `player.set_volume` | `volume`, `requested` |
| `volume_limited` | `player._apply_volume_policy` | `requested`, `applied`, `limit` |
| `stopped` | `player.stop` | `track` |
| `output` | `player.set_output` | `output` (dict) |
| `track` | `player._start_current`/рядом | `track`, `quality`, `from_cache` |
| `cache_hit` | `player._resolve_url` | `track` |
| `wave_refill_failed` | `player._refill_wave` | `error` (str) |
| `wave_extended` | `player._refill_wave` | `count` |
| `error` | `player._handle_failure` | `error` (str) |
| `failed` | `player._handle_failure` | `error` (str) |
| `finished` | `player._finish` | `track` |
| `prefetched` | поток предзагрузки | `track` |
| `dsp_applied` | `DspController._notify` → `player._notify_dsp` | `status` (dict) |
| `dsp_failed` | `DspController._notify` → `player._notify_dsp` | `status` (dict) |

Перед началом сверь таблицу с кодом (`grep -n "_emit(\|_notify(" src/neurowave/player.py src/neurowave/audio/dsp_controller.py`)
— если найдёшь событие, которого здесь нет, добавь его и отметь в отчёте.

## Новый модуль `src/neurowave/events.py`

```python
class EventName(str, Enum):
    PAUSED = "paused"
    ...                                  # все 16 имён из таблицы

@dataclass(frozen=True)
class PlayerEvent:
    name: ClassVar[EventName]
    def payload(self) -> dict[str, Any]:
        # МЕЛКАЯ копия полей: {f.name: getattr(self, f.name) for f in fields(self)}.
        # НЕ dataclasses.asdict: он рекурсивно превратит Track/Quality в dict,
        # а слушатели ждут сами объекты (track.label, quality.label()).

@dataclass(frozen=True)
class TrackStarted(PlayerEvent):
    name = EventName.TRACK              # ClassVar
    track: Track
    quality: Quality | None
    from_cache: bool
... # по одному классу на событие; имена полей = ключи payload из таблицы

EVENT_TYPES: dict[EventName, type[PlayerEvent]]

def parse_event(name: str, payload: Mapping[str, Any]) -> PlayerEvent | None:
    """Обратное преобразование для слушателей: None для неизвестного имени.
    Лишние ключи игнорировать, недостающие — None (не падать в слушателе)."""
```

Импорты `events.py`: только stdlib и `.domain` (без `player`, `audio`, `ui`).
Порядок полей dataclass = порядок ключей в нынешних вызовах `_emit`, чтобы
`payload()` давал словарь с тем же порядком ключей.

Важно: `EventName` — `str`-перечисление, и `f"{EventName.TRACK}"` в Python
3.12+ печатает `EventName.TRACK`, а не `track`. Поэтому слушателю передаётся
**`event.name.value`** (обычная `str`), а не член перечисления.

## Изменения

- `player.py`:
  - `_emit(self, event: PlayerEvent) -> None` — вызывает
    `listener(event.name.value, event.payload())`; обработка исключений
    слушателя и журнал — как сейчас (в журнал — `event.name.value`).
  - Все вызовы `self._emit("…", …)` → `self._emit(TrackStarted(track=…, …))`
    и т. д. Значения полей — те же выражения, что сейчас.
  - `_notify_dsp(name, payload)`: `event = parse_event(name, payload)`; если
    распознано — `self._emit(event)`; если нет — передать слушателям как есть
    (сохранить поведение для неожиданных имён) и записать `log.warning`.
- `audio/dsp_controller.py::_notify`: имена событий брать из
  `EventName.DSP_APPLIED.value` / `EventName.DSP_FAILED.value` вместо
  строковых литералов. Контракт его слушателя (`(str, dict)`) не меняется.
- `cli_commands/render.py::_console_listener`: сравнивать с членами
  `EventName` (`event == EventName.TRACK` работает для `str`), литералы
  имён убрать. Вывод — байт в байт.
- `ui/viewmodel.py`: `PendingEvent` получает необязательное поле
  `event: PlayerEvent | None = None`, `on_event` заполняет его через
  `parse_event`. Остальное не трогать (окно читает `name` и `payload`).
- `ui/app.py` не трогать.

## Тесты (`tests/test_events.py`), сначала падающие

- `test_every_event_name_has_a_class`: `set(EVENT_TYPES) == set(EventName)`,
  у каждого класса `cls.name` совпадает с ключом.
- `test_payload_keys_match_previous_contract`: таблица выше захардкожена в
  тесте как `{имя: (ключи…)}`; для каждого класса `tuple(payload().keys())`
  совпадает (порядок тоже).
- `test_payload_is_shallow`: `TrackStarted(track=t, quality=q,
  from_cache=False).payload()["track"] is t`.
- `test_listener_receives_plain_str`: плеер с `NullBackend` и фейковым
  адаптером (см. `tests/test_player_recovery.py::make_player`), слушатель
  записывает `type(name)`; после `play_tracks` все типы — ровно `str`
  (не `EventName`).
- `test_player_emits_only_event_objects`: AST-обход `player.py`: у каждого
  вызова `self._emit(...)` один позиционный аргумент — вызов класса события
  (не строковый литерал) — кроме ветки «нераспознанное событие» в
  `_notify_dsp`, если она реализована отдельным путём.
- `test_parse_event_round_trip` и `test_parse_event_unknown_returns_none`.
- `test_dsp_events_pass_through_with_same_payload`: событие `dsp_applied`
  приходит слушателю плеера с `{"status": {...}}`, как раньше.

На старом коде тесты падают на импорте `neurowave.events` — это ожидаемо;
`test_listener_receives_plain_str` и `test_dsp_events_pass_through…` можно
сначала написать без импорта `events` и убедиться, что они **проходят** на
старом коде (они охраняют совместимость).

## Жёсткие правила

- Существующие тесты (в т. ч. `EventRecorder` в `test_player_recovery.py`,
  тесты окна и DSP) и `tests/cli_snapshot.json` не менять; если тест мешает —
  остановиться и описать.
- Тексты, порядок событий, порядок ключей payload — прежние.
- Не коммитить и не пушить.
- Трогать только: новый `src/neurowave/events.py`, `src/neurowave/player.py`
  (только `_emit`, `_notify_dsp` и вызовы `_emit`, плюс импорт),
  `src/neurowave/audio/dsp_controller.py` (только `_notify` и импорт),
  `src/neurowave/cli_commands/render.py` (только `_console_listener` и
  импорт), `src/neurowave/ui/viewmodel.py` (`PendingEvent`, `on_event`,
  импорт), новый тест.

## Проверка

```bash
ruff check src tests
NEUROWAVE_KEYRING=off QT_QPA_PLATFORM=offscreen python3 -m pytest -q -m "not integration"
NEUROWAVE_KEYRING=off python3 -m pytest -q -m integration
```

Плюс вывод консоли во время воспроизведения: запусти
`neurowave --provider local --backend null play <запрос>` (или ближайший
сценарий без сети — посмотри тесты консоли в `tests/test_dsp_runtime.py` и
`tests/test_cli_contract.py`) на старом коде (worktree HEAD) и новом —
вывод одинаков.

Отчёт: какие тесты падали на старом коде и какие охраняли совместимость,
таблица событий (если менялась), хвосты прогонов и ruff, список файлов,
отличия от плана с причинами.
