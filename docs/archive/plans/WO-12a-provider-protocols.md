# WO-12a. Протоколы по возможностям вместо `getattr` (A-3)

> **Выполнено** (декабрь 2026). Отличие от плана при проверке: проверки идут
> через `implements(adapter, Protocol)`, а не `isinstance` — на Python 3.12+
> `isinstance` не видит методы, которые прокси плагина отдаёт через
> `__getattr__`. Сигнатуры `playlist_tracks` и `remote_play` взяты из
> адаптеров.

План для исполнителя. Ревью: раздел A-3 и правила раздела 7. WO-12 разбит на
три шага: **12a** — протоколы (этот план), 12b — типизированные события
(A-6), 12c — mypy для ядра (T-2).

## Цель

Сейчас контракт адаптера проверяется утиной типизацией:

| Где | Что |
|---|---|
| `providers/router.py::stream_url` | `getattr(adapter, "stream_url", None)` |
| `providers/router.py::wave_tracks` | `getattr(adapter, "wave_tracks", None)` |
| `providers/router.py::wave_feedback` | `getattr(adapter, "wave_feedback", None)` |
| `cli_commands/account.py::_cmd_login` | `getattr(adapter, "verify", None)` |
| `cli_commands/context.py::_persist_refreshed_token` | `getattr(ctx.adapter, "storage_token", None)` |
| `cli_commands/context.py::_require_token` | `getattr(ctx.adapter, "token", None)` |
| `cli_commands/playback.py::collect_status` | `getattr(ctx.adapter, "token", None)` |

И нигде не проверяется, что провайдер, объявивший `Capability`, на самом деле
реализует нужные методы. Ввести `typing.Protocol` по возможностям и тест
соответствия `Capability` ↔ протокол для встроенных провайдеров.

**Поведение не меняется**: те же ошибки, тексты, коды выхода, вывод CLI байт в
байт.

## Новый модуль `src/neurowave/providers/protocols.py`

Все протоколы `@runtime_checkable`. Сигнатуры — **как у существующих
адаптеров** (сверь с `providers/*/adapter.py`; ниже ориентир, а не догма):

```python
class CatalogProvider(Protocol):          # Capability.CATALOG
    def search(self, text: str, limit: int = ..., kind: str = ...) -> SearchResults: ...
    def account(self) -> AccountInfo: ...

class LibraryProvider(Protocol):          # Capability.LIBRARY
    def liked_tracks(self, limit: int = ...) -> list[Track]: ...
    def like(self, track_id: str) -> bool: ...
    def unlike(self, track_id: str) -> bool: ...

class PlaylistProvider(Protocol):         # Capability.PLAYLISTS
    def playlists(self) -> list[Any]: ...
    def playlist_tracks(self, identifier: str) -> list[Track]: ...

class StreamProvider(Protocol):           # Capability.DIRECT_STREAM
    def stream_url(self, track_id: str) -> StreamInfo: ...

class WaveSource(Protocol):               # PERSONAL_RADIO, SHUFFLE_LIBRARY
    def wave_tracks(self, after: str | None = ...) -> list[Track]: ...

class WaveFeedback(Protocol):             # PERSONAL_RADIO
    def wave_feedback(self, kind: str, track_id: str | None = ...,
                      total_played_seconds: float | None = ...) -> bool: ...

class RemoteControlProvider(Protocol):    # Capability.DELEGATED_PLAYBACK
    def devices(self) -> list[Any]: ...
    def transfer(self, device_id: str) -> None: ...
    def remote_play(...) -> None: ...      # сигнатура — как у SpotifyAdapter
    def remote_pause(self) -> None: ...
    def remote_next(self) -> None: ...
    def remote_previous(self) -> None: ...

# Необязательные возможности (без Capability):
class Verifiable(Protocol):
    def verify(self) -> None: ...

class CredentialRefresher(Protocol):
    def storage_token(self) -> str: ...

class TokenHolder(Protocol):
    @property
    def token(self) -> str | None: ...

CAPABILITY_PROTOCOLS: dict[Capability, tuple[type, ...]] = {
    Capability.CATALOG: (CatalogProvider,),
    Capability.LIBRARY: (LibraryProvider,),
    Capability.PLAYLISTS: (PlaylistProvider,),
    Capability.PERSONAL_RADIO: (WaveSource, WaveFeedback),
    Capability.SHUFFLE_LIBRARY: (WaveSource,),
    Capability.DIRECT_STREAM: (StreamProvider,),
    Capability.DELEGATED_PLAYBACK: (RemoteControlProvider,),
    # LYRICS — пока без протокола
}

def missing_protocols(adapter: object, capabilities: Iterable[Capability]) -> list[str]:
    """Имена протоколов, которые объявлены возможностями, но не реализованы."""
```

Экспортировать протоколы и `CAPABILITY_PROTOCOLS` из `providers/__init__.py`.
`MusicProvider` в `base.py` оставить (совместимость), в докстринге указать на
новые протоколы.

Важно про `runtime_checkable`: `isinstance` проверяет только наличие атрибутов,
а не сигнатуры. Это та же семантика, что `getattr(..., None) is not None`
сейчас, — поведение для сторонних плагинов не меняется. Атрибут, равный
`None`, `getattr(..., None)` считал отсутствующим, а `isinstance` — нет; если
где-то это различие возможно, сохрани старое поведение (проверка
`callable(...)` в дополнение к `isinstance`) и отметь в отчёте.

## Замены

- `router.py`: `isinstance(adapter, StreamProvider)` / `WaveSource` /
  `WaveFeedback` вместо `getattr`. Тексты ошибок прежние. `accepts_keyword`
  **оставить** — это совместимость со сторонними плагинами без `after`.
- `ProviderRouter`: аннотации `builders: Mapping[str, Callable[[], object]]`,
  `_adapters: dict[str, object]`, `adapter() -> Any` можно оставить `Any`
  (вызывающий код проверяет возможности по `Capability`).
- `player.py`: `router: ProviderRouter | None` вместо `Any | None`
  (импорт под `TYPE_CHECKING`, если иначе возникает цикл).
- `cli_commands/context.py`: `Context.router: ProviderRouter | None`;
  `_persist_refreshed_token` — `isinstance(ctx.adapter, CredentialRefresher)`;
  `_require_token` — `isinstance(ctx.adapter, TokenHolder) and ctx.adapter.token`.
- `cli_commands/account.py`: `isinstance(adapter, Verifiable)`.
- `cli_commands/playback.py::collect_status`: `token.present` через
  `TokenHolder`.

После правок в `src/neurowave/providers/router.py` и `src/neurowave/
cli_commands/` не должно остаться `getattr(…adapter…, "…")` (проверь grep
`getattr\(.*adapter`).

## Тесты (`tests/test_provider_protocols.py`), сначала падающие

- `test_builtin_adapters_implement_declared_capabilities`: для каждого
  встроенного spec (yandex, soundcloud, spotify, local) создать адаптер через
  `spec.factory(ProviderContext(token=None, paths=Paths.resolve({"NEUROWAVE_HOME":
  str(tmp_path)}), settings=Settings()))` — без сети; если какой-то адаптер
  без токена создать нельзя, проверить класс (`all(hasattr(cls, name) ...)`
  по членам протокола) и отметить в отчёте. `missing_protocols(adapter,
  spec.info.capabilities) == []`.
- `test_missing_protocols_reports_gaps`: фейковый адаптер только с `search` и
  `account`, возможности `{CATALOG, DIRECT_STREAM}` → `["StreamProvider"]`.
- `test_every_capability_has_protocol_or_is_listed`: каждая `Capability`
  либо в `CAPABILITY_PROTOCOLS`, либо в явном множестве исключений
  `{LYRICS}`.
- `test_router_stream_url_uses_protocol`: адаптер без `stream_url` → прежний
  `ProviderNotImplemented` с прежним текстом (сверить со старым поведением);
  адаптер со `stream_url` → вызывается.
- `test_no_getattr_duck_typing_left`: grep-проверка из раздела выше как тест.
- Тесты для `Verifiable`/`CredentialRefresher`/`TokenHolder` через CLI-путь
  не обязательны, если существующие тесты login/status их уже покрывают —
  проверь и перечисли в отчёте, какие существующие тесты это покрывают.

## Жёсткие правила

- Вывод CLI байт в байт прежний. Сверить скриптом из
  [WO-11b-cli-reports.md](WO-11b-cli-reports.md) («Проверка байт-в-байт»)
  с доп. командами из [WO-10a-provider-spec.md](WO-10a-provider-spec.md) и
  `--json providers`, `PYTHONHASHSEED=0`, заголовки без пути к исходникам.
- Существующие тесты и `tests/cli_snapshot.json` не менять; если тест
  мешает — остановиться и описать.
- Ленивые импорты остаются ленивыми; циклов нет (`protocols.py` импортирует
  только `..domain` и `.base`).
- Не коммитить и не пушить.
- Трогать только: новый `providers/protocols.py`, `providers/__init__.py`
  (экспорт), `providers/base.py` (докстринг `MusicProvider`),
  `providers/router.py`, `player.py` (только аннотация `router`),
  `cli_commands/{context,account,playback}.py`, новый тест.

## Проверка

```bash
ruff check src tests
NEUROWAVE_KEYRING=off QT_QPA_PLATFORM=offscreen python3 -m pytest -q -m "not integration"
NEUROWAVE_KEYRING=off python3 -m pytest -q -m integration
```

Ожидание: 826 + новые, 0 упавших; integration — 1 skip.

Отчёт: какие новые тесты падали на старом коде, результат сравнения вывода,
хвосты прогонов и ruff, список файлов, расхождения «объявлено ↔ реализовано»,
если нашлись, и отличия от плана с причинами.
