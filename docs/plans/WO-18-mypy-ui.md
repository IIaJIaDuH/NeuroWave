# WO-18. mypy для `ui` и `integrations` (остаток T-2)

> **Выполнено** (декабрь 2026). Выбран `cast` для `QApplication.instance()`
> (в проекте не создаются `QCoreApplication`/`QGuiApplication`) и для
> `state["length"]`; вынос интерфейсов dbus-next в подмодуль не делался.

Ревью: [REVIEW-2026-12-07.md](../REVIEW-2026-12-07.md), T-2. Продолжает
[WO-12c](WO-12c-mypy.md).

## Цель

Снять `ignore_errors = true` с `neurowave.ui.*` и `neurowave.integrations.*`.
Эти модули переходят на второй уровень (по умолчанию плюс
`check_untyped_defs`), как остальное ядро. Поведение не меняется.

## Замер оркестратора

Замер сделан на HEAD 2640bab: локально установлены PySide6 6.12.1 и
dbus-next 0.2.3, override с `ignore_errors` убран. Результат — 46 ошибок в
5 файлах.

| Файл | Ошибки | Что это |
|---|---|---|
| `integrations/mpris_dbus.py` | 23 `name-defined`, 3 `valid-type`, 1 `no-redef` | dbus-next задаёт D-Bus-сигнатуры строковыми аннотациями (`-> "s"`, `-> "a{sv}"`), а свойство с сеттером переопределяет имя `Volume`. ruff для этого файла уже глушит F821/F722 (`pyproject.toml`, `per-file-ignores`) |
| `integrations/tray.py` | 6 `attr-defined` | короткие имена перечислений Qt (`Qt.transparent`, `QPainter.Antialiasing`, `Qt.NoPen`, `QSystemTrayIcon.Information/Warning`), `QApplication.instance()` типизирован как `QCoreApplication` |
| `ui/soundlab.py` | 7 `attr-defined`, 1 `func-returns-value` | `Qt.UserRole`; виджеты в словаре типизированы как `QWidget` (`currentData`, `value`); `lambda ...: item is not None and load_profile(...)` использует `None` как значение |
| `ui/app.py` | 2 `attr-defined`, 1 `union-attr`, 1 `operator` | `Qt.Horizontal`; `last.payload.get('track').label`; `int * state["length"]`, где `state: dict[str, object]` |
| `ui/viewmodel.py` | 1 `union-attr` | `getattr(dsp_status, "mode", None).value` |

**Важно про CI.** Джоба `mypy` ставит только `.[dev]`, без PySide6. Тогда
`PySide6.*` — `ignore_missing_imports`, всё из Qt становится `Any`, и
Qt-ошибки в CI **не видны**. Чтобы проверка была настоящей, джоба `mypy`
должна ставить `.[dev,desktop]` (PySide6-Essentials, dbus-next, keyring), как
и джоба окна.

## Правила для исполнителя

1. Не коммитить и не пушить. Проверку и коммит делает оркестратор.
2. Сначала изменить конфигурацию, чтобы ошибки стали видны. Только потом
   исправлять. Если `tests/test_typing_config.py` проверяет уровни, обновить
   его ожидания: это тест конфигурации, а не поведения. Новое ожидание:
   `ui.*` и `integrations.*` не в `ignore_errors`.
3. Исправлять только аннотациями, сужением типов и полными именами
   перечислений. Логику и тексты не менять.
4. `# type: ignore[...]` допустим только точечно и с причиной в комментарии
   на той же строке. Целые модули не глушить, кроме `mpris_dbus.py` (см.
   ниже).
5. Не менять `tests/cli_snapshot.json`. Тесты не переписывать.

## Шаги

### 1. Конфигурация

- Убрать override с `ignore_errors` для `neurowave.ui.*` и
  `neurowave.integrations.*`. Добавить их в override второго уровня
  (`check_untyped_defs = true`).
- `mpris_dbus.py`: отдельный override с
  `disable_error_code = ["name-defined", "valid-type", "no-redef"]` и
  комментарием: «dbus-next читает D-Bus-сигнатуры из строковых аннотаций, а
  сеттер свойства переопределяет имя — для mypy это не типы». Остальные
  проверки в модуле работают.
  - Проверить, нельзя ли вместо этого вынести интерфейсы dbus-next в
    подмодуль и сузить исключение до него. Если это требует перестройки
    кода, не делать, а написать в отчёте.
- `.github/workflows/tests.yml`, джоба `typing`: `pip install -e '.[dev,desktop]'`.
  Если `desktop` тянет системные библиотеки и падает на ubuntu-latest,
  посмотреть, что ставит джоба «Qt window (offscreen)», и повторить
  (обычно хватает wheel `PySide6-Essentials`). Проверить это локально нельзя:
  описать в отчёте, что именно ставится.

### 2. Qt: полные имена перечислений

PySide6 ≥ 6.6 (минимум из `pyproject.toml`) поддерживает полные имена:

| Было | Стало |
|---|---|
| `Qt.transparent` | `Qt.GlobalColor.transparent` |
| `QPainter.Antialiasing` | `QPainter.RenderHint.Antialiasing` |
| `Qt.NoPen` | `Qt.PenStyle.NoPen` |
| `QSystemTrayIcon.Information`, `.Warning` | `QSystemTrayIcon.MessageIcon.Information`, `.Warning` |
| `Qt.UserRole` | `Qt.ItemDataRole.UserRole` |
| `Qt.Horizontal` | `Qt.Orientation.Horizontal` |

`QApplication.instance() or QApplication(sys.argv)`: сузить через
`isinstance(app, QApplication)`. Если экземпляр другого типа, создать
`QApplication` нельзя (Qt допускает один экземпляр), поэтому бросить
`TrayUnavailable` с понятным текстом. Либо использовать `typing.cast` с
комментарием, почему это безопасно. Выбрать вариант и объяснить в отчёте.
Предпочтителен `cast`, если в проекте нигде не создаётся
`QCoreApplication`/`QGuiApplication` (проверить grep).

### 3. `ui/soundlab.py`

- Виджеты, у которых вызываются `currentData()` и `value()`, хранить с
  настоящими типами (`QComboBox`, `QSlider`/`QSpinBox`/`QDoubleSpinBox`):
  отдельные переменные, `TypedDict` или `cast` в месте чтения.
- `lambda item, _prev: item is not None and load_profile(...)` переписать на
  именованную функцию `on_current_changed(item, _prev) -> None` с `if`.
  Поведение то же.

### 4. `ui/app.py`, `ui/viewmodel.py`

- `last.payload.get('track').label`: взять `track = last.payload.get("track")`
  в локальную переменную и проверить её. Текст статуса тот же.
- `int(seek.value() * state["length"] / 1000)`: `state` — словарь разнотипных
  значений. Заменить на маленький `@dataclass` состояния окна или читать
  `int(cast(int, state["length"]))`. Выбрать минимальное изменение.
- `viewmodel.py:181`: `mode = getattr(dsp_status, "mode", None)` в
  переменную, затем `mode.value if mode is not None else ...`.

## Проверка (выполняет исполнитель перед отчётом)

```
python3 -m mypy                       # с локальным PySide6 и dbus-next: 0 ошибок
NEUROWAVE_KEYRING=off QT_QPA_PLATFORM=offscreen python3 -m pytest -m "not integration" -q
NEUROWAVE_KEYRING=off QT_QPA_PLATFORM=offscreen python3 -m pytest -m integration -q
ruff check src tests packaging
```

Отдельно: окно и трей должны запускаться в offscreen. Если есть тесты окна
(`tests/test_ui*.py`, `test_soundlab*.py`), они зелёные. Дополнительно
выполнить импорт и сборку окна в offscreen — так, как это делает
CI-джоба «Qt window (offscreen)» (посмотреть в `.github/workflows/tests.yml`).

## Отчёт исполнителя

- файлы и что изменено, по файлу;
- каждый `type: ignore` и `cast` с причиной;
- что изменено в CI и почему этого достаточно;
- хвосты команд проверки.
