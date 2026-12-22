# UI-02. Музыкальные экраны: главная, волна, поиск, медиатека, плейлисты, очередь

> **Выполнено в коде** (декабрь 2026): часть A — черновой исполнитель,
> части B и C — исполнитель, проверка и доводка — оркестратор.
> Доводка: снимок очереди для GUI больше не ждёт замок плеера (при занятом
> замке отдаётся последний снимок, операции защищены `expected_key`);
> у обычных кнопок появился вторичный стиль, у выключенных — отдельный цвет
> `disabled` и пунктирная рамка; три теста UI-01 (заглушка поиска в topbar,
> индекс Sound Lab) обновлены под новое поведение. Отклонения: плейлист из
> результатов поиска всегда открывает «Плейлисты» (без `PLAYLISTS` там
> честное «Недоступно»); drag-n-drop в очереди не сделан. Долг: обложек нет
> (у `Track` нет `cover_url`); `vm.player.outputs()` в GUI-потоке (UI-01);
> иконки разделов «Плейлисты» и «Очередь» похожи; реальный смоук на Mint/X11
> НЕ ПРОВОДИЛСЯ.

Основа: [FRONTEND-SPEC](../../front/FRONTEND-SPEC.md) (разделы 3, 5, 12),
[ARCHITECTURE](../../front/ARCHITECTURE.md),
[ROADMAP-QA](../../front/ROADMAP-QA.md) (этап UI-02: «provider capability,
loading/error tests»). Продолжает [UI-01](UI-01-shell.md). Ветка `front`.

## Цель

Наполнить разделы, которые в UI-01 были заглушками, настоящими данными
провайдеров. Окно при этом ни разу не ждёт сеть, IPC или диск в GUI-потоке.

| Раздел | Что показывает | Возможность провайдера |
|---|---|---|
| Главная | hero (как в UI-01) и «Недавно слушали» из локальной истории | история — SQLite, без сети |
| Моя волна | играет ли волна, источник, «Запустить», «Пропустить» | `PERSONAL_RADIO` или `SHUFFLE_LIBRARY` |
| Поиск | debounce 300 мс, вкладки «Треки», «Исполнители», «Альбомы», «Плейлисты» | `CATALOG` |
| Медиатека | понравившиеся треки сервиса, таблица с фильтром и сортировкой | `LIBRARY` |
| Плейлисты | список, треки плейлиста, «Играть всё» | `PLAYLISTS` |
| Очередь | прошлые, текущий и следующие; играть, удалить, поднять, опустить, очистить следующие | ядро |

«Избранное» (лайки с подтверждением и статусом синхронизации) — этап
**UI-02c**. «Подкасты» — после беты. В UI-02 обе страницы остаются
заглушками, `stage` в `navigation.py` обновить.

### Гейты

1. Каждая страница имеет состояния loading, empty, ready, error, offline,
   unsupported и auth-required. На каждое состояние есть тест.
2. Нет возможности у провайдера — страница в состоянии unsupported с
   объяснением. Кнопка не прячется молча (FRONTEND-SPEC, раздел 12).
3. Устаревший результат не перетирает новый. Пример: поиск «ab», потом «abc»,
   ответ на «ab» пришёл позже — он отбрасывается.
4. В GUI-потоке нет вызовов адаптера, роутера, БД и `dispatcher.result()`.
   Архитектурный тест проверяет это для `ui/pages` и `ui/components`.
5. Сохраняются UI-01, D-01, D-02, D-04, D-05, D-06 и U-01. Все существующие
   тесты зелёные **без изменений**.
6. Нет выдуманных данных: обложек, рекомендаций, «любимых исполнителей».
   Обложек в доменной модели нет (`Track` без `cover_url`), поэтому вместо
   них нейтральная заглушка. Это долг для отдельной задачи.

## Общие правила для всех исполнителей

- Не коммитить и не пушить. Не менять `tests/cli_snapshot.json` и
  существующие тесты.
- Тексты интерфейса — на русском. В сообщениях об ошибках нет токенов,
  тел ответов и путей пользователя. Для текста использовать
  `_sanitize_error_text` или аналог из `ui/viewmodel.py`.
- pytest превращает `ResourceWarning` в ошибку: закрывать пулы, окна и
  таймеры.
- mypy: `ui.*` — второй уровень, новые модули аннотировать полностью.

---

## Часть A — Haiku (чистый Python, без Qt и без ядра)

Файлы: `src/neurowave/ui/data/__init__.py`,
`src/neurowave/ui/data/page_state.py`, `src/neurowave/ui/data/debounce.py`,
`tests/test_ui_page_state.py`, `tests/test_ui_debounce.py`. Больше ничего.

### A1. `page_state.py`

```python
class PageStatus(str, Enum):
    LOADING = "loading"; EMPTY = "empty"; READY = "ready"; ERROR = "error"
    OFFLINE = "offline"; UNSUPPORTED = "unsupported"; AUTH_REQUIRED = "auth_required"

@dataclass(frozen=True)
class PageState(Generic[T]):
    status: PageStatus
    items: tuple[T, ...] = ()
    message: str = ""          # текст для пользователя, уже безопасный
    retryable: bool = False

    @classmethod
    def loading(cls) -> PageState[T]: ...
    @classmethod
    def ready(cls, items: Iterable[T], empty_message: str = "Ничего нет") -> PageState[T]: ...  # пусто → EMPTY
    @classmethod
    def unsupported(cls, message: str) -> PageState[T]: ...

def state_from_error(exc: BaseException, action: str) -> PageState[Any]: ...
```

`state_from_error` сопоставляет тип ошибки с состоянием. Классы ошибок
взять из `neurowave.errors`, импорт только оттуда.

| Ошибка | Состояние | Текст | `retryable` |
|---|---|---|---|
| `AuthError` | `AUTH_REQUIRED` | «Нужно войти в сервис: neurowave login» | False |
| `NetworkError` | `OFFLINE` | «Нет сети — не удалось {action}. Повторите позже.» (`action` — инфинитив: «загрузить медиатеку») | True |
| `SubscriptionRequired` | `UNSUPPORTED` | «Нужна подписка сервиса» | False |
| `ApiError` и прочие `NeuroWaveError` | `ERROR` | «Не удалось {action}» | True |
| любое другое исключение | `ERROR` | «Не удалось {action}» | True |

Текст исключения **не попадает** в `message`: в нём бывают токены.
Тест передаёт исключение с `Bearer SECRET` и проверяет, что секрета нет.

### A2. `debounce.py`

```python
class Debouncer:
    """Пропускает последнее значение после паузы ``delay`` секунд."""
    def __init__(self, delay: float = 0.3, clock: Callable[[], float] = time.monotonic) -> None: ...
    def push(self, value: str) -> None: ...         # запоминает значение и время
    def due(self) -> str | None: ...                # значение, если пауза прошла и оно ещё не выдано
    def cancel(self) -> None: ...
```

- Пустая строка или строка из одних пробелов **тоже выдаётся**: страница по
  ней очищает результаты.
- Одинаковое значение подряд второй раз не выдаётся.
- Значение нормализуется через `strip()`.
- Тесты с фейковыми часами, без `sleep`.

### Проверка A

```
python3 -m pytest -q tests/test_ui_page_state.py tests/test_ui_debounce.py
ruff check src tests
python3 -m mypy
```

---

## Часть B — Sonnet (слой данных, загрузчик, операции очереди в ядре)

### B1. Операции очереди в `PlayerService` (`src/neurowave/player.py`)

Новые методы, все под `@serialized`. Позиционные операции принимают
`expected_key`: если на позиции уже другой трек (очередь изменилась с
момента снимка), операция отклоняется `PlayerError("Очередь изменилась —
обновите список")` и ничего не меняет. Так устаревший клик не трогает чужой
элемент. Это требование FRONTEND-SPEC, раздел 5: «идентификатор элемента
очереди для дубликатов».

| Метод | Действие |
|---|---|
| `enqueue(tracks: Iterable[Track]) -> int` | в конец; возвращает, сколько добавлено (только `available`) |
| `play_next(track: Track) -> int` | `queue.insert_next` |
| `remove_at(position: int, expected_key: str) -> None` | текущий трек удалить нельзя: `PlayerError` с понятным текстом |
| `move(from_position: int, to_position: int, expected_key: str) -> None` | `queue.move` |
| `play_at(position: int, expected_key: str) -> Track \| None` | `queue.jump` + `_play_current_or_skip()`; возвращает играющий трек, как `next_track` |
| `clear_upcoming() -> int` | удалить все треки после текущего |
| `queue_snapshot() -> QueueView` | неизменяемый снимок для UI: `items: tuple[Track, ...]`, `position: int`, `wave_active: bool` |

Также добавить свойство `wave_active -> bool` (`self._wave.active`).

- Если `Queue` не умеет нужное (например, «очистить следующие»), добавить
  метод в `queue.py` с тестом.
- После операций снимок очереди не пишется в БД сразу: как сейчас, при
  `close`.
- Тесты в `tests/test_player_queue_ops.py`:
  - каждая операция;
  - `expected_key` не совпал — отказ, очередь не изменилась;
  - удаление текущего трека — отказ;
  - `play_at` недоступного трека идёт дальше (D-04);
  - `enqueue` пропускает недоступные треки;
  - потоковая безопасность: `play_at` и `remove_at` из двух потоков не
    портят очередь (метка `stress`, `stress_iterations`).

### B2. `PlayerViewModel` (`ui/viewmodel.py`)

Методы для команд через диспетчер. Навигация — `_nav`, остальное — `_cmd`:

- `_nav`: `play_tracks(tracks, start)`, `play_at(position, key)`;
- `_cmd`: `enqueue(tracks)`, `play_next(track)`, `remove_at(position, key)`,
  `move(from_position, to_position, key)`, `clear_upcoming()`.

Свойство `queue_view()`. Оно читает `player.queue_snapshot()` — память, без
IO — и вызывается из `refresh` не чаще кадра. В `UiState` добавить
`wave_active: bool = False`, заполнять в `snapshot()`. Существующие поля и
методы не трогать: `test_viewmodel.py` должен пройти без изменений.

### B3. `ui/data/catalog.py` — шлюз к провайдеру (без Qt)

```python
class CatalogGateway:
    def __init__(self, adapter: Any, router: ProviderRouter | None = None, store: Database | None = None) -> None: ...
    def provider_title(self) -> str: ...
    def supports(self, capability: Capability) -> bool: ...   # router.supports или implements(adapter, протокол)
    def recent(self, limit: int = 20) -> list[Track]: ...      # store.recent_tracks; без store — []
    def search(self, text: str, limit: int = 30) -> SearchResults: ...
    def liked(self, limit: int = 200) -> list[Track]: ...
    def playlists(self) -> list[NamedRef]: ...
    def playlist_tracks(self, playlist: NamedRef, limit: int = 500) -> list[Track]: ...
```

- Методы **блокирующие**. Их вызывают только из загрузчика (B4).
- Нет возможности — `CapabilityMissing(NeuroWaveError)` с русским текстом.
  `state_from_error` должен сводить её к `UNSUPPORTED`: дополнить A1 одной
  строкой в таблице и тестом.
- Тесты на фейковом адаптере: каждый метод, отсутствие возможности, работа
  без `store`.

### B4. `ui/data/loader.py` — фоновая загрузка без Qt

```python
@dataclass(frozen=True)
class LoadResult:
    key: str            # «search», «liked», «playlists», «playlist:<id>», «recent»
    generation: int
    state: PageState[Any]

class Loader:
    def __init__(self, max_workers: int = 2) -> None: ...     # ThreadPoolExecutor, имя потоков "neurowave-ui-load"
    def request(self, key: str, fn: Callable[[], Iterable[Any]], action: str,
                empty_message: str = "Ничего нет") -> int: ...  # новое поколение для key, возвращает его
    def drain(self) -> list[LoadResult]: ...   # только актуальные: старые поколения отбрасываются
    def cancel(self, key: str) -> None: ...   # поднять поколение, результат придёт и будет отброшен
    def close(self) -> None: ...              # shutdown(wait=False, cancel_futures=True); идемпотентно
```

- Результат кладётся в `queue.SimpleQueue` из рабочего потока. `drain()`
  вызывается из Qt-таймера.
- Ошибка `fn` превращается в `state_from_error(exc, action)`. В журнал
  пишется `log.debug` с типом исключения, без текста.
- Тесты с `threading.Event`, без `sleep`:
  - устаревшее поколение отбрасывается;
  - ошибка даёт нужный статус;
  - после `close` `request` не падает: возвращает поколение, результат не
    приходит;
  - `max_workers` ограничивает параллельность.

### B5. Подключение

- `run_window(player, catalog: CatalogGateway | None = None)`,
  `_build_window(vm, prefs=None, catalog=None, loader=None)`. Если `catalog`
  не передан, музыкальные страницы показывают unsupported «Каталог
  недоступен в этом режиме». Старые тесты строят окно без каталога.
- `cli_commands/playback.py`, `_cmd_gui`: передать
  `CatalogGateway(adapter=ctx.adapter, router=ctx.router, store=ctx.db)`.
  Вывод CLI не меняется (проверка `tests/test_cli_contract.py`).
- Loader создаётся в `_build_window`. Его `close()` вызывается при закрытии
  окна.

### Проверка B

Полный набор, как в конце документа. Страницы — в части C.

---

## Часть C — Sonnet (страницы и компоненты)

Начинать после части B. Использовать `Loader`, `CatalogGateway`,
`PageState` и методы view-model, не обходя их.

### C1. Компоненты

- `components/track_table.py`: `QTableView` и `QAbstractTableModel` по
  `tuple[Track, ...]`.
  - Колонки: №, Название, Исполнитель, Альбом, Длительность (`--:--` при
    неизвестной), Источник (provider badge — короткий текст провайдера).
  - Длинный текст обрезается многоточием, полный — в `ToolTipRole` (U-01).
  - Двойной клик или Enter — «Играть отсюда»: `vm.play_tracks(tracks, row)`.
  - Контекстное меню:
    - «Играть»;
    - «Играть следующим» (`vm.play_next`);
    - «В конец очереди» (`vm.enqueue`).
  - «Лайк», «В плейлист», «Исполнитель» и «Альбом» в меню **есть, но
    выключены**, с подсказкой «появится в UI-02c» или «сервис не даёт
    этого». Не прятать молча.
  - Модель виртуализирована (QTableView). Тест на 5000 строк: создание
    модели меньше 0,5 с, без зависания.
- `components/page_status.py`: один виджет для loading, empty, error,
  offline, unsupported и auth-required.
  - Заголовок и текст из `PageState.message`.
  - Кнопка «Повторить» только при `retryable`.
  - loading — текст «Загрузка…» без анимаций, которые меняют размер
    (skeleton без скачков).
- `components/ref_list.py`: список `NamedRef` (исполнители, альбомы,
  плейлисты) с подзаголовком.

### C2. Страницы

Каждая страница — класс с `update_state(snap)` (как в UI-01) и
`apply(result: LoadResult)`. Данные запрашиваются через `loader.request`
при первом показе раздела и по «Повторить», а не при каждом `refresh`.

- `pages/home.py`: hero из UI-01, ниже секция «Недавно слушали» —
  `track_table` по `catalog.recent(20)`. Пустая история — «Здесь появятся
  треки, которые вы слушали».
- `pages/wave.py`:
  - статус «Волна играет» / «Волна не запущена» по `UiState.wave_active`;
  - источник — название провайдера;
  - кнопки «Запустить волну» (`vm.start_wave`) и «Пропустить» (`vm.next`,
    только когда волна играет);
  - без `PERSONAL_RADIO` и `SHUFFLE_LIBRARY` — unsupported.
  - Пояснение мелким текстом: «Рекомендации подбирает сервис; NeuroWave не
    выдумывает персонализацию» (FRONTEND-SPEC, раздел 3).
- `pages/search.py`:
  - поле поиска страницы получает фокус по Ctrl+F. Поле в topbar
    включить и связать со страницей: ввод в topbar открывает «Поиск» и
    передаёт текст. Заглушку «в UI-02» убрать.
  - `Debouncer(0.3)` опрашивается Qt-таймером; новый запрос —
    `loader.request("search", …)`.
  - Вкладки «Треки», «Исполнители», «Альбомы», «Плейлисты» — пустая вкладка
    выключена.
  - Плейлист из результатов открывается в разделе «Плейлисты», если есть
    `PLAYLISTS`. Исполнители и альбомы — список без перехода, с подсказкой
    «страница исполнителя появится позже».
  - Пустой запрос очищает результаты.
- `pages/library.py` (Медиатека):
  - `track_table` по `catalog.liked()`;
  - поле фильтра — локально, по названию, исполнителю и альбому, без сети;
  - сортировка по клику на заголовок (`QSortFilterProxyModel`);
  - кнопка «Обновить».
- `pages/playlists.py`: слева `ref_list` плейлистов, справа треки
  выбранного (`loader.request(f"playlist:{id}", …)`) и «Играть всё».
  Создание, правка и удаление выключены с подсказкой «Редактирование
  плейлистов пока не поддерживается» (FRONTEND-SPEC: права источника).
- `pages/queue.py`:
  - список из `vm.queue_view()`: прошлые приглушены, текущий выделен
    `mint`, следующие обычные;
  - кнопки «Играть», «Удалить», «Выше», «Ниже», «Очистить следующие» и
    двойной клик. Все передают позицию и `track.key` (`expected_key`);
  - drag-n-drop не обязателен: если делать, то через тот же `move` с
    `expected_key`;
  - обновляется в `refresh`, только если снимок изменился (сравнить ключи
    и позицию), чтобы не сбивать выделение.
- `navigation.py`: `wave`, `search`, `library`, `playlists` и `queue` —
  `ready`. Раздел «Очередь» добавить в группу music после «Плейлистов»,
  иконка `≡`. `favorites` — `stage="UI-02c"`, `podcasts` —
  `stage="после беты"`.

### C3. Тесты (`tests/test_ui_music_pages.py`, Qt offscreen)

Фейковый `CatalogGateway` с управляемыми ответами и
исключениями. Загрузчик в тестах можно заменить синхронным (`fn` выполняется
сразу, результат в очереди), чтобы не ждать потоки. Интерфейс тот же.

- Каждое из семи состояний для поиска и медиатеки. Для главной, волны,
  плейлистов и очереди — хотя бы ready, empty, error и unsupported.
- Поиск:
  - debounce — два ввода быстро дают один запрос (фейковые часы
    `Debouncer`);
  - устаревший ответ отброшен;
  - Ctrl+F фокусирует поле.
- Медиатека: фильтр сужает строки, сортировка по исполнителю.
- Таблица: двойной клик ставит `play_tracks` с правильным индексом.
  Контекстное меню: «Играть следующим» и «В конец очереди» доходят до
  ядра (через `dispatcher.wait_idle`).
- Очередь:
  - «Удалить» и «Выше» меняют очередь ядра;
  - устаревший `expected_key` — ошибка видна в статусе (D-05), очередь
    цела.
- Секрет из исключения не виден ни в одном `QLabel`.
- Архитектурный тест: в `ui/pages` и `ui/components` нет вызовов
  `catalog.` и `vm.player` вне лямбд, переданных в `loader.request`.
  Реализация — текстовая проверка: обращение к `catalog` допустимо только
  внутри `loader.request(`. Если проверка получается хрупкой, сделать её
  иначе и объяснить.
- 50 вызовов `window._refresh()` с открытой очередью на 500 треков без
  исключений и быстрее 1 с суммарно.

### C4. Скриншоты (не коммитить)

Сохранить в `/tmp/claude-0/s/945758177697/scratchpad/ui02-*.png`, 1440×900,
синтетические данные:

- главная с историей;
- поиск с результатами;
- медиатека;
- плейлисты;
- очередь;
- поиск в состоянии offline;
- медиатека в состоянии unsupported.

### C5. CI

Добавить новые Qt-тесты в джобу «Qt window (offscreen)».

---

## Проверка (B и C)

```
NEUROWAVE_KEYRING=off QT_QPA_PLATFORM=offscreen python3 -m pytest -m "not integration" -q
NEUROWAVE_KEYRING=off QT_QPA_PLATFORM=offscreen python3 -m pytest -q tests/test_ui_*.py
NEUROWAVE_KEYRING=off QT_QPA_PLATFORM=offscreen python3 -m pytest -m integration -q
ruff check src tests packaging
python3 -m mypy
```

Плюс проверка контракта CLI: `python3 -m pytest -q tests/test_cli_contract.py`.

## Вне объёма

- Лайки с подтверждением и «Избранное» — UI-02c.
- Обложки: нужно поле в `Track` и загрузчик с кешем.
- Страницы исполнителя и альбома.
- Правая панель (очередь, Franky, текст).
- Редактирование плейлистов, подкасты, тексты песен.
