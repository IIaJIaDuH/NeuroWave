# WO-10b. Общая политика повторов и HTTP-транспорт (R-16)

> **Выполнено** (декабрь 2026), по плану. Сверх плана: `net/__init__.py`,
> `parse_retry_after` отбрасывает NaN/inf и принимает дробные секунды.

План для исполнителя. Ревью: R-16 и правила раздела 7. Шаг 2 из 3 для WO-10
(10a — хуки в `ProviderSpec`, 10b — этот план, 10c — пакет на провайдера).

## Цель

Сейчас у каждого клиента свой цикл повторов с разными правилами:

| | Яндекс (`yandex/adapter.py::_call`) | SoundCloud (`soundcloud/client.py`) | Spotify (`spotify/client.py::_request`) |
|---|---|---|---|
| Сеть/таймаут | повтор | повтор | **не повторяется** (`NetworkError` от транспорта летит сразу) |
| 5xx | повтор | повтор | повтор |
| 429 | повтор | **сразу ошибка** | **сразу ошибка** |
| Общий лимит ожидания | 4 с (`MAX_RETRY_DELAY`) | нет | нет |
| `Retry-After` | — | не учитывается | не учитывается |
| `stream_location` (SoundCloud, `resolve`) | — | **без повторов** | — |

И два почти одинаковых `UrllibTransport` + `HttpResponse` (SoundCloud и
Spotify). Свести к одному модулю политики и одному транспорту.

## Новый пакет `src/neurowave/net/`

### `net/retry.py`

```python
TRANSIENT_STATUSES: 429 и 500–599
def is_transient_status(status: int) -> bool

@dataclass(frozen=True)
class RetryPolicy:
    retries: int = 3          # всего попыток (как сейчас: max(1, int(...)))
    backoff: float = 0.5      # первая пауза, дальше ×2
    max_total_wait: float = 4.0   # суммарный лимит ожидания на один запрос
    jitter: float = 0.2       # +[0, jitter × delay]

    def budget(self, sleep, rng) -> RetryBudget

class RetryBudget:
    """Счётчик одного запроса: сколько уже ждали."""
    waited: float
    def wait(self, attempt: int, retry_after: float | None = None) -> bool:
        """Подождать перед попыткой attempt+1. False — повторять нельзя
        (попытки кончились или пауза не влезает в лимит); тогда не спит."""

def parse_retry_after(headers: Mapping[str, str]) -> float | None
    # только число секунд (HTTP-date не поддерживаем → None); отрицательное → None
```

Правила `wait`:

- `attempt >= retries` → `False`.
- Пауза: если `retry_after` задан — ровно он (без jitter); иначе
  `delay = min(backoff × 2^(attempt−1), max_total_wait)`, плюс
  `rng.uniform(0, delay × jitter)` — так же, как у Яндекса сейчас.
- `waited + delay > max_total_wait` → `False` (не спать). Иначе
  `sleep(delay)`, `waited += delay`, `True`.

Это ровно текущий алгоритм `_call` у Яндекса, плюс `Retry-After`.

### `net/http.py`

```python
@dataclass(frozen=True)
class HttpResponse:
    status: int
    headers: Mapping[str, str] = field(default_factory=dict)
    body: bytes = b""
    service: ClassVar[str] = "Сервис"
    def json(self) -> Any   # ApiError(f"{self.service} вернул некорректный JSON")
    def header(self, name) -> str | None   # без учёта регистра

class UrllibTransport:
    def request(self, method, url, headers, body, timeout, *,
                follow_redirects: bool = True,
                response_class: type[HttpResponse] = HttpResponse) -> HttpResponse
```

Тело `request` — общее из двух нынешних транспортов: `HTTPError` → ответ со
статусом, `URLError/TimeoutError/OSError` → `NetworkError(f"Сеть недоступна:
{exc}")`. `follow_redirects=False` — через `_NoRedirect` (из SoundCloud); у
редиректа тело не читается, как сейчас в `resolve`.

## Изменения в клиентах

Публичные имена и конструкторы не менять: тесты делают
`SoundCloudClient(token=…, transport=…, retries=…, sleep=…)`,
`from neurowave.soundcloud import HttpResponse`,
`from neurowave.spotify import HttpResponse`, фейковые транспорты реализуют
`json/resolve` (SoundCloud) и `request` (Spotify).

- **SoundCloud** (`soundcloud/client.py`):
  - `class HttpResponse(net.http.HttpResponse)` с `service = "SoundCloud"`;
    `_header` — оставить как обёртку (или реэкспорт), если используется.
  - `UrllibTransport` — подкласс/обёртка общего транспорта с методами
    `json(url, headers, timeout)` (= `request("GET", …)`) и
    `resolve(url, headers, timeout)` (= `request("GET", …,
    follow_redirects=False)`), возвращающими `soundcloud.HttpResponse`.
  - `_get_json`: цикл через `RetryPolicy(retries, backoff).budget(sleep,
    rng)`. Повторять: `NetworkError` транспорта, 5xx, **429** (с
    `Retry-After`, если есть). Сообщения при исчерпании — **прежние**
    («SoundCloud ограничил частоту запросов: подождите и повторите»,
    `SoundCloud вернул {status}`, исходный `NetworkError`).
  - `stream_location`: те же повторы для `NetworkError`, 5xx и 429; ответы
    3xx/401/403/404 — как сейчас, без повторов. Итоговые ошибки прежние
    (`NetworkError(f"CDN SoundCloud ответил {status}")` для 5xx и т. д.).
  - `_backoff_sleep` удалить.
- **Spotify** (`spotify/client.py`):
  - `class HttpResponse(net.http.HttpResponse)` с `service = "Spotify"`.
  - `UrllibTransport` — общий транспорт (метод `request` с той же
    сигнатурой, `response_class=spotify.HttpResponse`).
  - `_request`: повторять `NetworkError` транспорта, 5xx и **429**
    (`Retry-After`). Логику 401 → один `_refresh()` и повтор **не менять**
    (она не тратит паузу бюджета, но тратит попытку, как сейчас). Итоговые
    сообщения прежние.
- **Яндекс** (`yandex/adapter.py::_call`): заменить ручной расчёт паузы на
  `RetryBudget`; поведение то же. `MAX_RETRY_DELAY` оставить как константу
  совместимости, равную `RetryPolicy.max_total_wait` (и передавать её в
  политику). `_retryable` не трогать.

Конструкторы клиентов строят политику из своих `retries`/`backoff` (значения
по умолчанию те же: 3 и 0.5), `sleep` и `rng` передаются в `budget()`.

## Тесты — сначала падающие

`tests/test_net_retry.py`:

- `wait` возвращает `False` на последней попытке и не спит;
- паузы растут ×2, jitter в пределах `[delay, delay × 1.2]` (подставной
  `rng`, фиксированный `random.Random(0)`);
- суммарное ожидание не превышает `max_total_wait`: при большом `backoff`
  `wait` возвращает `False`, ничего не проспав;
- `retry_after` используется вместо backoff; слишком большой
  `retry_after` → `False` без сна;
- `parse_retry_after`: `"2"` → 2.0, `"Wed, 21 Oct 2015 07:28:00 GMT"` →
  `None`, `"-1"` → `None`, нет заголовка → `None`, регистр имени не важен;
- `HttpResponse.json` с битым телом — `ApiError` с именем сервиса;
- `UrllibTransport` с `urlopen`, подменённым на функцию, бросающую
  `urllib.error.URLError` → `NetworkError`; `HTTPError(503)` → ответ 503.

В тестах провайдеров (новые функции в **новом** файле
`tests/test_provider_retry.py`, существующие файлы не трогать):

- SoundCloud: 429 → 200 — запрос прошёл, был один сон; 429 с
  `Retry-After: 1` → сон ровно 1.0; постоянный 429 → прежняя ошибка «частоту»
  и `retries` вызовов транспорта;
- SoundCloud `stream_location`: 503 → 302 — адрес получен; `NetworkError` →
  302 — получен; постоянный 503 → прежний `NetworkError`;
- Spotify: `NetworkError` → 200 — прошёл; 429 → 200 — прошёл; постоянный
  `NetworkError` → `NetworkError` после `retries` попыток;
- Spotify: 401 + refresh по-прежнему один раз (существующий тест
  `test_401_refreshes_once_and_retries_request` должен остаться зелёным);
- все клиенты: суммарное ожидание на один запрос ≤ 4 с (сумма аргументов
  подставного `sleep`) при `retries=10`.

На старом коде должны падать тесты 429/`Retry-After`/сети у Spotify/
`stream_location` — зафиксируй какие.

## Жёсткие правила

- Существующие тесты и `tests/cli_snapshot.json` не менять. Если
  существующий тест противоречит новому поведению — остановиться и описать.
- Тексты ошибок для пользователя не менять (они проверяются тестами и
  попадают в CLI).
- В ошибки и журнал не попадают URL с query, токены, тела ответов (см. 
  `neurowave/logs.py`).
- Новые зависимости не добавлять: только stdlib.
- Не коммитить и не пушить.
- Трогать только: новый пакет `src/neurowave/net/`, `src/neurowave/
  soundcloud/client.py`, `src/neurowave/soundcloud/__init__.py` (только
  экспорт), `src/neurowave/spotify/client.py`, `src/neurowave/spotify/
  __init__.py` (только экспорт), `src/neurowave/yandex/adapter.py` (только
  `_call` и `MAX_RETRY_DELAY`), новые тесты.

## Проверка

```bash
ruff check src tests
NEUROWAVE_KEYRING=off QT_QPA_PLATFORM=offscreen python3 -m pytest -q -m "not integration"
NEUROWAVE_KEYRING=off python3 -m pytest -q -m integration
```

Отчёт: какие новые тесты падали на старом коде, хвосты прогонов и ruff,
список файлов, таблица «было/стало» по правилам повторов, отличия от плана с
причинами.
