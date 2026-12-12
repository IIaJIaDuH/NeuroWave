# WO-12c. mypy для ядра (T-2)

> **Выполнено** (декабрь 2026). Сверх плана: `providers` и
> `providers.catalog` добавлены во второй уровень; тест проверяет и наличие
> mypy в `dev` и в CI. Остаток (`ui`, `integrations`) — WO-18.

План для исполнителя. Ревью: T-2 и правила раздела 7. Шаг 3 из 3 для WO-12
(12a — протоколы, 12b — события, 12c — этот план). Выполнять **после** WO-12b.

## Исходное состояние (замер оркестратора, mypy 2.3, `--python-version 3.10`)

- Весь пакет в режиме по умолчанию: **62 ошибки в 15 файлах**, из них 46 — в
  `integrations/mpris_dbus.py` (27, аннотации dbus-next вида `"s"`),
  `ui/soundlab.py` (8), `integrations/tray.py` (6), `ui/app.py` (4).
- Ядро с `--disallow-untyped-defs`: единицы ошибок на модуль (`logs.py` 3,
  `providers/registry.py` 3, `storage/secrets.py` 2 и т. д.).

Цифры могли сдвинуться после WO-12b — перемерь в начале и приведи в отчёте.

## Цель

mypy в CI, зелёный, с тремя уровнями строгости:

| Уровень | Модули | Настройки |
|---|---|---|
| 1. Строгое ядро | `domain`, `queue`, `state`, `config`, `streams`, `logs`, `events`, `dispatcher`, `storage.*`, `net.*`, `providers.base`, `providers.protocols`, `providers.registry`, `providers.router` | `disallow_untyped_defs`, `disallow_incomplete_defs`, `check_untyped_defs`, `no_implicit_optional`, `warn_return_any` |
| 2. Остальное ядро | `player`, `audio.*`, `cli`, `cli_commands.*`, `providers.<id>.*`, совместимые пакеты `yandex`/`soundcloud`/`spotify`/`local` | режим по умолчанию + `check_untyped_defs` |
| 3. Пока без проверки | `ui.*`, `integrations.*` | `ignore_errors = true` с комментарием «WO-12c: Qt/D-Bus — отдельной задачей» |

Глобально: `python_version = "3.10"`, `files = ["src/neurowave"]`,
`warn_unused_ignores = true`, `warn_redundant_casts = true`,
`show_error_codes = true`. Сторонние библиотеки без типов —
`ignore_missing_imports` **точечно** через `[[tool.mypy.overrides]]` для
`yandex_music.*`, `tinytag.*`, `keyring.*`, `dbus_next.*`, `PySide6.*`
(не глобально).

## Что сделать

1. `pyproject.toml`: `mypy>=1.10` в extra `dev`; секция `[tool.mypy]` и
   overrides по таблице.
2. `.github/workflows/tests.yml`: джоба `mypy` (Python 3.12,
   `pip install -e .[dev]`, `mypy`), по образцу джобы `ruff`.
3. Исправить все ошибки уровней 1–2 **без изменения поведения**:
   - аннотации, сужение `Optional` (`if x is None: …`), локальные переменные
     вместо повторных вызовов (пример: `providers/router.py` —
     `self.info(self._default).title if self.info(self._default) else …`
     → `info = self.info(...)`);
   - если ошибка указывает на **настоящий баг** (например,
     `storage/db.py`: `int()` от `int | None`; `providers/registry.py`:
     «No return value expected») — разберись, опиши в отчёте, что именно
     могло сломаться, и исправь минимально с тестом, который падает на
     старом коде. Если бага нет (mypy не видит инвариант) — сужение или
     `assert` с комментарием, почему значение не `None`;
   - `# type: ignore[код]` — только с кодом ошибки и комментарием-причиной в
     той же строке. Каждый такой случай перечислить в отчёте. Ожидаемый
     пример: `providers/base.py` — `Capability(str, Enum).title` перекрывает
     `str.title`; переименование сломало бы API (тексты CLI), поэтому
     `# type: ignore[override]  # публичное имя, см. A-3`.
   - `cast()` — только там, где без него никак, и тоже в отчёт.
4. Ничего не переименовывать в публичном API, не менять сигнатуры
   (кроме добавления аннотаций), не менять тексты.

## Тест

`tests/test_typing_config.py`:

- `test_mypy_config_tiers`: читает `pyproject.toml` (`tomllib` на 3.11+,
  на 3.10 — пропуск `pytest.importorskip("tomllib")`) и проверяет, что
  модули уровня 1 перечислены с `disallow_untyped_defs = true`, а `ui.*` и
  `integrations.*` — единственные с `ignore_errors`. Это защищает от тихого
  ослабления конфигурации.
- Сам прогон mypy в pytest **не** запускать (медленно, нужен mypy) — его
  делает CI.

## Жёсткие правила

- Поведение не меняется (кроме исправленных настоящих багов, каждый с
  тестом). Существующие тесты и `tests/cli_snapshot.json` не менять.
- Вывод CLI байт в байт — сверить скриптом из
  [WO-11b-cli-reports.md](WO-11b-cli-reports.md) с доп. командами из
  [WO-10a-provider-spec.md](WO-10a-provider-spec.md).
- Ленивые импорты остаются ленивыми; импорты только для типов — под
  `if TYPE_CHECKING:`.
- Не коммитить и не пушить.

## Проверка

```bash
python3 -m mypy                       # 0 ошибок, конфиг из pyproject.toml
ruff check src tests
NEUROWAVE_KEYRING=off QT_QPA_PLATFORM=offscreen python3 -m pytest -q -m "not integration"
NEUROWAVE_KEYRING=off python3 -m pytest -q -m integration
```

Отчёт: число ошибок до/после по уровням, список настоящих багов (с тестами),
список `type: ignore` и `cast` с причинами, результат сравнения вывода CLI,
хвосты прогонов, отличия от плана с причинами.
