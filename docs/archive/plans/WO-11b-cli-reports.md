# WO-11b. Жизненный цикл `Context` и отчёты `status`/`doctor` (остаток A-1)

> **Выполнено** (декабрь 2026), по плану. Оркестратор дополнительно сверил
> `status` с ограниченной громкостью и историей (вывод совпал) и вынес сборку
> адаптера до передачи ресурсов в `Context`.

План для исполнителя. Предыдущий шаг — [WO-11-cli-split.md](WO-11-cli-split.md)
(перенос `cli.py` в `cli_commands/`). Ревью: раздел A-1 и правила раздела 7.

## Цель

Две независимые части, делать по порядку:

- **A. Исправление утечки.** `_context()` открывает `Database` до проверки
  провайдера. Если `get_spec()` бросает `UnknownProvider` (или любой следующий
  шаг падает), база не закрывается. Перевести сборку и закрытие `Context` на
  `contextlib.ExitStack`.
- **B. Данные отдельно от вывода** для двух команд, которые пригодятся окну и
  будущему `doctor --report` (WO-08b): `status` и `doctor`. Команда собирает
  отчёт (dataclass), `render.py` печатает его текстом, JSON — тот же словарь,
  что сейчас.

Остальные команды (`search`, `library`, `sound`, `output`, …) **не трогать**:
их вывод либо зависит от сети, либо переплетён с объектами профилей, и выгода
от переписывания меньше риска. Это осознанное решение, не недоделка.

## Жёсткие правила

- Вывод (stdout и stderr), коды выхода и JSON **байт в байт** прежние.
  `tests/cli_snapshot.json` не трогать. Тексты сообщений на русском не менять.
- Сначала падающий тест, потом исправление (часть A).
- Существующие тесты не менять. Если какой-то тест мешает — остановиться и
  описать это в отчёте, а не править тест.
- Модули `cli_commands/*` не импортируют `neurowave.cli` (это проверяет тест).
- Не коммитить и не пушить: проверку и коммит делает оркестратор.
- Трогать только: `src/neurowave/cli.py`, `src/neurowave/cli_commands/
  {context,render,doctor,playback}.py`, новые тесты в
  `tests/test_cli_lifecycle.py` и `tests/test_cli_reports.py`.

## Часть A. `Context` и `ExitStack`

Сейчас (`cli_commands/context.py`, `cli.py::_dispatch`):

```python
ctx = _context(args)
try:
    return COMMANDS[args.command](args, ctx)
finally:
    if args.command not in {"login", "logout"}:
        _persist_refreshed_token(ctx)
    ctx.db.close()
```

Сделать:

1. В `Context` поле `_resources: contextlib.ExitStack =
   field(default_factory=contextlib.ExitStack, repr=False)`, методы
   `close()` (закрывает `_resources`, повторный вызов безопасен),
   `__enter__` (возвращает `self`), `__exit__` (вызывает `close()`, исключение
   не глушит).
2. `_context()`: создать `ExitStack` в начале; сразу после
   `Database(...)` — `stack.callback(db.close)`. Всю дальнейшую сборку обернуть
   так, чтобы при любом исключении стек закрылся и исключение ушло дальше.
   При успехе передать ресурсы в `Context` через `stack.pop_all()`.
3. `_dispatch`:

   ```python
   with _context(args) as ctx:
       try:
           return COMMANDS[args.command](args, ctx)
       finally:
           if args.command not in {"login", "logout"}:
               _persist_refreshed_token(ctx)
   ```

   Порядок важен и сохраняется: сначала сохранить токен, потом закрыть базу.
4. `ctx.db.close()` больше нигде не вызывать вручную.

Тесты (`tests/test_cli_lifecycle.py`). Подменять `Database` в
`neurowave.cli_commands.context` подклассом, который считает вызовы `close()`
(наследоваться от настоящего `neurowave.storage.Database`, чтобы всё прочее
работало):

- `test_database_closed_when_provider_is_unknown`:
  `main(["--home", tmp, "--provider", "no-such-provider", "status"])` → код 2,
  база закрыта ровно один раз. **На текущем коде должен падать** (закрытий 0).
- `test_database_closed_when_adapter_build_fails`: подменить
  `ProviderRouter.adapter` (в `neurowave.cli_commands.context`) на функцию,
  бросающую `NeuroWaveError` → база закрыта один раз.
- `test_database_closed_once_after_command`: `status` → код 0, закрыта один раз.
- `test_token_persisted_before_database_closed`: записать порядок событий
  (подменить `_persist_refreshed_token` в `neurowave.cli` — это имя
  `_dispatch` ищет в своём модуле — и `close` у базы); порядок
  `["persist", "close"]`.
- `test_context_close_is_idempotent`: `ctx.close(); ctx.close()` — одно
  закрытие базы.

Перед тем как писать тесты, проверь, что `main` с неизвестным провайдером
сейчас действительно возвращает 2 (UnknownProvider — подкласс
`NeuroWaveError`); если иначе — зафиксировать фактический код.

## Часть B. Отчёты `status` и `doctor`

### `doctor` (`cli_commands/doctor.py`, `render.py`)

- Dataclass `DoctorCheck(name: str, ok: bool, detail: str)` с методом
  `to_dict() -> {"check": name, "ok": ok, "detail": detail}` (ключи и порядок
  как в текущем JSON).
- `collect_doctor(requested_provider: str | None) -> list[DoctorCheck]` —
  весь сбор проверок из `_cmd_doctor` без единого `print`. Логика, порядок
  проверок и тексты `detail` — те же. `_resolve_provider_id(args, settings)`
  принимает `args`: передай ему `argparse.Namespace(provider=requested_provider)`
  или вынеси разрешение имени так, чтобы поведение не изменилось.
  `_probe_network` по-прежнему ищется в модуле `doctor` (на это рассчитан
  monkeypatch в `tests/test_cli_contract.py`).
- `_provider_dependency_checks` пусть возвращает как раньше кортежи —
  оборачивай их в `DoctorCheck` в `collect_doctor`. Его вызывают тесты?
  Проверь `grep -rn _provider_dependency_checks tests`; если да — сигнатуру
  не менять.
- `render.render_doctor_text(checks) -> None`: печать строк `✓/✗` и итоговой
  фразы ровно как сейчас.
- `_cmd_doctor(args)`: `checks = collect_doctor(getattr(args, "provider",
  None))`; JSON — `print(json.dumps([c.to_dict() for c in checks],
  ensure_ascii=False, indent=2))`; текст — `render_doctor_text(checks)`.
  Код выхода: `0 if all ok else 1` в обоих режимах, как сейчас.

### `status` (`cli_commands/playback.py`, `render.py`)

- Dataclass `StatusReport` в `playback.py` (или новом `cli_commands/
  reports.py`, если так чище): `data: dict[str, Any]` — ровно тот словарь,
  что сейчас уходит в JSON; плюс то, что нужно только тексту:
  `recent: list[Track]` (для `track.label`), `volume_limited: bool`.
- `collect_status(ctx) -> StatusReport` — без `print`.
- `render.render_status_text(report) -> None` — печатает ровно те же строки,
  беря значения из `report.data` (`home`, `provider.title/id`,
  `token.required/present/backend`, `backend`, `audio_output`, `volume`,
  `volume_effective`, `cache.mb/quota_mb/files`) и из `report.recent`,
  `report.volume_limited`. Сверь каждую строку со старым кодом: например,
  «Каталог состояния» печатал `ctx.paths.config_dir.parent`, а в
  `data["home"]` лежит `str(...)` того же значения — вывод одинаков.
- `_cmd_status`: `report = collect_status(ctx)`; JSON как сейчас (`indent=2`);
  иначе `render_status_text(report)`; код 0.

Тесты (`tests/test_cli_reports.py`):

- `collect_doctor` возвращает `DoctorCheck`, имена проверок совпадают с
  `[item["check"] for item in json]` из `main([... "--json", "doctor"])`
  (подменить `_probe_network` в модуле `doctor`, чтобы не ходить в сеть).
- `collect_status(ctx)` без вывода (capsys пуст), `report.data` равен JSON
  из `main([... "--json", "status"])`.

## Проверка байт-в-байт (обязательно)

Скрипт сравнения вывода старой и новой версии. Он запускает CLI из двух
каталогов исходников с фиксированным `PYTHONHASHSEED` и общим набором команд:

```bash
S=/tmp/claude-0/s/945758177697/scratchpad   # каталог для временных файлов
git -C /home/user/NeuroWave worktree add -q --detach $S/wt-base HEAD
cat > $S/cmp11b.sh <<'EOF'
#!/bin/bash
export NEUROWAVE_KEYRING=off PYTHONHASHSEED=0
H=$(mktemp -d)
run(){ echo "### $*"; python3 -c "import sys; sys.path.insert(0,'$1'); from neurowave.cli import main; sys.exit(main(sys.argv[1:]))" --home "$H" "${@:2}" 2>&1 | sed "s#$H#HOME#g; s#$1#SRC#g"; echo "rc=${PIPESTATUS[0]}"; }
S1=$1
run $S1 status; run $S1 --json status; run $S1 --provider local status; run $S1 --provider local --json status
run $S1 doctor; run $S1 --json doctor; run $S1 --provider local doctor; run $S1 --provider local --json doctor
run $S1 --provider acme-plugin doctor; run $S1 --provider acme-plugin --json doctor
run $S1 --provider no-such status; run $S1 --provider no-such doctor
run $S1 sound; run $S1 cache; run $S1 providers; run $S1 me
rm -rf "$H"
EOF
chmod +x $S/cmp11b.sh
$S/cmp11b.sh $S/wt-base/src > $S/b-old.txt
$S/cmp11b.sh /home/user/NeuroWave/src > $S/b-new.txt
diff $S/b-old.txt $S/b-new.txt && echo IDENTICAL
git -C /home/user/NeuroWave worktree remove --force $S/wt-base
```

`doctor` проверяет сеть: если строка «Сеть до API» различается только из-за
сети (таймаут в одном прогоне), повтори прогон; различий быть не должно.

## Полная проверка

```bash
ruff check src tests
NEUROWAVE_KEYRING=off QT_QPA_PLATFORM=offscreen python3 -m pytest -q -m "not integration"
NEUROWAVE_KEYRING=off python3 -m pytest -q -m integration
```

Ожидание: 758 + новые тесты, 0 упавших; integration — 1 skip.

Отчёт исполнителя: какие тесты падали на старом коде (имена и строка ошибки),
вывод `diff` скрипта сравнения, хвосты прогонов и ruff, и всё, что сделано не
по плану, с причиной.
