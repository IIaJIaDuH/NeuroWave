# WO-17. Инструменты: ResourceWarning, метка `stress`, pre-commit, указатель документов

> **Выполнено** (декабрь 2026). Сверх плана: две утечки оказались в коде
> (`HTTPError` в `UrllibTransport`, соединение SQLite при отказе миграции).
> `SMOKE-SPRINT1.md` и `REPORT-2026-11-16.md` оставлены в «Актуальном»: на них
> ссылаются действующие документы. В `test_each_transition_moves_queue_exactly_once`
> ожидания выражены через число раундов (по умолчанию значения прежние).

Ревью: [REVIEW-2026-12-07.md](../REVIEW-2026-12-07.md). Пункты T-5, T-6,
раздел 6 и наблюдение из 7.4 о `ResourceWarning`.

## Цель

1. Тесты больше не оставляют незакрытые сокеты и базы. CI превращает новую
   утечку в ошибку.
2. Тесты потоков помечены меткой `stress`. В CI для них отдельная джоба с
   увеличенным числом итераций.
3. Есть `.pre-commit-config.yaml`: ruff и проверка контракта CLI.
4. Есть `docs/README.md`: что актуально, что в архиве. Тест не даёт новому
   документу остаться без ссылки.

Поведение программы не меняется. Исправлять код в `src/` можно только там,
где утечку даёт он сам, а не тест. Такое исправление сопровождается тестом.

## Правила для исполнителя

1. Не коммитить и не пушить. Проверку и коммит делает оркестратор.
2. Не менять `tests/cli_snapshot.json`.
3. Существующие тесты можно менять только так: закрыть ресурсы (`with`,
   `server.server_close()`, `db.close()`, фикстуры с финализатором) и
   добавить метку `@pytest.mark.stress`. Логику и проверки не менять.
4. Сообщения и комментарии — на русском.
5. Перед началом выполнить `git status`. Если в дереве есть чужие
   незакоммиченные изменения, не трогать их файлы, кроме перечисленных ниже,
   и упомянуть это в отчёте.

## Шаг 1. ResourceWarning

Замер оркестратора на HEAD с
`python3 -m pytest -m "not integration" -W error::ResourceWarning`: обычные
ошибки не падают, потому что предупреждения приходят из финализаторов как
`PytestUnraisableExceptionWarning`. Источники:

| Тест | Что не закрыто |
|---|---|
| `tests/test_cache.py::test_download_rejects_declared_oversize_and_cleans_up` | `socket` 127.0.0.1 — тестовый HTTP-сервер или ответ |
| `tests/test_cache.py::test_download_stops_when_stream_exceeds_limit` | то же |
| `tests/test_net_retry.py::test_transport_returns_http_error_as_response` | `socket`. Проверить `UrllibTransport` в `src/neurowave/net/http.py`: закрывается ли `HTTPError` (у него есть `fp`) после чтения тела. Если нет, это утечка в коде: закрыть в `finally` и добавить тест |
| неизвестный тест | `sqlite3.Connection` (unclosed database). Найти через `python3 -X tracemalloc=20 -m pytest ... -W error::ResourceWarning` или по одному файлу |

Порядок:

1. Сначала включить строгий режим в `pyproject.toml`, в
   `[tool.pytest.ini_options]`:
   ```toml
   filterwarnings = [
       "error::ResourceWarning",
       "error::pytest.PytestUnraisableExceptionWarning",
   ]
   ```
   Убедиться, что перечисленные тесты падают: это и есть красный тест.
2. Закрыть ресурсы. Для HTTP-серверов в тестах вынести, если удобно, общую
   фикстуру в `tests/conftest.py` (`serve_forever` в daemon-потоке, затем
   `shutdown()` и `server_close()` в финализаторе), но только если это не
   меняет проверки тестов.
3. Прогнать весь набор: и `-m "not integration"`, и `-m integration`.
   - Если всплывут другие unraisable-предупреждения (Qt, mpv, потоки),
     сначала их исправить.
   - Если это невозможно без изменения логики, не ослаблять фильтр целиком,
     а добавить точечный `ignore` с комментарием о причине. Каждый такой
     случай описать в отчёте.

## Шаг 2. Метка `stress`

1. Зарегистрировать метку в `pyproject.toml` (`markers`):
   `"stress: тесты гонок потоков (R-02, R-05); в CI — отдельная джоба с NEUROWAVE_STRESS_ITERATIONS"`.
2. В `tests/conftest.py` добавить
   `def stress_iterations(base: int) -> int`. Функция возвращает
   `base * int(os.environ.get("NEUROWAVE_STRESS_ITERATIONS", "1"))`.
   Значение меньше 1 или не число — `base`. Добавить тесты для неё.
3. Пометить `@pytest.mark.stress` тесты, которые гоняют несколько потоков или
   долгие циклы ради гонок. Кандидаты (проверить по коду, список не догма):
   - `tests/test_player_concurrency.py`: все тесты-«молотки» с потоками;
   - `tests/test_cache.py`: параллельные writer/reader;
   - `tests/test_seek_readiness.py`: тесты с потоками seek, переключения и
     остановки;
   - `tests/test_wave_session.py::test_long_wave_session_keeps_queue_bounded`
     (200 итераций);
   - `tests/test_prefetch.py`, если там есть гонки отмены (файл может
     появиться из WO-16).
4. В помеченных тестах заменить фиксированное число итераций на
   `stress_iterations(N)` с тем же `N`. По умолчанию поведение то же.
5. Помеченные тесты **остаются** в обычном прогоне. Метка нужна для
   отдельного усиленного прогона, а не для исключения.
6. CI (`.github/workflows/tests.yml`): новая джоба `stress`, имя
   «stress (Python 3.12)». Установка как в pytest-джобе, затем
   `NEUROWAVE_STRESS_ITERATIONS=10 python -m pytest -m stress -p no:randomly`.
   Флаг `-p no:randomly` безвреден без плагина. Если pytest на нём падает,
   флаг убрать и отметить это в отчёте.
7. Тест: в репозитории есть хотя бы 5 тестов с меткой `stress`. Проверка
   через `pytest --collect-only -m stress -q` в subprocess или через разбор
   AST тестовых файлов — выбрать надёжный и быстрый способ.

## Шаг 3. pre-commit

`.pre-commit-config.yaml` в корне:

- `https://github.com/astral-sh/ruff-pre-commit` с `rev`, равным
  установленной версии ruff (`ruff --version`, сейчас 0.16.9; проверить, что
  такой тег существует, иначе взять ближайший существующий и сказать об этом
  в отчёте). Хук `ruff` с аргументами как в CI: файлы `src`, `tests` и
  `packaging`. Без `--fix` по умолчанию, чтобы хук не правил код молча.
- Локальный хук `cli-contract`:
  - `language: system`;
  - `entry: python -m pytest tests/test_cli_contract.py -q`;
  - `pass_filenames: false`;
  - `files: ^(src/neurowave/(cli\.py|cli_commands/)|tests/(cli_snapshot\.json|test_cli_contract\.py))`.
- В `pyproject.toml` `dev` добавить `"pre-commit>=3"`.
- В корневом `README.md`, в разделе для разработчиков (если его нет — в
  «Быстрый старт»), добавить 3–4 строки: `pip install -e '.[dev]'`,
  `pre-commit install`, как прогнать тесты, ruff и mypy.
- Тест: файл существует, содержит оба хука, а `files`-регэксп локального хука
  компилируется и совпадает с `src/neurowave/cli_commands/playback.py` и
  `tests/cli_snapshot.json`, но не с `src/neurowave/player.py`. YAML
  разбирать, только если `yaml` доступен (`pytest.importorskip("yaml")`).
  Иначе проверять текстом.

Запускать `pre-commit install` в репозитории не нужно: сети на GitHub может
не быть.

## Шаг 4. `docs/README.md`

Указатель на русском, каждой строке — одна строка описания:

- **Актуальное:** `SPEC.md`, `ARCHITECTURE.md`, `IMPLEMENTATION.md`,
  `ROADMAP.md`, `REVIEW-2026-12-07.md`, `RISKS.md`, `BETA-CHECKLIST.md`,
  `THIRD-PARTY-NOTICES.md`, `decisions/` (ADR, перечислить 0001–0007 с
  названиями из заголовков), `features/usb-mixtape/`, `plans/` (рабочие
  планы WO из ревью).
- **Архив** (исторические, не обновляются): `SPRINT0-MEASUREMENTS.md`,
  `REPORT-2026-11-16.md`, `QA-RUN-2026-11-16.md`, `SMOKE-SPRINT1.md`,
  `COMPARISON-CLOUDMUS-YAMUSIC.md`.
  - Прежде чем записать документ в архив, проверить его содержание. Если он
    явно ещё используется (на него ссылается актуальный документ как на
    действующий), поставить его в «Актуальное» и объяснить это в отчёте.

В корневом `README.md`, в разделе «Документация», добавить ссылку на
`docs/README.md`.

Тест в `tests/test_docs_index.py`:

- каждый `*.md` верхнего уровня `docs/` и каждый каталог в `docs/`
  упомянут в `docs/README.md`;
- все относительные ссылки в `docs/README.md` указывают на существующие
  файлы.

## Проверка (выполняет исполнитель перед отчётом)

```
NEUROWAVE_KEYRING=off QT_QPA_PLATFORM=offscreen python3 -m pytest -m "not integration" -q
NEUROWAVE_KEYRING=off QT_QPA_PLATFORM=offscreen python3 -m pytest -m integration -q
NEUROWAVE_KEYRING=off QT_QPA_PLATFORM=offscreen NEUROWAVE_STRESS_ITERATIONS=10 python3 -m pytest -m stress -q
ruff check src tests packaging
python3 -m mypy
```

## Отчёт исполнителя

- изменённые и новые файлы;
- для каждого источника `ResourceWarning`: причина и исправление (тест или
  код);
- список тестов с меткой `stress`;
- точечные `ignore` в `filterwarnings`, если они появились, и почему;
- хвосты вывода команд проверки и время прогона `-m stress` с
  `NEUROWAVE_STRESS_ITERATIONS=10`.

## Вне объёма

- `--verbose` и `doctor --report` (WO-08b): ждут решения по снимку CLI.
- mypy для `ui` и `integrations` (WO-18).
