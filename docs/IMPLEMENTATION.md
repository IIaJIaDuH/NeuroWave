# NeuroWave Music Core — что реализовано

Что программа умеет сейчас, какие есть команды и где границы. Планы лежат в
[ROADMAP.md](ROADMAP.md), устройство в [ARCHITECTURE.md](ARCHITECTURE.md),
расположение файлов в [карте проекта](PROJECT-MAP.md).

## Что это

Одно ядро плеера, которым управляют окно, терминал, трей и MPRIS. Ядро отвечает
за вход, каталог, «Мою волну», очередь, состояние, кеш и историю. Звук выводит
отдельный процесс `mpv`. Окно на Qt, Sound Lab и DJ Franky подключаются
дополнительно: без них терминальная часть работает.

```
Окно / трей ── диспетчер ──┐
Терминал / MPRIS ──────────┤
                           ▼
PlayerService ── Queue ── PlayerStateMachine
        │            │
        │            └── SQLite (история, лайки, снимок очереди)
        ├── ProviderRouter ── выбор адаптера по track.provider (`provider:track_id`)
        ├── Yandex / Local / SoundCloud ── каталог и ссылка на поток
        ├── Spotify ── каталог и пульт, без потока
        ├── MediaCache ── лимит 2 ГБ, LRU, TTL 7 дней, предзагрузка
        └── AudioBackend ── mpv (JSON IPC) | null (тесты и диагностика)
```

Снимок очереди сохраняется при выходе, но при запуске пока **не
восстанавливается**: это задача из [ROADMAP](ROADMAP.md#сейчас).

## Установка

Нужны Python ≥ 3.10 и `mpv` для звука.

```bash
sudo apt install mpv
python3 -m venv .venv
. .venv/bin/activate
pip install -e '.[desktop,local]'   # окно, трей, MPRIS, keyring и теги файлов
neurowave doctor            # проверка окружения, без токенов
neurowave login             # OAuth Device Flow в браузере
neurowave app               # окно
neurowave wave              # «Моя волна» в терминале
```

Только терминальная часть: `pip install -e .`. Анимация DJ Franky 2.0 необязательна: `python tools/build_franky.py` (нужен `g++`); режим «В ритм» читает отдельный поток mpv утилитами `pw-dump`/`pw-cat` из `pipewire-bin` или `parec` из `pulseaudio-utils`. Подробности — [DJ Franky 2.0](brand/FRANKY-ENGINE-2.md).

Токен хранится в системном keyring, если он доступен; иначе — в файле с
правами `0600` в `~/.local/share/neurowave/token`. Токен не выводится в
логи, диагностику и отчёты.

## Ярлык на рабочем столе

После установки окружения:

```bash
./packaging/install-desktop.sh          # меню приложений + рабочий стол
./packaging/install-desktop.sh --menu   # только меню
```

Скрипт создаёт `~/.local/share/applications/neurowave.desktop` и ярлык на
рабочем столе с абсолютным путём к `.venv/bin/neurowave`; ярлык открывает окно
`neurowave app`, ставит иконку из `packaging/neurowave.svg` и отмечает файл
доверенным через `gio` (требование Cinnamon в Linux Mint).
Если `mpv` не найден, скрипт предупреждает об этом, но ярлык всё равно создаёт.

Удалить ярлык: `rm ~/.local/share/applications/neurowave.desktop ~/Desktop/neurowave.desktop`.

## Команды

| Команда | Назначение |
|---|---|
| `neurowave --json doctor` | окружение: Python, зависимости выбранного провайдера, mpv, keyring, каталоги, токен, сеть |
| `neurowave login` / `logout` | вход по Device Flow и удаление токена |
| `neurowave me` | аккаунт и признак подписки Плюс |
| `neurowave search "запрос"` | треки, исполнители, альбомы, плейлисты |
| `neurowave wave [--seconds N]` | непрерывная «Моя волна» с feedback |
| `neurowave wave --mpris` | то же + публикация в MPRIS (панель, `playerctl`, медиа-клавиши) |
| `neurowave play "запрос"` | поиск → очередь → воспроизведение |
| `neurowave play --id 123456` | воспроизведение по ID (сырой ID выбранного провайдера) |
| `neurowave playlist 3` | воспроизведение своего плейлиста по `kind` |
| `neurowave tray` | волна + значок в системном трее + MPRIS (нужен extras `ui`) |
| `neurowave library [--limit N]` | понравившиеся треки |
| `neurowave playlists` | список своих плейлистов |
| `neurowave like ID` / `unlike ID` | лайк и снятие лайка |
| `neurowave cache info\|clear\|evict` | состояние и очистка кеша |
| `neurowave providers` | провайдеры: что подключено, что умеет, что не подключено и почему |
| `neurowave devices` | устройства Spotify Connect (`*` — активное) |
| `neurowave connect "имя"` | перенести воспроизведение на устройство Spotify |
| `neurowave remote play\|pause\|next\|previous` | управление чужим плеером (`--uri` для play) |
| `neurowave --json status` | конфигурация, провайдер, кеш, недавняя история |
| `neurowave --provider local play "запрос"` | воспроизведение файлов из локальной папки |
| `neurowave --provider local wave` | случайная выборка из локальной библиотеки |

`--json` — общий флаг и ставится до подкоманды (`neurowave --json status`, не `neurowave status --json`).
Команды `devices`/`connect`/`remote` требуют возможности
`DELEGATED_PLAYBACK`: у Яндекса и локальных файлов они отвечают «не
поддерживает», а не молчат.

В интерактивном режиме: `q` — выход, `n` — следующий, `p` — пауза,
`+`/`-` — громкость, `s` — состояние и качество источника.
`--backend null` отключает звук и полезен для проверки логики.

## Провайдеры музыки

Провайдер — это не «сервис вообще», а набор явных возможностей
(`src/neurowave/providers`). Подключены четыре:

| Провайдер | Возможности | Вход | Кеш |
|---|---|---|---|
| `yandex` | `CATALOG`, `LIBRARY`, `PLAYLISTS`, `PERSONAL_RADIO`, `DIRECT_STREAM` | OAuth Device Flow | да |
| `local` | `CATALOG`, `DIRECT_STREAM`, `SHUFFLE_LIBRARY` | не требуется | нет |
| `soundcloud` | `CATALOG`, `DIRECT_STREAM` | API-ключ (`login --token`) | нет |
| `spotify` | `CATALOG`, `DELEGATED_PLAYBACK` | OAuth access token (`login --token`) | нет |

```bash
neurowave providers                    # что подключено и что умеет
neurowave --json providers             # то же машиночитаемо
neurowave --provider yandex wave       # провайдер на сессию
neurowave --provider local wave        # случайная выборка, не персональный поток
neurowave --provider soundcloud login --token <client_id>   # ключ приложения
neurowave --provider soundcloud play "запрос"               # поток playable-треков в mpv
neurowave --provider spotify devices                       # устройства Spotify Connect
neurowave --provider spotify connect "Kitchen"             # перенести воспроизведение
neurowave --provider spotify remote play "запрос"          # играть на устройстве Spotify
```

Выбор провайдера хранится в `config.json` (`provider`, по умолчанию `yandex`).
Токен у каждого провайдера свой: запись keyring `<provider>-oauth` или файл
`token.<provider>` с правами 0600 (для Яндекса — исторические имена);
провайдерам с `AuthKind.API_TOKEN` ключ передаётся через `login --token`
(в вывод не попадает);
провайдерам с `AuthKind.NONE` токен не нужен, и `login` так и говорит.

### Квалифицированные ID

`Track.key` = `provider:track_id`; `Track.id` остаётся сырым ID для адаптера.
По `key` работают очередь, история, лайки, снимок очереди и ключи дискового
кеша, поэтому одинаковые ID у разных провайдеров не смешиваются.
`ProviderRouter` отдаёт `stream_url`, `wave_tracks` и `wave_feedback` тому
адаптеру, которому принадлежит трек, а `cache_allowed` решает, можно ли класть
поток в кеш. SQLite переведён на схему v2: при первом открытии старой БД
история и лайки получают провайдера `yandex` (других провайдеров тогда не было).

### Локальные файлы

`LocalMusicAdapter` сканирует `local_music_dir` (по умолчанию `~/Music`),
читает теги через `tinytag` (MIT), если он установлен (`pip install -e '.[local]'`),
иначе берёт «Исполнитель - Название» из имени файла и папку как альбом.
Скрытые файлы и не-аудио пропускаются; пути проверяются на выход за пределы
папки; `lossless` выставляется только по расширению. `PERSONAL_RADIO` у него
нет намеренно: «волна» — случайная выборка, CLI предупреждает об этом.
`library`, `like` и `playlists` возвращают понятный отказ «не поддерживает»,
а не пустой список. Кеш и предзагрузка отключены: файл уже на диске.

### SoundCloud

`SoundCloudAdapter` подключён ровно в границах API: поиск и поток для
`playable`-треков. Ключ приложения или пользовательский access token
проверяется дешёвым запросом при входе и сохраняется тем же `TokenStore`
(`neurowave login --token <ключ>`): неверный ключ отклоняется сразу и не
записывается, а при недоступной сети ключ сохраняется с предупреждением.
Access token отправляется заголовком `Authorization: OAuth`, client_id —
параметром `client_id`. Сеть инкапсулирована в `providers/soundcloud/client.py` на стандартной
библиотеке; транспорт, сон и повторы инъектируются, поэтому тесты не ходят в
интернет.

Что явно не делается: превью и `blocked` треки не попадают в очередь (30 секунд
— не трек), `stream_url` перепроверяет доступность перед выдачей ссылки,
`library`/`playlists`/`wave` отвечают «не поддерживает», а кеш и предзагрузка
отключены (`cache_allowed=False`) — постоянное хранение запрещено условиями.
Атрибуция обязательна: исполнитель берётся из `user.username`, страница трека
лежит в `Track.url` и печатается в `search` и при воспроизведении.

### Spotify — только «пульт»

`SpotifyAdapter` умеет ровно две вещи: каталог (`CATALOG`) и управление чужим
устройством (`DELEGATED_PLAYBACK`). `stream_url` в адаптере нет намеренно —
Web API не выдаёт ссылку на поток, поэтому `mpv` не участвует, а `neurowave
play` для Spotify отвечает «не поддерживает: поток в mpv» ещё до проверки
входа.

```bash
neurowave --provider spotify login --token <access token> \
  --refresh-token <refresh token> --client-id <client_id>
neurowave --provider spotify devices
neurowave --provider spotify connect "Living Room"
neurowave --provider spotify remote play "запрос"     # или --uri spotify:track:…
neurowave --provider spotify remote pause|next|previous
```

Токен проверяется запросом `/me` при входе; `403` переводится в понятное
требование Premium, `404` — в «нет активного устройства». `me` показывает
подписку Premium, если сервис вернул `product=premium`. Кеша нет
(`cache_allowed=False`): хранить нечего, звук остаётся в Spotify. Сеть
изолирована в `providers/spotify/client.py`, транспорт подменяется в тестах.

**Жизнь токена.** С `--refresh-token` и `--client-id` credentials лежат в
одном JSON-слоте `TokenStore` (`providers/spotify/auth.py`, плоский токен тоже читается —
старые входы не ломаются). Клиент обновляет access token заранее по
`expires_at` и один раз по `401`, затем повторяет исходный запрос; новый
`refresh_token` и срок сохраняются, а CLI после команды записывает обновлённые
credentials обратно. Если обновление не настроено или refresh отклонён, ошибка
называет причину и точную команду входа: «Токен Spotify истёк или отозван,
обновление не настроено. Выполните вход заново: neurowave login --token …
--refresh-token … --client-id …».

Плоский access token без refresh остаётся рабочим, но живёт час — при
истечении `play`/`devices` попросят войти заново, а не покажут «неизвестную
ошибку».

Сторонние провайдеры подключаются без правки ядра — entry points группы
`neurowave.providers`, возвращающие `ProviderSpec`:

```toml
[project.entry-points."neurowave.providers"]
soundcloud = "my_provider:spec"
```

**Честные ограничения** (детали и ссылки — [ADR-0004](decisions/0004-multi-provider.md)):

* поток в `mpv` официально отдают Яндекс Музыка, SoundCloud (для `playable`
  треков) и локальные файлы;
* Spotify, Deezer, TIDAL, Apple Music отдают только каталог/библиотеку, а
  воспроизведение — в своём плеере или через SDK; Spotify возможен только как
  «пульт» через Spotify Connect;
* у VK Музыки публичного музыкального API нет (аудио-методы закрыты с 2016),
  YouTube Music отдельного API не имеет, а извлечение аудио запрещено политикой.

## Отключение выхода

Если sink, на котором играет mpv этой сессии, исчез из системы (Bluetooth
отключился, выдернули USB), плеер ставит паузу: событие `paused`, затем
`output_lost` («Выход отключён, музыка на паузе»). Настройка
`pause_on_output_loss`, по умолчанию включена. Работает в окне и в терминале.

* Смена выхода в плеере или выхода по умолчанию в системе при живом прежнем
  выходе, появление нового устройства, смена трека и перезапуск mpv паузу не
  ставят.
* Возвращение устройства само ничего не запускает. Пока выбранного в плеере
  выхода нет, mpv стоит на `auto`; настройка сохраняется, и при следующем Play
  или треке вернувшийся выход применяется снова.
* Нужны `pactl` и PulseAudio или pipewire-pulse. Без них поведение прежнее.
  Код: `playback/output_loss.py` (`pactl subscribe`, раз в 2 с страховочный опрос).
* Проверка: `bash tools/check_output_loss.sh pulse|pipewire-pulse` на настоящем
  mpv и виртуальных sink. Физический Bluetooth и USB не проверялись.

## MPRIS и системный трей

Ядро о D-Bus и Qt не знает: интеграции живут в `src/neurowave/integrations`
и вызывают только публичные методы `PlayerService`. В `PlayerService` ничего
не менялось.

* `neurowave wave --mpris` — сессия в терминале плюс сервис
  `org.mpris.MediaPlayer2.neurowave` на пути `/org/mpris/MediaPlayer2`.
* `neurowave tray` — то же плюс значок в системном трее: пауза, следующий,
  предыдущий, текущее качество источника, выход.
* Поддерживаются `Play`, `Pause`, `PlayPause`, `Stop`, `Next`, `Previous`,
  `Seek`, `SetPosition` (игнорируется для чужого `trackid`), свойства
  `PlaybackStatus`, `Metadata`, `Position`, `Volume` (0.0 … 1.3) и сигнал
  `PropertiesChanged` раз в 0.5 с при изменениях.
* `CanQuit` включается только когда сессии передан колбэк завершения; из CLI
  это `false`, чтобы MPRIS-клиент не убил воспроизведение.
* Нет `dbus-next`, нет сессионной шины или нет `PySide6` — сессия продолжает
  играть, а причина печатается в stderr. Зависимости: extras `mpris`, `ui`
  или `desktop`.

```bash
pip install -e '.[desktop]'      # MPRIS + трей + keyring
playerctl -p neurowave status    # если установлен playerctl
busctl --user introspect org.mpris.MediaPlayer2.neurowave /org/mpris/MediaPlayer2
```

## Гарантии, заложенные в код

- **Честное качество.** Показывается кодек и битрейт фактически выданного
  потока; `lossless` выставляется только по кодеку (`flac`, `alac` и т. п.),
  а не по наличию подписки.
- **Никаких выдуманных треков.** В очередь попадают только объекты,
  полученные от сервиса; поиск и очередь работают с реальными ID.
- **Устойчивость к сбоям.** Сетевые ошибки повторяются с экспоненциальным
  backoff; `401` сразу превращается в требование повторного входа; недоступный
  трек пропускается, но после двух подряд ошибок сессия останавливается с
  понятным overlay-состоянием вместо бесконечных запросов.
- **Ошибка feedback не ломает музыку.** Отправка `trackStarted`/`skip`/
  `finished` в «Мою волну» проглатывается при сбое.
- **Треки не смешиваются.** Любая запись — это `provider:track_id`; очередь,
  история, лайки и кеш различают одинаковые ID разных провайдеров.
- **Аудио не ждёт UI и сеть.** Аудиовыход — отдельный процесс `mpv`; ядро
  только отдаёт ссылку и команды.
- **Приватность.** В логах и `doctor` нет токена, заголовков и истории
  прослушивания; данные аккаунта не отправляются наружу.
- **Кеш ограничен.** Квота по умолчанию 2 ГБ, LRU-вытеснение, TTL 7 дней,
  ручная очистка; кеш не превращается в офлайн-библиотеку.
- **Корректное состояние.** Переходы плеера валидируются
  (`idle → ready → buffering → playing ↔ paused → stopped`), ошибки живут в
  отдельных overlay-состояниях и не подменяют состояние воспроизведения.

## Границы текущего среза

Не реализовано и не заявлено работающим:

- темы Monochrome и High Contrast — сейчас одна дизайн-система Deep Space;
  полировка, доступность и упаковка окна (UI-09, кроме страницы настроек);
- адаптеры VK/Deezer/TIDAL/YouTube Music и др. — только реестр и контракт
  возможностей (Яндекс, локальные файлы, SoundCloud и Spotify-пульт уже
  реализованы);
- глобальные горячие клавиши, автозапуск;
- пресеты, привязанные к устройству, и FFT-спектроанализатор (Pure/Enhanced,
  эквалайзер и лимитер работают — Sound Lab, PR-03 и PR-04; спектр
  изолированного потока mpv используется только для режима «В ритм» у DJ Franky);
- USB Mixtape: спецификация и ADR-0007 предложены, в `main` кода нет;
- тексты песен, подкасты, Ynison;
- ИИ-диджей: у DJ Franky есть только реакции на правилах; профиля вкуса,
  LLM, голоса, TTS и студии генерации нет;
- AppImage и упаковка.

Сделано и влито 12.12.2026 ([PR #43](https://github.com/IIaJIaDuH/NeuroWave/pull/43)):
окно в духе студийного пульта — оболочка, экраны, «Сейчас играет», мини-плеер,
Sound Lab, страница настроек и диагностики; долги ядра BE-01; DJ Franky 2.0.

Проверяется в CI на каждый push: модульные тесты на Python 3.10–3.13, окно
offscreen, интеграция с настоящим `mpv`, стресс, изолированный поток для
«В ритм» (pipewire, pipewire-pulse, pulse), mypy и ruff. **Не проверено:**
новое окно на реальном рабочем столе Mint/X11 и отображение Bluetooth/HDMI
при исчезновении выхода, трей на живой панели; физическая слышимость и живой
аккаунт проверяются на стенде отдельно — для этого нужны аккаунт, звуковое
устройство и рабочий стол на целевой машине.

## Тесты

```bash
QT_QPA_PLATFORM=offscreen python -m pytest   # 1986 тестов: ядро, провайдеры, окно, интеграция с mpv, стресс
```

Окно проверяется offscreen, интеграция — с настоящим `mpv`. Один тест — живой
анализ потока для «В ритм» — пропускается без частного аудиосервера и идёт
отдельными джобами CI (`tools/check_franky_audio.sh`).

Тесты не ходят в сеть: адаптер проверяется на фейковом клиенте, аудиовыход —
на `NullBackend`, кеш — на временных каталогах и подменяемых часах.
Миграция SQLite проверяется на настоящей базе схемы v1, локальный провайдер —
на временной папке с файлами (без `tinytag` работает резервный путь метаданных),
SoundCloud — на фейковом транспорте: поиск, отбрасывание превью, отказы
`401/403/429/5xx`, адрес CDN и отключённый кеш. Spotify — так же: URL, Bearer,
тела `PUT`/`POST`, `204` без тела, устройства, каталог и отказы без потока,
обновление по `expires_at` и `401`, ротация refresh token и запись credentials.
Интеграции проверяются без D-Bus-демона и без дисплея: MPRIS-логика
тестируется на заглушке, а `tests/test_integrations_optional.py` отдельными
процессами проверяет, что импорт не тянет `dbus-next`/`PySide6` и что
отсутствие шины или Qt приводит к понятному сообщению, а не к падению.

## Следующие шаги

1. Прогон нового окна на реальном рабочем столе Mint/X11 после PR #43 и
   smoke: `doctor` → `login` → `wave` 60 минут, замеры PSS/CPU и поведение
   Bluetooth/HDMI, в том числе при исчезновении выхода. Чек-лист и команды
   замеров: [SMOKE-SPRINT1.md](SMOKE-SPRINT1.md).
2. ADR о выборе UI-основы: принят
   [ADR-0003](decisions/0003-ui-foundation.md) — PySide6/Qt Widgets, ядро в том
   же процессе; критерий пересмотра — замер PSS на Mint.
3. MPRIS + трей: реализованы (`neurowave wave --mpris`, `neurowave tray`,
   мини-плеер и трей в окне); осталось проверить на живом рабочем столе Mint.
   Включать ли MPRIS в приложении по умолчанию — решает владелец.
4. Провайдеры: гейт из ADR-0004 закрыт, подключены локальные файлы, SoundCloud
   и Spotify-пульт; следующее — smoke на целевой машине и решение по VK/Deezer/
   TIDAL (только при официальной потоковой поддержке).
5. Sound Lab: Pure/Enhanced, эквалайзер и лимитер работают (PR-03 и PR-04);
   остались пресеты для Bluetooth и HDMI по идентификатору устройства и
   измерения A/B с браузером — см. [ROADMAP](ROADMAP.md), Sprint 2.
6. Окно: оставшиеся стадии — UI-06 (мастер USB), UI-08 (правила и персона
   Френки, профиль вкуса, LLM/TTS) и UI-09 (полировка, доступность,
   упаковка); статусы — в [ROADMAP-QA](front/ROADMAP-QA.md).
7. Только после этого — ИИ-диджей как отдельный процесс с валидируемыми
   инструментами и проверкой каждого ID.
