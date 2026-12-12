# WO-11. Разрезать `cli.py` (A-1)

> **Выполнено** (декабрь 2026). Отличия от плана: `print_json` не понадобился
> и удалён; таблица команд вынесена в `COMMANDS` и `STANDALONE_COMMANDS`, тест
> сверяет её с подкомандами парсера. Остаток A-1 — WO-11b (см. ревью, 7.3).

План для исполнителя. Ревью: [REVIEW-2026-12-07.md](../REVIEW-2026-12-07.md),
раздел A-1 и правила раздела 7.

## Цель

`src/neurowave/cli.py` (≈1300 строк, 21 команда) разрезать на модули в
пакете `src/neurowave/cli_commands/`. **Поведение не меняется**: тот же вывод,
те же коды выхода, тот же JSON. Это перенос кода, а не переписывание.

Почему `cli_commands/`, а не `cli/` из ревью: модуль `cli.py` и пакет `cli/`
не могут жить рядом, а `cli.py` должен остаться (точка входа
`neurowave.cli:main` в `pyproject.toml`, `__main__.py`, тесты читают
исходник `cli.py`). Пакет `cli_commands/` уже есть и содержит `parser.py`.

## Целевая раскладка

```
src/neurowave/cli.py                 # фасад: main(), _dispatch(), сигналы, реэкспорты
src/neurowave/cli_commands/
  __init__.py                        # докстринг обновить: что где лежит
  parser.py                          # уже есть, НЕ ТРОГАТЬ
  context.py                         # API_HOSTS, Context, _context, _resolve_provider_id,
                                     # _build_backend, _require_token, _require_capability,
                                     # _persist_refreshed_token
  render.py                          # _console_listener, _print_account, print_json()
  account.py                         # _cmd_login, _cmd_logout, _cmd_me
  catalog.py                         # _cmd_search, _cmd_library, _cmd_playlists,
                                     # _cmd_like, _cmd_unlike
  remote.py                          # _cmd_devices, _cmd_connect, _cmd_remote, _match_device
  sound.py                           # _cmd_output, _cmd_sound
  playback.py                        # _cmd_status, _cmd_wave, _cmd_play, _cmd_playlist,
                                     # _cmd_app, _cmd_tray, _build_player, _start_mpris,
                                     # _stop_quietly, _play_session, _run_session,
                                     # _wait_for_seconds, _still_playing, _handle_key
  system.py                          # _cmd_providers, _cmd_cache
  doctor.py                          # YANDEX_MUSIC_MIN_VERSION, _version_pair,
                                     # _provider_dependency_checks, _cmd_doctor, _probe_network
```

Имена функций **не переименовывать** (подчёркивания остаются): на них
ссылаются тесты и реэкспорт. `render.print_json(data, *, indent=None)` —
единственная новая функция: обёртка над
`print(json.dumps(data, ensure_ascii=False, indent=indent))`. Заменять ею
вызовы можно, только если вывод байт-в-байт тот же (`indent` тот же).

## Правила импорта

1. Модули команд импортируют только из `..` (ядро) и из соседей
   `cli_commands.*`. **Никогда** не из `neurowave.cli` — иначе цикл.
2. Направление: `parser`, `context`, `render` ← команды ← `cli.py`.
   `context` и `render` не импортируют модули команд.
3. Ленивые импорты внутри функций (`.ui.app`, `.integrations.tray`,
   `.integrations.mpris_dbus`) остаются ленивыми: тест проверяет, что
   `import neurowave.cli` не тянет PySide6, `dbus_next` и т. п.
   В модуле пакета это `from ..ui.app import ...` (две точки).
4. `parser.py` не импортирует ничего из пакета (тест
   `test_parser_module_uses_only_stdlib_and_package_imports`).
5. Логгер в каждом новом модуле: `log = logging.getLogger(__name__)`.

## `cli.py` после переноса

- Докстринг модуля, `main()`, `_dispatch()`, `_raise_interrupt`,
  `_install_signal_handlers`, `log`.
- `_dispatch` строит таблицу команд из импортированных функций, как сейчас.
- Реэкспорт в форме `from .cli_commands.X import name as name` (линтер
  считает это явным реэкспортом) для всех имён, которые нужны снаружи.
  Минимум (проверяется тестами):
  `main, build_parser, _add_playback_options, DEFAULT_SEARCH_LIMIT,
  Context, _print_account, _handle_key, API_HOSTS, _persist_refreshed_token,
  _probe_network, probe_sinks, probe_mpv_devices`.
  Плюс все остальные `_cmd_*`, чтобы ничего снаружи не сломалось.
- Тест `test_cli_module_keeps_no_private_parser_copy` читает исходник
  `cli.py`: там не должно быть `def build_parser(`, `def
  _add_playback_options(`, `add_subparsers(`.

## Ловушка: monkeypatch по старому пути

Три теста подменяют имена в `neurowave.cli`. После переноса код вызывает
имя из своего модуля, и подмена в `neurowave.cli` перестанет работать:

| Тест | Сейчас | Станет |
|---|---|---|
| `tests/test_cli_contract.py::test_doctor_does_not_probe_yandex_for_unknown_provider` | `monkeypatch.setattr(cli, "_probe_network", ...)` | `from neurowave.cli_commands import doctor` → `monkeypatch.setattr(doctor, "_probe_network", ...)` |
| `tests/test_devices.py` (2 теста, строки ~240, ~259) | `"neurowave.cli.probe_mpv_devices"`, `"neurowave.cli.probe_sinks"` | путь к модулю, где эти имена вызываются после переноса (`neurowave.cli_commands.sound.…` или где окажутся) |

**Это единственные разрешённые правки тестов**: меняется только цель
подмены, а не проверки. Других правок в существующих тестах нет. Перед
переносом найди остальные такие места:
`grep -rn "neurowave\.cli\.\|setattr(cli" tests`.

## Что нельзя

- Менять `tests/cli_snapshot.json`, тексты сообщений, порядок проверок
  `doctor`, коды выхода, формат JSON.
- Менять логику команд, «улучшать» код по дороге, переименовывать.
- Трогать файлы вне `src/neurowave/cli.py`, `src/neurowave/cli_commands/`,
  трёх строк тестов из таблицы, нового теста архитектуры и этого плана.
- Коммитить и пушить: проверку и коммит делает оркестратор.

## Порядок работы

Переносить по одному модулю и прогонять тесты после каждого шага
(`pytest -q -x tests/test_cli_contract.py tests/test_cli_architecture.py`
быстро, полный прогон — в конце шага). Последовательность:

1. `context.py` (+ `render.py`): самые зависимые от остальных.
2. `doctor.py`, `system.py` (команды без `Context`), сразу поправить цель
   monkeypatch для `_probe_network`.
3. `account.py`, `catalog.py`, `remote.py`.
4. `sound.py` (+ цели monkeypatch для `probe_*` в `test_devices.py`).
5. `playback.py`.
6. Почистить `cli.py`: убрать неиспользуемые импорты (ruff скажет),
   обновить докстринги `cli.py` и `cli_commands/__init__.py`.

## Новый тест

В `tests/test_cli_architecture.py` добавить:

- `test_cli_facade_is_small`: в `cli.py` меньше 200 строк, в нём нет
  `def _cmd_`.
- `test_command_modules_do_not_import_cli_facade`: AST-обход каждого
  `cli_commands/*.py`; ни один не импортирует `neurowave.cli` / `..cli`
  (`ImportFrom` с `module == "cli"` и `level >= 1`, или `neurowave.cli`).
- `test_every_command_has_a_handler`: каждая подкоманда из
  `build_parser()` есть в таблице `_dispatch` (подкоманды берутся из
  `parser._subparsers._group_actions[0].choices`). Если таблицу удобнее
  вынести в константу `COMMANDS` в `cli.py`, сделай это без изменения
  поведения.

## Проверка (всё должно быть зелёным)

```bash
ruff check src tests
NEUROWAVE_KEYRING=off QT_QPA_PLATFORM=offscreen python3 -m pytest -q -m "not integration"
NEUROWAVE_KEYRING=off python3 -m pytest -q -m integration
python3 -m neurowave --version
python3 -m neurowave --help
```

Ожидание: 755 тестов (+ новые), 0 упавших; integration — 1 skip (нет звукового
сервера). `git diff --stat tests/cli_snapshot.json` пустой.

Отчёт исполнителя: таблица «функция → модуль», размер `cli.py` до/после,
список изменённых строк в тестах, вывод последних строк прогонов, и всё, что
пришлось сделать не по плану (с причиной).
