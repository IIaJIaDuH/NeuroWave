# BE-01. Долги ядра, найденные при работе над окном

> **Выполнено в коде** (декабрь 2026): часть A — черновой исполнитель,
> часть B — исполнитель, проверка и доводка — оркестратор (числовая строка
> срока кеша выше границы отвергается, а не приводится молча). Окно больше
> не опрашивает mpv/pactl в GUI-потоке; навигация отменяет только `seek` и
> `toggle`, отменённая команда настроек/Sound Lab приходит как
> `command_error`. Запись настроек строгая везде (D-02). Вывод CLI в обычном
> случае байт в байт прежний (сравнение с состоянием до BE-01). Остаток:
> диспетчер трея `integrations/tray.py` — тот же принцип не применён;
> кнопка очистки кеша в окне; `validate_change` окна проверяет границу
> только у чисел (страница передаёт числа).

Ветка `front`. Источник — разделы «долг» в планах UI-02…UI-09a и проверка
кода (декабрь 2026). Схема: часть A — черновой исполнитель (ядро, без Qt),
часть B — исполнитель (окно и CLI), проверка и доводка — оркестратор.

## Что не так сейчас (проверено по коду)

1. **Окно опрашивает аудиовыходы в GUI-потоке, 5 раз в секунду.**
   `PlayerViewModel.snapshot()` (таймер `REFRESH_MS = 200`) зовёт
   `_output_name()` → `player.outputs()` → IPC mpv (`audio-device-list`) и
   два подпроцесса `pactl` (`probe_sinks`, `probe_default_sink`). Плюс
   `load_outputs()` в `ui/app.py` раз в 5 с — тоже в GUI-потоке. Медленный
   PipeWire или занятый mpv подвешивают окно.
2. **Навигация молча отменяет чужие команды.** `_nav` поднимает поколение
   диспетчера, и рабочий поток отменяет все ещё не начатые команды старого
   поколения: громкость, выход, лайк в очередь, сохранение настройки,
   применение профиля. Отменённая команда не даёт ни `command_done`, ни
   `command_error` — страница «Настройки»/Sound Lab ждёт вечно, а ползунок
   громкости показывает значение, которого у плеера нет. По смыслу (D-01)
   устаревать должны только команды текущего трека: `seek`, `toggle`.
3. **Запись настроек при выходе переписывает повреждённый `config.json`**
   (`ctx.save_settings()` без `strict` в `_cmd_app`, `_cmd_tray`,
   `_play_session`, `sound`). Нарушает D-02: файл, который пользователь
   испортил руками во время сессии, молча заменяется.
4. **Неизвестные ключи `config.json` теряются** при любой записи:
   `Settings.from_dict` отбрасывает их, `save()` пишет только известные поля.
   Ключ новой версии (или ручная пометка) пропадает после старой версии.
5. **Нет верхних границ** квоты и срока кеша: `cache_quota_gb = 1e300` и
   `cache_ttl_days = 10**12` принимаются.
6. **`doctor` требует mpv у всех провайдеров** — у Spotify (пульт, без
   `DIRECT_STREAM`) отсутствие mpv отмечается ошибкой.
7. **Нет предупреждения о нехватке места под кеш** (свободно меньше квоты).

Вне BE-01 (осознанно): кнопка очистки кеша/истории в окне (UI; CLI
`cache clear` уже безопасен — межпроцессная блокировка WO-14); диспетчер
трея `integrations/tray.py` (свои команды, тот же принцип — отдельно).

## Гейты

1. В GUI-потоке нет вызовов `player.outputs()` ни из `snapshot()`, ни из
   таймера: тест считает вызовы и проверяет поток.
2. Команда, которую пользователь поставил, либо выполняется, либо даёт
   видимый результат: отменённая команда из `_TRACKED_DONE` приходит
   окну как `command_error` с текстом «команда отменена». Устаревают при
   навигации только `seek` и `toggle` (D-01 не ломается: тесты QA-FIX-01
   зелёные).
3. Нечитаемый `config.json` не переписывается ни окном, ни CLI; при выходе
   — одна строка в stderr по-русски, без пути и текста исключения.
4. Неизвестные ключи `config.json` переживают запись.
5. Квота `0…1024` ГБ, срок `0…3650` дней: окно отвергает выход за границы
   с русским текстом, файл с большим значением загружается с приведением к
   границе (как отрицательное → 0 сейчас).
6. `doctor` для провайдера без `DIRECT_STREAM`: строка mpv `ok=True`,
   «не нужен: <название> — пульт» (если mpv нет); порядок строк прежний.
7. Нехватка места: строка `doctor` «Место для кеша» и строка в выводе
   `neurowave cache`, только когда свободно меньше квоты. В обычном случае
   вывод `cache` не меняется.
8. `tests/cli_snapshot.json` не меняется. Вывод CLI меняется только в
   описанных случаях (битый файл при выходе, нехватка места, `doctor`).
9. Тест — первым (красный), потом код. ruff, mypy, весь набор — зелёные.

---

## Часть A — черновой исполнитель (ядро, без Qt)

### A1. Диспетчер: «липкие» команды и слушатели отмены — `src/neurowave/dispatcher.py`

- `Command.sticky: bool = False` — команда не отменяется сменой поколения.
- `submit(..., sticky: bool = False)`; `run()` пробрасывает `sticky`.
- `_run()` и `cancel_pending()` пропускают `sticky`-команды (выполняют /
  не трогают).
- `add_cancel_listener(listener)` / `remove_cancel_listener(listener)` —
  как `add_completion_listener`: вызывается в рабочем потоке (из `_run`)
  или в потоке вызывающего (`cancel_pending`) для каждой отменённой
  команды, *после* `command.cancelled = True` и *до* `done.set()`; ошибка
  слушателя не роняет поток (как `_notify_error`).
- Docstring модуля: строка про `sticky`.

Тесты `tests/test_dispatcher_sticky.py`: липкая команда старого поколения
выполняется после `bump_generation`; обычная — отменяется и слушатель
отмены получает её (id, name); `cancel_pending` не трогает липкую;
падающий слушатель отмены не роняет поток (следующая команда выполняется);
`remove_cancel_listener` работает; `stats["cancelled"]` считает только
реально отменённые.

### A2. Настройки — `src/neurowave/config.py`

- Константы `MAX_CACHE_QUOTA_GB = 1024.0`, `MAX_CACHE_TTL_DAYS = 3650`.
- `Settings.from_dict`: значение выше границы приводится к границе (после
  `_coerce_*`), отрицательное — как сейчас (свойства `cache_quota_bytes`/
  `cache_ttl_seconds` уже берут `max(0, …)`; здесь только верх).
- `checked_update`: выше границы — `ConfigError` через `_bad_setting(...)` с
  ожидаемым «не больше 1024 гигабайт» / «не больше 3650 дней». Проверка — на
  *сырых* `changes` до `from_dict` (иначе `from_dict` уже приведёт к границе
  и ошибка потеряется).
- Неизвестные ключи: `ConfigStore.save_changes` пишет
  `{**неизвестные_ключи_с_диска, **merged.to_dict()}`, где неизвестные — ключи
  читаемого словаря на диске, которых нет среди полей `Settings`.
  `ConfigStore.save(settings)` — так же: если файл читается и это объект,
  его неизвестные ключи сохраняются (нечитаемый — просто перезапись, `save`
  вызывается только после проверки).
- `save_changes(..., strict: bool = True)` — по умолчанию строго (D-02):
  нечитаемый файл не заменяется. Тексты ошибки не меняются.
- Инвертировать осознанно (это смена поведения, не поломка):
  `tests/test_config_recovery.py::test_session_save_replaces_broken_file` →
  `..._keeps_broken_file` (ConfigError, файл не тронут);
  `tests/test_settings_update.py::test_default_save_still_replaces_broken_file_for_cli`
  → `test_default_save_keeps_broken_file` (то же). Явный `strict=False`
  продолжает заменять — оставить один тест на это.
- `ui/data/settings_model.py` — если там свои пределы/подсказки для квоты и
  срока, привести к тем же константам (импорт из `config`).

Тесты (дописать в `tests/test_settings_update.py` и
`tests/test_config_recovery.py`): граница принимается, граница+1 —
`ConfigError` с русским текстом без ключа-идентификатора в начале
(проверить, что есть «гигабайт»/«дней»); файл с `cache_quota_gb: 5000`
загружается как 1024; неизвестный ключ `{"future_option": 1}` переживает
`save_changes` и `save`; вложенное значение неизвестного ключа (словарь)
сохраняется как есть.

### A3. Место на диске — `src/neurowave/storage/cache.py`

```python
@dataclass(frozen=True)
class DiskShortage:
    free_bytes: int
    quota_bytes: int

def disk_shortage(directory: Path, quota_bytes: int) -> DiskShortage | None
    # shutil.disk_usage ближайшего существующего предка directory;
    # None, если quota_bytes <= 0, места хватает или OSError.
    # «Хватает» = free + уже занятое кешем >= quota (передаётся used_bytes=0
    # по умолчанию; параметр used_bytes: int = 0 — уже лежащее в кеше
    # место освободится при вытеснении, его не считаем нехваткой).

def shortage_text(shortage: DiskShortage) -> str
    # «свободно 3.2 ГБ — меньше квоты кеша 5 ГБ»; ГБ = 1024**3, одна цифра
    # после точки, целое без «.0».
```

Тесты `tests/test_cache_disk_space.py` (monkeypatch `shutil.disk_usage`):
нехватка, хватает, квота 0, OSError → None, каталога ещё нет (берётся
предок), учёт `used_bytes`, формат текста (3.2 ГБ, 5 ГБ).

### A4. `doctor` — `src/neurowave/cli_commands/doctor.py`

- Провайдер определяется до строки mpv (загрузку настроек и
  `_resolve_provider_id` перенести выше), *порядок строк вывода тот же*:
  Python, mpv, keyring, XDG, Конфигурация, зависимости, Провайдер, Токен, Сеть.
- mpv: если провайдер известен и `not spec.info.plays_in_mpv`
  (свойство `ProviderInfo.plays_in_mpv`) и
  mpv нет — `("mpv", True, f"не нужен: {title} — пульт")`. Если mpv есть —
  как сейчас (путь). Для остальных — как сейчас.
- Новая строка **в конце**: «Место для кеша» — только если
  `disk_shortage(paths.cache_dir / "media", settings.cache_quota_bytes,
  used_bytes=…)` вернул нехватку: `ok=False`, `detail=shortage_text(...)`.
  `used_bytes` — `MediaCache(...).stats().bytes_used` или аналог, если
  доступен дешёво; иначе 0. Без нехватки строки нет.

Тесты в `tests/test_cli_reports.py`: Spotify без mpv → строка mpv ok с
«не нужен»; Яндекс без mpv → ok=False, подсказка прежняя; порядок имён
строк прежний; нехватка места → последняя строка «Место для кеша»; нет
нехватки → строки нет.

---

## Часть B — исполнитель (окно и CLI)

### B1. Команды окна не теряются — `src/neurowave/ui/viewmodel.py`

- `_STALE_ON_NAV = frozenset({"seek", "toggle"})`; `_cmd` ставит
  `sticky=name not in _STALE_ON_NAV` (если у диспетчера нет параметра —
  тестовые фейки — передавать только при поддержке; проще обновить фейки).
- Подписка `add_cancel_listener(self._on_command_cancelled)` рядом с
  остальными; отписка в `close()`.
- `_on_command_cancelled`: для `command.name in _TRACKED_DONE` — событие
  `command_error` с `message="команда отменена"` и `command_id` (страницы
  уже показывают свои ошибки по id); `last_error` не трогать. Для прочих —
  ничего (устаревший seek молча — это D-01).

Тесты `tests/test_ui_command_lifecycle.py` (или рядом с существующими
тестами vm): громкость/настройка, поставленные до `next`, выполняются;
seek до `next` — отменён (D-01); отменённая команда настройки даёт
`command_error` с её id (сымитировать через `cancel_pending` с липкостью
выключенной — фейковый диспетчер или прямой вызов слушателя); вызовы
`player.set_volume` действительно дошли.

### B2. Выходы — не в GUI-потоке — `ui/viewmodel.py`, `ui/app.py`

- `PlayerViewModel`: словарь `_output_labels: dict[str, str]` (под
  `_state_lock`) и `set_output_labels(items: Iterable[tuple[str, str]])`.
  `_output_name(id)` — только из словаря, иначе `id`. `snapshot()` больше не
  зовёт `player.outputs()`.
- `ui/app.py`: `load_outputs()` → `page_loader.request("outputs",
  lambda: [(o.id, o.label()) for o in vm.player.outputs()], "получить
  список выходов", "Выходов нет")`. В `drain_pages()` — ключ `outputs`:
  при `ready` и непустом списке — `player_bar.set_outputs(items)` и
  `vm.set_output_labels(items)`; ошибка — только в журнал (как сейчас).
  Таймер 5 с остаётся, первый запрос — при старте. После успешной смены
  выхода (`command_ok`/событие `output_changed`) — внеочередной запрос.
- Учесть AST-тест: `vm.player` — только внутри лямбды, переданной в
  `request`.

Тесты: `snapshot()` при выходе не `auto` не зовёт `player.outputs()`
(счётчик фейка = 0) и даёт подпись из `set_output_labels`; окно
(offscreen) за несколько кадров не зовёт `outputs()` из главного потока
(фейк записывает `threading.current_thread()`); список выходов в
`player_bar` появляется после `drain`.

### B3. Запись при выходе — строго — `cli_commands/context.py`, `playback.py`, `sound.py`

- `Context.save_settings(*, strict: bool = True)`.
- `playback.py`: `_save_on_exit(ctx)` — `ctx.save_settings()`; на
  `ConfigError` — `print("Настройки не записаны: файл config.json
  повреждён — исправьте или удалите его.", file=sys.stderr)` и журнал
  (тип исключения). Использовать в `_cmd_app`, `_cmd_tray`,
  `_play_session` вместо прямого вызова. Код возврата команды не меняется.
- `sound.py`: явные команды (`sound --profile`, `output --set`) —
  `ConfigError` уходит в общий обработчик `main()` («Ошибка: …», код 2):
  так пользователь видит, что выбор не сохранён. Тест.
- Окно (`run_window(save_settings=...)`) уже строгое — не трогать.

Тесты: `_cmd_app` с фейковым `run_window` и испорченным во время сессии
файлом — файл не тронут, stderr содержит «Настройки не записаны», нет
пути и `Traceback`; то же для `_play_session` (null-бэкенд,
`--no-interactive`); `sound --profile` при испорченном после загрузки
файле → код 2.

### B4. `neurowave cache` — предупреждение о месте — `cli_commands/system.py`

После строки «Кеш: …» — `Внимание: {shortage_text(...)}.` только при
нехватке (`used_bytes` = занятое кешем из `stats()`). Тест: нехватка →
строка есть; без нехватки — вывод байт в байт прежний.

### B5. Документы

- План: шапка «Выполнено в коде» (делает оркестратор).
- `docs/ROADMAP.md`: «Технический долг» — отметить `doctor` без mpv и
  предупреждение о месте; Sprint 1 — выбор выхода из приложения (`output
  --set`, окно) уже `[x]`; Sprint 2 — пункты, закрытые PR-03…05 (делает
  оркестратор).

## Порядок проверки (оркестратор)

```
NEUROWAVE_KEYRING=off QT_QPA_PLATFORM=offscreen python3 -m pytest -m "not integration and not stress" -p no:cacheprovider -o addopts="" -q
python3 -m pytest -m integration -p no:cacheprovider -o addopts="" -q
ruff check src tests packaging && python3 -m mypy
```

Плюс сравнение вывода CLI с HEAD (скрипт сравнения): разница — только в
случаях из гейта 8.
