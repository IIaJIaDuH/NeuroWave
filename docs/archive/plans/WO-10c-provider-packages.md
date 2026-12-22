# WO-10c. Один пакет на провайдера (A-2)

> **Выполнено** (декабрь 2026), по плану. `ARCHITECTURE.md` путей не
> упоминал — не менялся.

План для исполнителя. Ревью: раздел A-2 и правила раздела 7. Шаг 3 из 3 для
WO-10 (10a — хуки в `ProviderSpec`, 10b — `net/`, 10c — этот план).

## Цель

Сейчас у каждого провайдера два места:

| Провайдер | Регистрация (spec) | Реализация |
|---|---|---|
| yandex | `providers/yandex.py` | `yandex/{__init__,adapter}.py` |
| soundcloud | `providers/soundcloud.py` | `soundcloud/{__init__,adapter,client}.py` |
| spotify | `providers/spotify.py` | `spotify/{__init__,adapter,client,auth}.py` |
| local | `providers/local.py` | `local/{__init__,adapter}.py` |

Свести в `providers/<id>/`:

```
src/neurowave/providers/
  base.py, registry.py, router.py, catalog.py, __init__.py   # без изменений
  yandex/      __init__.py  spec.py  adapter.py
  soundcloud/  __init__.py  spec.py  adapter.py  client.py
  spotify/     __init__.py  spec.py  adapter.py  client.py  auth.py
  local/       __init__.py  spec.py  adapter.py
```

Это **перенос файлов**, логика не меняется.

## Как переносить

1. Только `git mv`, чтобы сохранить историю:
   - `git mv src/neurowave/providers/yandex.py src/neurowave/providers/yandex/spec.py`
     (сначала `mkdir`; каталог `providers/yandex/` не должен конфликтовать с
     файлом `providers/yandex.py` — переименуй файл раньше, чем создашь
     `providers/yandex/__init__.py`);
   - `git mv src/neurowave/yandex/adapter.py src/neurowave/providers/yandex/adapter.py`;
   - так же для soundcloud (`adapter.py`, `client.py`), spotify (`adapter.py`,
     `client.py`, `auth.py`), local (`adapter.py`).
2. В перенесённых модулях поправить относительные импорты: модули ядра
   теперь на уровень глубже (`from ..domain` → `from ...domain`,
   `from .. import USER_AGENT` → `from ... import USER_AGENT`,
   `from ..net.retry` → `from ...net.retry` и т. д.). Соседние импорты
   (`from .client import …`) не меняются. В `spec.py`: `from .base` →
   `from ..base`, `from ..yandex import YandexMusicAdapter` →
   `from .adapter import YandexMusicAdapter` и т. п.
3. `providers/<id>/__init__.py` экспортирует всё, что сейчас импортируют из
   `neurowave.providers.<id>` **и** из `neurowave.<id>`: имена spec-модуля
   (`YANDEX_SPEC`, `YANDEX_INFO`, `build`, `login`, `check_dependencies`,
   `YANDEX_MUSIC_MIN_VERSION`, `_version_pair`, `parse_credentials` …) и
   классы адаптеров/клиентов (`YandexMusicAdapter`, `SoundCloudAdapter`,
   `SoundCloudClient`, `HttpResponse`, `UrllibTransport`, `SpotifyAdapter`,
   `SpotifyDevice`, `SpotifyClient`, `LocalMusicAdapter`, `default_root` …).
   Перед переносом составь полный список:
   `grep -rnE "from neurowave\.(providers\.)?(yandex|soundcloud|spotify|local)" tests src`
   и `grep -rnE "from \.\.?(yandex|soundcloud|spotify|local)" src/neurowave`.
4. Импорты внутри `src/` (registry, `cli_commands/*` и т. д.) перевести на
   новые пути. Старые пути внутри `src/` после переноса **не используются**
   (кроме самих совместимых пакетов).

## Совместимость старых путей — ловушка monkeypatch

Старые пакеты `neurowave/yandex/`, `neurowave/soundcloud/`,
`neurowave/spotify/`, `neurowave/local/` остаются, но в каждом только
`__init__.py`. Простой реэкспорт **недостаточен**: тест
`tests/test_yandex_contract.py` делает
`from neurowave.yandex import adapter as adapter_module` и
`monkeypatch.setattr(adapter_module, "_require_yandex_music", …)`. Если
`neurowave.yandex.adapter` окажется отдельным модулем-обёрткой, подмена не
повлияет на настоящий код и тест молча станет бессмысленным (или упадёт).

Поэтому старое имя модуля должно указывать **на тот же объект модуля**:

```python
"""Совместимость: реализация переехала в `neurowave.providers.yandex`.

Старый путь сохранён на один релиз. Подмодули — те же объекты модулей,
поэтому `monkeypatch` по старому пути действует на настоящий код.
"""

import sys

from ..providers.yandex import adapter
from ..providers.yandex.adapter import YandexMusicAdapter

sys.modules[__name__ + ".adapter"] = adapter

__all__ = ["YandexMusicAdapter", "adapter"]
```

Так же для `soundcloud` (`adapter`, `client`), `spotify` (`adapter`,
`client`, `auth`), `local` (`adapter`). В `__init__` старого пакета
реэкспортировать все имена, которые он экспортирует сейчас. Без
`DeprecationWarning` (тесты могут запускаться с `-W error`).

Проверь: `python3 -c "import neurowave.yandex.adapter as a, neurowave.providers.yandex.adapter as b; assert a is b"`
— и так для каждого подмодуля.

## Что нельзя

- Менять логику, тексты, сигнатуры. `tests/cli_snapshot.json` и
  существующие тесты не трогать. Если существующий тест мешает —
  остановиться и описать.
- Ленивые импорты (`yandex_music`, `tinytag`, PySide6, `dbus_next`) должны
  остаться ленивыми: `import neurowave.cli` их не подтягивает (есть тест).
- Создавать циклы импорта. Порядок загрузки:
  `neurowave.providers` → `registry` → `providers.<id>` → `spec` → `adapter`.
  Модули `providers/<id>/*` не импортируют `neurowave.<id>` (старые пути) и
  `neurowave.cli`.
- Не коммитить и не пушить.

## Новые тесты (`tests/test_provider_packages.py`)

- `test_old_module_paths_are_the_same_objects`: для каждой пары старый/новый
  подмодуль (`neurowave.yandex.adapter` ↔ `neurowave.providers.yandex.adapter`,
  … `neurowave.spotify.auth` ↔ `neurowave.providers.spotify.auth`) —
  `importlib.import_module(old) is importlib.import_module(new)`.
- `test_old_packages_contain_only_init`: в `src/neurowave/{yandex,soundcloud,
  spotify,local}/` нет `.py`-файлов, кроме `__init__.py`.
- `test_src_does_not_use_old_paths`: AST-обход всех `src/neurowave/**/*.py`,
  кроме самих старых `__init__.py`: нет импортов `neurowave.<id>` /
  относительных, разрешающихся в старые пакеты.
- `test_public_names_available_on_both_paths`: список имён из шага 3
  доступен и из старого, и из нового пакета, и это одни и те же объекты.
- `test_provider_packages_do_not_import_old_paths_or_cli`: AST-проверка
  `providers/<id>/*.py`.

## Документация

В `docs/IMPLEMENTATION.md` и `docs/ARCHITECTURE.md` обновить упоминания путей
(`soundcloud/client.py` → `providers/soundcloud/client.py`, `spotify/auth.py`,
`spotify/client.py` и т. п.). `docs/REVIEW-2026-12-07.md` и старые отчёты **не
трогать** — это исторические документы.

## Проверка

```bash
ruff check src tests
NEUROWAVE_KEYRING=off QT_QPA_PLATFORM=offscreen python3 -m pytest -q -m "not integration"
NEUROWAVE_KEYRING=off python3 -m pytest -q -m integration
git status --short    # переносы видны как renamed (R), а не delete+add
```

Плюс сравнение вывода CLI байт в байт скриптом из
[WO-11b-cli-reports.md](WO-11b-cli-reports.md) («Проверка байт-в-байт»), с
доп. командами из [WO-10a-provider-spec.md](WO-10a-provider-spec.md) и
`--json providers` (с `PYTHONHASHSEED=0`). Различий быть не должно. Заголовки
`### …` печатай без пути к исходникам.

Ожидание: 806 + новые тесты, 0 упавших; integration — 1 skip.

Отчёт: таблица «старый путь → новый путь», вывод `git status --short`
(переносы как R), результат сравнения вывода, хвосты прогонов и ruff, отличия
от плана с причинами.

Файлы: всё под `src/neurowave/providers/`, старые пакеты
`src/neurowave/{yandex,soundcloud,spotify,local}/`, импорты в других модулях
`src/neurowave/` (только строки импорта), новый тест, `docs/IMPLEMENTATION.md`,
`docs/ARCHITECTURE.md`.
