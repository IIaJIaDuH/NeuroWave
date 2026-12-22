# UI-01. Каркас окна: тема, навигация, постоянный транспорт

> **Выполнено в коде** (декабрь 2026): часть A — черновой исполнитель,
> часть B — исполнитель, проверка и доводка — оркестратор (подпись выхода в
> topbar наезжала на ⚙, невидимая дорожка ползунка, служебные имена событий
> в статусе заменены русскими подписями). Отклонения: Space на
> сфокусированной кнопке нажимает её, а не play/pause; чекбокс подписан
> «Pure» (пояснение в tooltip). Долг: `vm.player.outputs()` в GUI-потоке;
> иконки разделов — символы Unicode, глифы на Mint не проверены; кнопки
> транспорта — общий стиль. Ручной smoke на Linux Mint/X11 — **не выполнялся**.

Основа: [docs/front/FRONTEND-SPEC.md](../../front/FRONTEND-SPEC.md) (разделы 2,
4, 12), [DESIGN-SYSTEM.md](../../front/DESIGN-SYSTEM.md),
[ARCHITECTURE.md](../../front/ARCHITECTURE.md),
[ROADMAP-QA.md](../../front/ROADMAP-QA.md) (этап UI-01). Макет:
[mockups/home.svg](../../front/mockups/home.svg). Ветка `front`.

Владелец решил начать с UI-01. Токены Deep Space и раскладка из
DESIGN-SYSTEM и FRONTEND-SPEC считаются утверждёнными для этого этапа.

## Цель

Однооконное окно `QMainWindow` вместо нынешней колонки контролов:

```
┌ topbar 56: знак NEYROWAVE · поиск (заглушка) · источник/выход · ⚙ ┐
├ sidebar 220/64 ┬ центральная страница (QStackedWidget, прокрутка)   ┤
│ Главная        │  Главная: hero «Моя волна» + кнопка «Волна»        │
│ Моя волна  …   │  остальные: честная заглушка «появится в UI-02…»   │
├────────────────┴────────────────────────────────────────────────────┤
│ player bar 96: обложка · трек/исполнитель │ ⏮ ▶ ⏭ ⏹ · seek · время │
│                громкость · Pure · выход · статус                     │
└──────────────────────────────────────────────────────────────────────┘
```

Функции плеера те же, что сейчас. Новых команд ядру нет. Меняется только
компоновка, тема и навигация. Sound Lab открывается прежним диалогом,
полировка — в UI-03.

## Гейты этапа (из ROADMAP-QA, обязательны)

- **U-01.** Длинный текст обрезается многоточием (`elide`) с полным текстом
  в tooltip и не расширяет окно.
- **D-01.** Устаревший seek не применяется к другому треку: логика
  перемотки и `_seek_released` сохраняются.
- **D-02.** Повреждённый файл не переписывается: относится и к новому файлу
  состояния окна.
- **D-04.** Недоступный трек не блокирует очередь: это ядро, не трогать.
- **D-05.** Ошибка команды видна до подтверждённого успеха: логика
  `command_error`/`command_ok` в `refresh()` переносится без изменений.
- **D-06.** При неизвестной длительности показывается `--:--` и перемотка
  выключена.
- Все существующие Qt-тесты зелёные **без изменений**: `tests/test_ui_qt.py`,
  `tests/test_ui_unknown_duration.py`, `tests/test_ui_command_errors.py`.
  Они ищут:
  - кнопки по тексту `⏮ ▶ ⏸ ⏭ ⏹`;
  - ползунок с `maximum() == 1000`;
  - первый `QCheckBox` — это Pure;
  - `QLabel` с названием и исполнителем;
  - атрибуты `window._refresh`, `window._status`, `window._viewmodel`.

  Всё это должно остаться. Если тест упирается в старую компоновку, не
  подгонять его: остановиться и описать в отчёте.

---

## Часть A — исполнитель Haiku (черновая, без Qt-виджетов)

Файлы только эти:

- `src/neurowave/ui/theme/__init__.py`, `src/neurowave/ui/theme/tokens.py`;
- `src/neurowave/ui/state/__init__.py`,
  `src/neurowave/ui/state/preferences.py`;
- `tests/test_ui_theme.py`, `tests/test_ui_preferences.py`.

Больше ничего не трогать.

### A1. `ui/theme/tokens.py`

```python
@dataclass(frozen=True)
class Tokens:
    midnight: str = "#0B101A"   # фон
    panel: str = "#151F2B"      # поверхности
    mint: str = "#81F2B1"       # бренд, play, активный пункт
    cyan: str = "#37D7E8"       # графики, звук
    violet: str = "#9B6DE5"     # Franky
    ivory: str = "#F2F4F0"      # основной текст
    muted: str = "#A9B5C2"      # вторичный текст
    amber: str = "#E8B45B"      # предупреждения
    error: str = "#F87171"      # ошибки
    border: str = "#263344"     # разделители
    hover: str = "#1C2938"      # hover
    radius_card: int = 12
    radius_button: int = 8
    space: tuple[int, ...] = (4, 8, 12, 16, 24, 32)
    font_body: int = 14
    font_meta: int = 12
    font_title: int = 22

DEEP_SPACE = Tokens()

def contrast_ratio(fg: str, bg: str) -> float: ...   # WCAG 2.x, relative luminance
def build_stylesheet(tokens: Tokens = DEEP_SPACE) -> str: ...
```

`build_stylesheet` возвращает QSS-строку. Селекторы по `objectName`, их
использует часть B:

| objectName | Что |
|---|---|
| `#Topbar` | верхняя панель, фон `panel`, нижняя граница `border` |
| `#Sidebar` | левая панель, фон `panel` |
| `#NavButton` | пункт меню: прозрачный фон, текст `muted`; `:hover` — фон `hover`; `:checked` — текст `mint`, фон `hover`, полужирный |
| `#PlayerBar` | нижняя панель, фон `panel`, верхняя граница `border` |
| `#PrimaryButton` | play и «Волна»: фон `mint`, текст `midnight`, радиус `radius_button` |
| `#Hero` | карточка hero, фон `panel`, радиус `radius_card` |
| `#Muted` | вторичный текст `muted`, размер `font_meta` |
| `#StatusError` | текст `error` |
| `#Warning` | текст `amber` |
| `QMainWindow`, `QWidget` (базово) | фон `midnight`, текст `ivory`, размер `font_body` |

Обязательно стиль для `:focus` у кнопок (рамка `cyan` 2px) и `:disabled`
(текст `muted`). Фокус должен быть явным (DESIGN-SYSTEM).

`__init__.py` экспортирует `Tokens`, `DEEP_SPACE`, `contrast_ratio`,
`build_stylesheet`.

### A2. `tests/test_ui_theme.py` (без Qt)

- `contrast_ratio("#000000", "#FFFFFF")` ≈ 21.0, а ratio одного цвета с собой
  равен 1.0.
- AA для пар, которые реально используются:
  - `ivory`/`midnight`, `ivory`/`panel`, `muted`/`midnight`, `muted`/`panel`,
    `midnight`/`mint` (текст на кнопке) — не ниже 4.5;
  - `mint`/`panel` и `error`/`panel` — не ниже 4.5, если это достижимо.
  - Если какая-то пара из токенов брендбука не проходит, **не менять цвет**:
    тест помечает её `xfail` с причиной, а отчёт сообщает об этом. Это
    решение владельца.
- `build_stylesheet()` содержит каждый `objectName` из таблицы и HEX
  токенов. В нём нет `{` без парной `}` (простая проверка баланса).

### A3. `ui/state/preferences.py`

Состояние окна, не настройки плеера. Хранится в
`Paths.resolve().state_dir / "ui-state.json"`; если `state_dir is None`, то в
`data_dir`.

```python
@dataclass
class UiPreferences:
    width: int = 1440
    height: int = 900
    x: int | None = None
    y: int | None = None
    maximized: bool = False
    section: str = "home"
    sidebar_collapsed: bool | None = None   # None — решает ширина окна

def load_preferences(path: Path | None = None) -> UiPreferences: ...
def save_preferences(prefs: UiPreferences, path: Path | None = None) -> None: ...
def clamp_geometry(prefs: UiPreferences, screens: list[tuple[int, int, int, int]],
                   min_size: tuple[int, int] = (900, 600)) -> UiPreferences: ...
```

- **load.** Нет файла — значения по умолчанию. Битый JSON, не объект, поле
  неверного типа — значения по умолчанию для этого поля (или для всех, если
  JSON битый). Предупреждение в журнал через `logging`, без содержимого
  файла. **Файл не переписывать и не удалять** (D-02).
- **save.** `neurowave.config.atomic_write_json`. Если существующий файл
  битый, `save` всё равно пишет новый: это явное действие при закрытии окна,
  а не тихая починка при чтении. Отразить это в тесте и docstring.
- **Неизвестные ключи.** Сохранять при записи (FRONTEND-SPEC, раздел 11):
  прочитать, обновить свои поля, остальные оставить.
- **clamp_geometry.** `screens` — доступные прямоугольники экранов
  `(x, y, w, h)`.
  - Размер не меньше `min_size` и не больше самого большого экрана.
  - Если окно (его центр) не попадает ни на один экран, монитор исчез:
    `x = y = None`.
  - Пустой список экранов — вернуть как есть, но с учётом `min_size`.
- **section.** Значение — строка. Неизвестный раздел заменяет часть B.

### A4. `tests/test_ui_preferences.py`

- Запись и чтение дают те же значения.
- Неизвестные ключи переживают `save`.
- Битый JSON: `load` возвращает значения по умолчанию, а байты файла **не
  меняются** (сравнить до и после).
- Поле неверного типа: только оно сбрасывается.
- Права файла после `save` — `0o600`.
- `clamp_geometry`:
  - малый размер увеличивается до минимума;
  - окно на исчезнувшем мониторе получает `x = y = None`;
  - огромный размер ужимается до экрана.
- Путь по умолчанию зависит от `NEUROWAVE_HOME` (`monkeypatch.setenv`).

### Проверка части A

```
python3 -m pytest -q tests/test_ui_theme.py tests/test_ui_preferences.py
ruff check src tests
python3 -m mypy
```

`ui.*` — второй уровень mypy. Новые файлы аннотировать полностью.

---

## Часть B — исполнитель Sonnet (каркас окна)

Начинать после части A. Использовать её API, не переписывать его. Если API
мешает, описать в отчёте.

### B1. `ui/navigation.py` (без Qt)

```python
@dataclass(frozen=True)
class Section:
    id: str
    title: str
    group: str          # "music" | "tools"
    icon: str           # короткий символ для свёрнутой панели
    ready: bool         # есть ли настоящая страница в этом этапе
    stage: str          # где появится, если не ready: "UI-02", "UI-03", ...

SECTIONS: tuple[Section, ...]
def section(section_id: str) -> Section          # неизвестный id → home
```

Порядок и названия из FRONTEND-SPEC, раздел 2:

- **music:** Главная (`home`, ready), Моя волна (`wave`, UI-02), Поиск
  (`search`, UI-02), Медиатека (`library`, UI-02), Избранное (`favorites`,
  UI-02), Плейлисты (`playlists`, UI-02), Подкасты (`podcasts`, UI-02);
- **tools:** Sound Lab (`soundlab`, ready — страница с кнопкой открыть
  существующий диалог), USB Mixtape (`usb`, UI-06), DJ Franky (`franky`,
  UI-08), Настройки (`settings`, UI-09).

Тест: id уникальны, у каждого не-ready есть `stage`, неизвестный id даёт
`home`.

### B2. Компоненты (`ui/components/`)

Каждый компонент — функция или класс, который создаёт `QWidget` и
выставляет `objectName` из таблицы A1. Состояние они читают **только** из
`UiState` (снимка view-model). Команды отправляют **только** через методы
`PlayerViewModel` (`toggle`, `next`, `previous`, `stop`, `start_wave`,
`seek`, `set_volume`, `set_mode`, `set_profile`, `set_output`).

- `components/topbar.py`:
  - знак `NEYROWAVE` (текст `mint`, полужирный);
  - поле поиска `QLineEdit` выключено, placeholder «Поиск — в UI-02»,
    tooltip с тем же;
  - справа статус «выход · режим» (`output_name · Pure/Enhanced`);
  - кнопка ⚙ ведёт на раздел «Настройки».
- `components/sidebar.py`:
  - пункты `#NavButton` (`QPushButton`, `checkable`, взаимоисключающие через
    `QButtonGroup`) по `SECTIONS`, группы разделены;
  - **свёрнутый режим 64 px**: показывается только `icon`, полное название —
    в tooltip и `accessibleName`.
- `components/player_bar.py` — постоянный транспорт:
  - **слева:** квадратная заглушка обложки 56 px (без сети, без
    скачивания — UI-02), название и исполнитель. Это `QLabel` с elide
    (`QFontMetrics.elidedText`), полный текст в tooltip (U-01);
  - **центр:** кнопки `⏮ ▶/⏸ ⏭ ⏹` с прежними текстами (тесты), ползунок
    `0..1000`, время `м:сс / м:сс` или `--:--`;
  - **справа:** громкость (`QSlider 0..130`, подпись с requested → applied, как
    сейчас), предупреждение о лимите (`#Warning`), `QCheckBox` «Pure», выбор
    профиля, выбор выхода, статусная строка (`window._status`, `#StatusError`
    при ошибке).
  - Порядок создания виджетов такой, чтобы `findChildren(QCheckBox)[0]` был
    Pure: других чекбоксов в окне в этом этапе нет.
  - Бар не растягивает окно: правые элементы ужимаются, название обрезается
    (elide).

### B3. Страницы (`ui/pages/`)

- `pages/home.py`:
  - hero `#Hero`: надпись «ТВОЯ ВОЛНА. ТВОЙ БИТ.» (`mint`, мелко), заголовок
    «Моя волна», строка источника из снимка (`quality` или «Волна ещё не
    запущена»), кнопка `#PrimaryButton` «Волна» → `vm.start_wave`;
  - «Недавно слушали» и подборки — **не** в этом этапе. Не рисовать
    фальшивые карточки.
- `pages/soundlab.py`: короткое описание и кнопка «Открыть Sound Lab» →
  прежний `open_soundlab(vm)`.
- `pages/placeholder.py`: для не-ready разделов — заголовок раздела и честный
  текст «Раздел появится на этапе {stage}». Без фальшивых данных.
- Все страницы обёрнуты в `QScrollArea`: центральная область прокручивается
  (FRONTEND-SPEC, раздел 2).

### B4. `ui/app.py`

- `_build_window(vm, prefs: UiPreferences | None = None)` собирает окно:
  - `#Topbar`;
  - `QSplitter` или `QHBoxLayout`: `#Sidebar` + `QStackedWidget` страниц;
  - `#PlayerBar`.

  `setStyleSheet(build_stylesheet())` вызывается на окне, а не на
  `QApplication`: не красить чужие окна и тесты.
- **Размеры:** `setMinimumSize(900, 600)`, стартовый размер из `prefs` после
  `clamp_geometry` с экранами из
  `QGuiApplication.screens()[i].availableGeometry()`.
- **Адаптивность:** в `resizeEvent` (или при обработке события
  `QEvent.Resize` через фильтр):
  - при ширине < 1100 панель сворачивается до 64 px, если пользователь не
    закрепил режим (`prefs.sidebar_collapsed`);
  - при ≥ 1100 разворачивается до 220 px.

  Правой панели в этом этапе нет.
- **`refresh()`** — прежняя логика, разнесённая по компонентам. Каждый
  компонент получает `update(snap)`, а общий `refresh` читает `vm.snapshot()`
  один раз и раздаёт его. Блок D-05 (события `command_error`/`command_ok`) и
  `_seek_released` (D-01/D-06) **перенести дословно**, только с новыми
  ссылками на виджеты.
- **Навигация:**
  - выбор пункта переключает `QStackedWidget` и запоминает раздел;
  - при старте восстанавливается `prefs.section`: неизвестный раздел —
    `home`, раздел, ставший не-ready, — тоже `home`.
- **Сохранение:**
  - `run_window` загружает `UiPreferences` и передаёт в `_build_window`;
  - при закрытии окна (`closeEvent` или `app.aboutToQuit`) сохраняет размер,
    позицию, `maximized` и раздел;
  - ошибка записи → `log.warning`, окно закрывается всё равно.
- **Клавиатура:**
  - `Space` — play/pause (`vm.toggle`), только если фокус не в
    `QLineEdit`/`QComboBox` с вводом. Через `QShortcut` с контекстом окна и
    проверкой `QApplication.focusWidget()`.
  - `Ctrl+F` — фокус в поле поиска, если оно включено. В UI-01 поле
    выключено, поэтому ничего не делать и не падать.
  - Tab-порядок: sidebar → страница → player bar.
- **Доступность:** `setAccessibleName` у всех кнопок-иконок («Предыдущий
  трек», «Играть/Пауза», «Следующий трек», «Стоп», пункты меню).
- Атрибуты для тестов `window._refresh`, `window._status`,
  `window._viewmodel` сохранить. Добавить `window._sidebar`, `window._pages`
  (`QStackedWidget`) и `window._nav_buttons` (`dict id → кнопка`) для новых
  тестов.
- **Запреты:**
  - в `ui/components`, `ui/pages`, `ui/navigation.py` нет импортов
    `neurowave.player`, `neurowave.providers`, `neurowave.storage` и прямых
    вызовов `vm.player` (кроме прежнего `load_outputs`, который остаётся в
    `app.py`);
  - архитектурный тест по тексту модулей.

### B5. Тесты (`tests/test_ui_shell.py`, Qt offscreen, `pytest.importorskip("PySide6")`)

Фикстуру окна взять как в `tests/test_ui_qt.py`.

- Минимальный размер 900×600. При 900×600 sidebar свёрнут (ширина ≤ 64),
  при 1440×900 развёрнут (≥ 200).
- U-01: трек с названием в 300 символов — текст `QLabel` обрезан
  (содержит `…`), tooltip — полный текст, `minimumSizeHint().width()`
  окна не больше 900.
- Навигация:
  - клик по «Поиск» показывает заглушку с текстом «UI-02»;
  - клик по «Главная» возвращает hero;
  - клик по ⚙ открывает «Настройки».
- Восстановление раздела: `prefs.section = "soundlab"` → открыт Sound Lab;
  `"nonsense"` → `home`.
- `Space` вызывает `vm.toggle`, когда фокус на окне (проверка через
  счётчик или фейковый vm), и **не** вызывает, когда фокус в `QLineEdit`.
- Кнопка «Волна» на hero ставит команду `start_wave` (через dispatcher
  `wait_idle`).
- Закрытие окна сохраняет prefs в `tmp_path` (`NEUROWAVE_HOME`). Ошибка
  записи (каталог только для чтения или monkeypatch `save_preferences` с
  исключением) не мешает закрытию.
- Архитектурный тест запретов из B4.

### B6. Скриншоты для проверки (не коммитить)

После тестов снять offscreen-скриншоты окна с синтетическим треком
(`make_track`): 900×600, 1440×900 и 1440×900 с названием в 300 символов.
Сохранить в `/tmp/claude-0/s/945758177697/scratchpad/ui01-*.png` через
`window.grab().save(...)`. Указать пути в отчёте.

### B7. CI

В джобу «Qt window (offscreen)» (`.github/workflows/tests.yml`) добавить
`tests/test_ui_shell.py` и тесты части A.

### Проверка части B

```
NEUROWAVE_KEYRING=off QT_QPA_PLATFORM=offscreen python3 -m pytest -m "not integration" -q
NEUROWAVE_KEYRING=off QT_QPA_PLATFORM=offscreen python3 -m pytest -q tests/test_ui_qt.py tests/test_ui_unknown_duration.py tests/test_ui_command_errors.py tests/test_ui_shell.py
NEUROWAVE_KEYRING=off QT_QPA_PLATFORM=offscreen python3 -m pytest -m integration -q
ruff check src tests packaging
python3 -m mypy
```

## Общие правила для обоих исполнителей

- Не коммитить и не пушить.
- Не менять `tests/cli_snapshot.json` и существующие тесты.
- Тексты интерфейса — на русском. Не выдумывать данные, измерения и функции:
  то, чего нет, — честная заглушка с этапом.
- Утечки ресурсов — ошибка в pytest (`filterwarnings`): закрывать окна и
  таймеры в фикстурах.
- Ядро (`player.py`, `playback/`, провайдеры, `dispatcher.py`) не трогать.

## Вне объёма UI-01

- Правая панель (Franky / Очередь / Текст), обложки из сети, поиск — UI-02.
- Mini-плеер, fullscreen — UI-05.
- Темы Monochrome и High Contrast — после утверждения.
- Логотип с головой Franky — UI-04: нужны канонические ассеты.
- Перенос `vm.player.outputs()` из GUI-потока в фоновый поток: отметить в
  отчёте как известный долг (`docs/front/ARCHITECTURE.md` просит это
  проверить).
