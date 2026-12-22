# WO-08b. `--verbose` и `neurowave doctor --report`

Ветка `front`. Источник — [ревью, A-5](../REVIEW-2026-12-07.md) и
[ROADMAP](../../ROADMAP.md), раздел «Перед бетой». Остаток WO-08: журнал с
ротацией и маскировкой уже есть (`src/neurowave/logs.py`). Схема: часть A —
черновой исполнитель (чистые функции, без CLI), часть B — исполнитель (CLI,
снимок CLI), проверка и доводка — оркестратор.

## Что есть сейчас

- `logs.configure_logging(log_dir, env)` — уровень из `NEUROWAVE_LOG`
  (`info` по умолчанию, `off` — без журнала), файл
  `$XDG_STATE_HOME/neurowave/neurowave.log` 0600, ротация 1 МБ × 3,
  `redact()` маскирует токены, `Authorization`, query подписанных ссылок,
  зарегистрированные секреты.
- `doctor` (`cli_commands/doctor.py`): `collect_doctor()` → строки
  `DoctorCheck`; `--json` — список.
- `ui/data/settings_model.sanitize(text, home)` — обезличивание для окна
  (дом → `~`, токеноподобные строки).
- Снимок очереди — `state.db`, таблица `queue_state`, JSON
  `Queue.snapshot()`: `items` (треки целиком), `position`, `repeat`,
  `shuffle`, `history`.

## Цель

1. `neurowave --verbose <команда>` — журнал на уровне `debug` (как
   `NEUROWAVE_LOG=debug`); явный флаг сильнее переменной, в том числе `off`.
2. `neurowave doctor --report [DIR]` — обычный вывод `doctor` плюс zip-архив
   для баг-репорта: `report.json` (обезличенное состояние), `logs/`
   (журнал и ротации, повторно обезличенные), `README.txt` (что внутри, по-русски).
   По умолчанию `DIR` = `<каталог журнала>/reports`. Печатает путь к архиву.

## Гейты

1. **Приватность (отдельный тест, главный гейт).** В архиве нет: токенов
   (сохранённых в `TokenStore` любого провайдера и похожих на токен строк из
   журнала), имени пользователя ОС, домашнего каталога в абсолютном виде,
   путей и имён локальных музыкальных файлов (`local_music_dir` и всё под
   ним), названий треков и артистов из очереди, логина/аккаунта, id
   аудиоустройства целиком (в id Bluetooth бывает MAC-адрес).
2. Архив создаётся атомарно (временный файл → `os.replace`), права 0600,
   каталог 0700. Имя `neurowave-report-YYYYMMDD-HHMMSS.zip` (UTC); занято —
   суффикс `-2`, `-3`…
3. `doctor --report` не трогает состояние: `state.db` открывается только для
   чтения (`sqlite3` URI `mode=ro`), без миграций; нет файла — очереди нет в
   отчёте («нет данных»), не ошибка. Битый `config.json` — отчёт всё равно
   собирается со значениями по умолчанию и отметкой «config.json не читается».
4. Сбой записи архива — `Ошибка: не удалось сохранить отчёт.` + код 2;
   текст исключения и путь не печатаются (в журнал — тип исключения).
5. Код выхода `doctor --report` — как у `doctor` (0 / 1), если архив записан.
6. `--json` с `--report`: объект `{"checks": [...], "report": "<путь>"}`. Без
   `--report` вывод `doctor --json` прежний (список).
7. `tests/cli_snapshot.json` меняется **осознанно и только** добавлением
   `--verbose` (глобально) и `--report` (у `doctor`) — с их справкой. Всё
   остальное в снимке прежнее (тест сравнивает).
8. Без новых флагов вывод CLI байт в байт прежний (скрипт сравнения).
9. Тест первым; ruff, mypy, весь набор зелёные.

---

## Часть A — черновой исполнитель (чистые функции, без argparse)

### A1. `--verbose` в журнале — `src/neurowave/logs.py`

`configure_logging(log_dir, env=None, *, verbose: bool = False)`: при
`verbose=True` уровень `logging.DEBUG` независимо от `NEUROWAVE_LOG` (и при
`off` тоже). Вспомогательная `effective_level(env, verbose) -> int | None`.
Docstring модуля — строка про `--verbose`.

Тесты (`tests/test_logs.py` или рядом с существующими тестами журнала):
verbose → DEBUG; verbose при `NEUROWAVE_LOG=off` → журнал есть, DEBUG; без
verbose — прежнее поведение (все существующие тесты зелёные).

### A2. Обезличивание и сборка отчёта — новый `src/neurowave/report.py`

Без Qt и argparse. Импорты только из ядра (`logs.redact`, `config`,
`audio.devices.classify`).

```python
@dataclass(frozen=True)
class Anonymizer:
    home: str                 # os.path.expanduser("~")
    user: str | None          # getpass.getuser(), если получилось
    music_dir: str | None     # развёрнутый local_music_dir, если задан
    def __call__(self, text: str) -> str
        # 1) logs.redact(text)
        # 2) music_dir (и его file:// вид, с %-кодированием тоже) → «<папка музыки>»;
        #    всё, что дальше по пути до пробела/кавычки, — тоже: «<папка музыки>/…»
        # 3) home → «~»
        # 4) user (если len >= 3) как отдельное слово → «<пользователь>»
        # Порядок важен: музыка раньше дома (она обычно внутри дома).

def settings_summary(settings: Settings) -> dict[str, Any]
    # белый список: provider, audio_backend, volume, repeat, shuffle,
    # cache_quota_gb, cache_ttl_days, dsp_profile (встроенный id — как есть;
    # свой профиль — «свой»), custom_profiles — только число,
    # audio_output — только вид: classify(id) (bluetooth/hdmi/…) или «auto»,
    # local_music_dir — только bool «задана», reduced_motion,
    # autoplay_wave_feedback. Новые поля Settings в отчёт сами НЕ попадают.

def queue_summary(payload: Mapping[str, Any] | None) -> dict[str, Any]
    # None/мусор → {"available": False}
    # иначе: available, tracks (число), position, repeat, shuffle,
    # providers: {провайдер: число треков} (по префиксу ключа `provider:id`
    # или полю provider; неизвестно — «unknown»), history (только длина).
    # Ни названий, ни id треков, ни артистов.

def build_report(*, version: str, provider: Mapping[str, Any],
                 settings: dict[str, Any], queue: dict[str, Any],
                 checks: Sequence[Mapping[str, Any]], notes: Sequence[str],
                 anonymize: Callable[[str], str], now: datetime) -> dict[str, Any]
    # {"format": 1, "created": now UTC ISO, "version", "python": platform.python_version(),
    #  "system": platform.system() + " " + platform.release(),
    #  "provider": {...}, "settings": ..., "queue": ..., "doctor": [{check, ok, detail}],
    #  "notes": [...]}; detail и notes проходят через anonymize.

def write_report_archive(target_dir: Path, report: Mapping[str, Any],
                         log_files: Sequence[Path], anonymize: Callable[[str], str],
                         now: datetime) -> Path
    # zip (ZIP_DEFLATED): report.json (ensure_ascii=False, indent=2),
    # logs/<имя> — каждый файл прочитан как текст (errors="replace") и
    # пропущен через anonymize построчно; нечитаемый — пропуск + запись в
    # notes README; README.txt — что внутри и что убрано (по-русски).
    # Каталог 0700, временный файл в нём → os.replace, chmod 0600, имя по гейту 2.

def log_files(log_dir: Path) -> list[Path]
    # neurowave.log и neurowave.log.1…N, которые существуют, по порядку.
```

Тесты `tests/test_report.py`:
- `Anonymizer`: токен `y0_…`, `OAuth …`, зарегистрированный секрет;
  `/home/ivan-petrov/Music/Artist - Song.flac` при music_dir
  `/home/ivan-petrov/Music` → без «Artist», «Song», «ivan-petrov»;
  `file:///home/ivan-petrov/Music/A%20B.mp3` — тоже; дом вне музыки → `~/…`;
  имя пользователя в тексте → `<пользователь>`; короткое имя (`ab`) не
  трогает обычный текст.
- `settings_summary`: Bluetooth-выход `pulse/bluez_output.AA_BB_CC_DD_EE_FF.1`
  → вид без MAC; свой профиль → «свой»; путь музыки не попадает; список
  ключей — ровно белый список.
- `queue_summary`: два трека Яндекса и один локальный → числа по
  провайдерам, в `json.dumps` результата нет ни названий, ни id; `None` и
  мусор → `available: False`.
- `write_report_archive`: состав архива, права 0600/0700, атомарность (нет
  временных файлов после записи и после исключения при записи), занятое имя
  → `-2`, журнал с токеном и путём музыки в архиве обезличен.

---

## Часть B — исполнитель (CLI)

### B1. `--verbose` — `cli_commands/parser.py`, `cli.py`

Глобальный флаг `--verbose` (`action="store_true"`, справка «подробный
журнал (как NEUROWAVE_LOG=debug)»). `main()` передаёт
`verbose=args.verbose` в `configure_logging`.

### B2. `doctor --report [DIR]` — `parser.py`, `cli_commands/doctor.py`

- `doctor`: `--report`, `nargs="?"`, `const=""`, `default=None`,
  `metavar="DIR"`, справка «сохранить архив для баг-репорта: журнал и
  обезличенное состояние».
- `collect_report(requested_provider, checks) -> (report, log_files,
  anonymizer)` в `doctor.py`: настройки (`ConfigStore.load`, битый →
  `Settings()` + note), провайдер (id, название, возможности —
  `capabilities` как строки, есть ли токен — bool), очередь из `state.db`
  только для чтения, `register_secret` для токенов всех провайдеров
  (`TokenStore(...).load()` в `try`: keyring может быть недоступен),
  `Anonymizer(home, user, music_dir)`, где `music_dir` — **действующая**
  папка: `providers.local.adapter.default_root(settings)` (пустая настройка =
  `~/Music`), а не только `local_music_dir`.
- `_cmd_doctor`: если `args.report is not None` — после проверок
  `write_report_archive(Path(args.report) if args.report else <log_dir>/reports, ...)`.
  Текст: после обычного вывода — `Отчёт: <путь>` и `Внутри журнал и
  обезличенное состояние; перед отправкой архив можно открыть и
  проверить.` JSON — по гейту 6. Ошибка записи — по гейту 4.

### B3. Снимок CLI — `tests/cli_snapshot.json`

Обновить только записи `--verbose` (global_options, общая справка) и
`doctor` (`--report`, справка подкоманды) — тем же способом, каким снимок
построен в `tests/test_cli_contract.py` (`_option_info`, нормализация
пробелов). В отчёте исполнителя — дифф снимка.

### B4. Тесты

- `tests/test_cli_report.py` (интеграция через `main([...])` с `--home` во
  временном каталоге, у которого в пути «имя пользователя»
  `ivan-petrov`; `getpass.getuser` подменён на него):
  - **приватность**: сохранён токен провайдера, журнал содержит этот
    токен, путь локального файла под `local_music_dir`, подписанную ссылку;
    в `state.db` — очередь с треками «Секретная песня»; `audio_output` —
    Bluetooth с MAC. Распаковать архив, проверить, что ни одного из этих
    значений нет ни в одном файле, нет `ivan-petrov` и абсолютного пути
    временного дома;
  - `--report DIR` и без DIR (каталог по умолчанию), права файла 0600;
  - `--json --report` → объект с `checks` и `report`;
  - нет `state.db` и битый `config.json` → архив есть, отметки в `notes`,
    файл настроек не изменён;
  - каталог для записи недоступен → код 2, «не удалось сохранить отчёт»,
    без пути и Traceback;
  - `--verbose` → в журнале есть строка уровня DEBUG; без него — нет.
- Существующие тесты контракта CLI зелёные с обновлённым снимком.

---

## Порядок проверки (оркестратор)

Набор, integration, ruff, mypy; сравнение вывода CLI с HEAD — без новых
флагов совпадает (разница только в `--help` общей и `doctor --help`);
ручной прогон `doctor --report` и просмотр архива глазами.
