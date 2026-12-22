# WO-10a. Особые случаи провайдеров — в `ProviderSpec` (R-15)

> **Выполнено** (декабрь 2026), по плану, без отступлений.

План для исполнителя. Ревью: R-15, раздел A-2 и правила раздела 7.
WO-10 разбит на три шага: **10a** (этот план) — хуки в `ProviderSpec`;
10b — общий `net/retry.py` (R-16); 10c — один пакет на провайдера (A-2).

## Цель

Сейчас CLI знает имена провайдеров: `if provider_id == "yandex"` и т. п.
Новый провайдер (особенно сторонний плагин через `discover()`) требует правки
CLI. Перенести эти знания в регистрационную запись провайдера, а CLI оставить
общим.

Места с особыми случаями (после WO-11b номера строк могли сдвинуться — ищи
по тексту):

| Где | Что | Куда |
|---|---|---|
| `cli_commands/context.py` | `API_HOSTS = {"yandex": …, "soundcloud": …, "spotify": …}` | `ProviderInfo.health_host` |
| `cli_commands/doctor.py` | `_provider_dependency_checks(provider_id)` с `if provider_id == …`, `YANDEX_MUSIC_MIN_VERSION`, `_version_pair` | `ProviderSpec.dependency_check` + модули `providers/<id>.py` |
| `cli_commands/doctor.py` | `host = API_HOSTS.get(provider_id)` | `spec.info.health_host` |
| `cli_commands/account.py::_cmd_logout` | `if ctx.provider == "yandex": …` | `ProviderInfo.logout_message` |
| `cli_commands/account.py::_cmd_login` | `if spec.info.id != "spotify"` и сборка `SpotifyCredentials` | `ProviderSpec.parse_credentials` |
| `cli_commands/system.py::_cmd_providers` | `"capabilities": [c.value for c in info.capabilities]` — порядок случайный (`frozenset`) | сортировка, как в `ProviderInfo.as_dict()` |

## Изменения в `providers/base.py`

`ProviderInfo` (данные, без кода):

- `health_host: str | None = None` — хост API для проверки сети в `doctor`.
- `logout_message: str = ""` — что сказать после `logout`; пусто — общий текст.

`ProviderSpec` (код):

- `dependency_check: Callable[[], list[tuple[str, bool, str]]] | None = None`
  — проверки зависимостей для `doctor`; `None` — проверять нечего.
- `parse_credentials: Callable[[str, Mapping[str, str | None]], str] | None
  = None` — собрать строку для хранилища из ключа и доп. опций
  (`{"refresh_token": …, "client_id": …}`); `None` — провайдер доп. опций не
  принимает.

`ProviderInfo.as_dict()` не менять (новые поля в JSON не попадают).

## Изменения в провайдерах

- `providers/yandex.py`: `health_host="api.music.yandex.net"`,
  `logout_message="Токен удалён. Персональные данные больше не запрашиваются."`,
  `dependency_check=check_dependencies`; сюда переезжают
  `YANDEX_MUSIC_MIN_VERSION` и `_version_pair` (функция проверки — дословно
  ветка `yandex` из `_provider_dependency_checks`). `import yandex_music`
  остаётся **внутри функции**.
- `providers/soundcloud.py`: `health_host="api.soundcloud.com"`,
  `dependency_check` — ветка `soundcloud`.
- `providers/spotify.py`: `health_host="api.spotify.com"`, `dependency_check`
  — ветка `spotify`, `parse_credentials` — сборка `SpotifyCredentials(...)
  .to_storage()` из `_cmd_login` дословно (с `.strip() or None`). Импорт
  `..spotify.auth` — как сейчас, без новых тяжёлых зависимостей.
- `providers/local.py`: `dependency_check` — ветка `local` (`tinytag` внутри
  функции). `health_host` нет.

## Изменения в CLI

- `doctor.py`:
  - `_provider_dependency_checks(provider_id)` оставить с той же сигнатурой
    (ради совместимости), но тело — общее: найти spec (`get_spec`; при
    `NeuroWaveError` вернуть `[]`), вызвать `spec.dependency_check()` если
    задан, иначе `[]`.
  - `YANDEX_MUSIC_MIN_VERSION` и `_version_pair` реэкспортировать из
    `providers.yandex` (`from ..providers.yandex import X as X`).
  - Сеть: `host = spec.info.health_host` (если spec не найден — `None`).
    Ветки `needs_auth and host` / `needs_auth` / иначе — как сейчас.
- `context.py`: `API_HOSTS` оставить как реэкспорт совместимости, но
  вычислять из встроенных spec'ов: `{spec.id: spec.info.health_host for spec
  in (YANDEX_SPEC, SOUNDCLOUD_SPEC, SPOTIFY_SPEC, LOCAL_SPEC) if
  spec.info.health_host}` — без вызова `discover()` при импорте. Проверь, как
  `providers/__init__.py` экспортирует встроенные spec'ы, и импортируй
  оттуда. Тест `test_public_cli_imports_stay_available` требует
  `set(cli.API_HOSTS) == {"yandex", "soundcloud", "spotify"}`.
- `account.py::_cmd_logout`: `info = ctx.provider_info`; печатать
  `info.logout_message`, если задан, иначе
  `f"Токен провайдера «{ctx.provider}» удалён."` (текст как сейчас).
- `account.py::_cmd_login`: при `args.refresh_token or args.client_id`:
  если `spec.parse_credentials is None` — тот же `AuthError("--refresh-token
  и --client-id поддержаны только для Spotify")` (текст не менять), иначе
  `stored_token = spec.parse_credentials(token, {"refresh_token":
  args.refresh_token, "client_id": args.client_id})`. Импорт
  `..spotify.auth` из `account.py` убрать.
- `system.py::_cmd_providers`: `"capabilities": sorted(c.value for c in
  info.capabilities)` — тот же порядок, что в `as_dict()`. Это
  **единственное разрешённое изменение вывода**: раньше порядок был
  случайным.

После правок в `cli_commands/` не должно остаться строк `== "yandex"`,
`== "spotify"`, `== "soundcloud"`, `== "local"`, `!= "spotify"` (проверь
`grep -rnE '[!=]= "(yandex|spotify|soundcloud|local)"' src/neurowave/cli_commands`).

## Тесты (`tests/test_provider_hooks.py`), сначала падающие

- `test_builtin_specs_declare_health_hosts`: `health_host` у yandex,
  soundcloud, spotify — как в старом `API_HOSTS`; у local — `None`.
- `test_api_hosts_compat_matches_specs`: `cli.API_HOSTS` совпадает с
  `health_host` встроенных spec'ов.
- `test_doctor_uses_plugin_health_host`: зарегистрировать сторонний spec
  (`register(ProviderSpec(info=ProviderInfo(id="acme-net", title="Acme",
  auth=AuthKind.API_TOKEN, health_host="api.acme.test"), factory=...),
  replace=True)`; посмотреть, как это делает `tests/test_providers.py`, и
  убрать spec после теста), подменить `_probe_network` в модуле
  `neurowave.cli_commands.doctor` → проверяется именно `api.acme.test`.
  `discover()` в doctor может перезагружать реестр — проверь и учти.
- `test_doctor_uses_plugin_dependency_check`: тот же приём,
  `dependency_check=lambda: [("acme-lib", False, "pip install acme")]` → в
  JSON doctor есть проверка `acme-lib` с `ok=False`, код 1.
- `test_logout_message_from_spec`: для yandex текст прежний; для spec с
  `logout_message="Пока!"` печатается он.
- `test_login_extra_credentials_use_parse_credentials`: для spec без
  `parse_credentials` `--refresh-token` даёт прежний `AuthError` (код 2,
  текст в stderr); для spotify — сохраняется то же, что раньше давал
  `SpotifyCredentials(...).to_storage()` (сверить со строкой из
  существующих тестов Spotify, если такие есть).
- `test_providers_json_capabilities_are_sorted`: в `--json providers` у
  каждого провайдера `capabilities == sorted(capabilities)`; запустить в
  подпроцессе с двумя разными `PYTHONHASHSEED` — результат одинаков.
- `test_cli_has_no_provider_name_branches`: grep-проверка из раздела выше
  как тест (читать исходники `cli_commands/*.py`).

## Жёсткие правила

- Вывод всех команд для встроенных провайдеров — байт в байт прежний, кроме
  порядка `capabilities` в `--json providers`. Сверить скриптом из
  [WO-11b-cli-reports.md](WO-11b-cli-reports.md) (раздел «Проверка
  байт-в-байт»), добавив к набору команд: `logout`, `--provider soundcloud
  logout`, `--provider local logout`, `--provider spotify doctor`,
  `--provider soundcloud --json doctor`, `login --token x --refresh-token y`
  (провайдер yandex — ожидается прежняя ошибка). `--json providers` в обоих
  прогонах сравнивать с `PYTHONHASHSEED=0`; если отличается только порядок
  `capabilities` — это ожидаемо, опиши в отчёте.
- `tests/cli_snapshot.json` и существующие тесты не менять. Если
  существующий тест мешает — остановиться и описать в отчёте.
- Ленивые импорты (`yandex_music`, `tinytag`, PySide6, `dbus_next`) остаются
  ленивыми: `import neurowave.cli` не должен их подтягивать.
- Не коммитить и не пушить.
- Трогать только: `src/neurowave/providers/{base,yandex,soundcloud,spotify,
  local}.py`, при необходимости `providers/__init__.py` (только экспорт),
  `src/neurowave/cli_commands/{context,doctor,account,system}.py`, новый
  `tests/test_provider_hooks.py`.

## Проверка

```bash
ruff check src tests
NEUROWAVE_KEYRING=off QT_QPA_PLATFORM=offscreen python3 -m pytest -q -m "not integration"
NEUROWAVE_KEYRING=off python3 -m pytest -q -m integration
```

Отчёт: какие новые тесты падали на старом коде, `diff` сравнения вывода,
хвосты прогонов и ruff, список файлов, отличия от плана с причинами.
