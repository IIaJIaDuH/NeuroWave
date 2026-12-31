# Карта проекта

Где что лежит, кто с кем связан и какой файл открывать под задачу. Правила слоёв и причины решений описаны в [ARCHITECTURE.md](ARCHITECTURE.md).

## Как идёт звук

```mermaid
flowchart TB
  WIN["Окно и трей<br/>ui/, integrations/tray.py"] --> DISP["Диспетчер команд<br/>dispatcher.py"]
  DISP --> PL["Плеер и очередь<br/>player.py, queue.py, playback/"]
  CLI["Терминал и медиаклавиши<br/>cli_commands/, integrations/mpris.py"] --> PL
  SRC["Источники<br/>providers/"] -->|ссылка на поток| PL
  PL <--> ST[("Кеш, база, токены<br/>storage/")]
  PL -->|JSON IPC| MPV["Отдельный процесс mpv<br/>audio/mpv.py и фильтры DSP"]
  MPV --> OUT["PipeWire или PulseAudio<br/>Bluetooth, HDMI"]
  MPV -.->|копия потока| CAP["Общий захват<br/>franky/capture.py"]
  CAP --> FR["DJ Franky<br/>franky/, рисуется в окне"]
  CAP --> LAB["Спектр и уровни<br/>Sound Lab"]
```

Франки и Sound Lab только слушают поток и рисуют. Если они сломаются, музыка продолжит играть.

## Корень репозитория

| Путь | Что внутри |
|---|---|
| `src/neurowave/` | Код приложения |
| `tests/` | Тесты; `tests/fixtures/yandex/` содержит синтетические ответы Яндекса |
| `docs/` | Документы, [указатель](README.md) |
| `packaging/` | Установка и откат (`install.sh`), ярлык, иконка, скрипты замеров и долгого прогона |
| `tools/` | Сборка и демо Франки, деталей интерфейса и шрифтов, снимки окна, проверка захвата звука |
| `assets/brand/franky/` | Превью и исходники старого спрайтового рига |
| `.github/` | Проверки CI, шаблоны PR и задач |

## Код: `src/neurowave/`

| Часть | За что отвечает |
|---|---|
| `player.py`, `queue.py`, `state.py` | Сервис плеера, очередь, допустимые состояния |
| `playback/` | «Моя волна», предзагрузка следующего трека, выбор выхода, сеанс окна |
| `audio/` | Управление mpv, профили и граф DSP, список выходов |
| `providers/` | Яндекс, локальные файлы, SoundCloud, Spotify; у каждого своя папка |
| `net/` | Общие HTTP-запросы и повторы |
| `storage/` | SQLite, дисковый кеш, токены |
| `ui/` | Окно: `pages/` экраны, `components/` детали, `data/` логика без Qt, `theme/` цвета, `state/` размер и вид окна, `skin/` картинки деталей, `fonts/` шрифты |
| `franky/` | Действующий Франки: мимика, рендерер на C++. Здесь же общий захват `franky/capture.py` и измеритель Sound Lab `franky/levels.py`, `franky/meter.py` |
| `integrations/` | MPRIS и трей |
| `cli.py`, `cli_commands/` | Команды терминала, диагностика, отчёт о сбое |
| `config.py`, `logs.py`, `errors.py`, `events.py`, `domain.py` | Настройки и пути, журнал, ошибки, события, модели трека |

### Старое, что ещё лежит в коде

| Путь | Почему не трогать как действующее |
|---|---|
| `report.py` | Прежний отчёт. Команда `doctor --report` использует `cli_commands/report.py` |
| `yandex/`, `spotify/`, `soundcloud/`, `local/` | Пути для совместимости. Настоящий код в `providers/` |

## Что править под задачу

| Задача | Начать отсюда | Тесты |
|---|---|---|
| Яндекс изменил ответ | `providers/yandex/adapter.py` | `test_yandex_contract.py`, `test_yandex_adapter.py` |
| Очередь, пауза, автопереход | `player.py`, `queue.py` | `test_player*.py`, `test_queue.py` |
| Падение или зависание mpv | `audio/mpv.py` | `test_mpv_backend.py`, `test_mpv_integration.py` |
| Профиль звука | `audio/dsp_profiles.py`, `audio/dsp_controller.py` | `test_dsp_*.py` |
| Захват PCM | `franky/capture.py`, [ADR-0008](decisions/0008-shared-pcm-capture.md) | `test_pcm_hub.py`, `tools/check_franky_audio.sh` |
| Спектр, пик и RMS | `franky/meter.py`, `franky/levels.py`, экран в `ui/components/spectrum.py` | `test_sound_meter.py`, `test_ui_soundlab_analyzer.py` |
| Bluetooth и HDMI | `audio/devices.py`, `playback/outputs.py` | `test_devices.py`, `test_playback_outputs.py` |
| Кеш и база | `storage/` | `test_cache*.py`, `test_storage.py`, `test_migration.py` |
| Экран окна | `ui/pages/`, затем `ui/viewmodel.py` | `test_ui_*.py`, `test_viewmodel.py` |
| Цвета и отступы | `ui/theme/tokens.py` | `test_ui_theme.py` |
| Металл, ручки, рамы, шрифты | `ui/components/skin.py`, `ui/components/plate.py`; сами картинки собирает `tools/build_skin.py` | `test_ui_skin.py` |
| Мимика Франки | `franky/engine.py` | `test_franky_engine2.py` |
| Вид и анимация Франки | `franky/panel.py`, `franky/native/`; баннер в `ui/components/wave_art.py` | `test_franky_panel.py`, `test_ui_wave_art.py` |
| Команда терминала | `cli_commands/parser.py` и файл команды | `test_cli_*.py` |
| Медиаклавиши и панель | `integrations/mpris.py` | `test_mpris.py` |
| Установка, обновление, откат | `packaging/install.sh`, `packaging/install-desktop.sh` | `test_install_user.py`, `test_install_desktop.py` |

## Файлы на компьютере пользователя

| Что | Обычный путь |
|---|---|
| Программа после `install.sh` | `~/.local/share/neurowave-app`, команда `~/.local/bin/neurowave` |
| Настройки | `~/.config/neurowave/config.json` |
| История и снимок очереди | `~/.local/share/neurowave/state.db` |
| Кеш треков | `~/.cache/neurowave/media` |
| Журнал | `~/.local/state/neurowave/neurowave.log` |
| Токен | Системное хранилище паролей или файл в `~/.local/share/neurowave/` |

Точные пути показывает `neurowave doctor`. Переменная `NEUROWAVE_HOME` переносит всё в одну папку.

## Где правда

| Вопрос | Источник |
|---|---|
| Что делаем сейчас | [ROADMAP.md](ROADMAP.md) |
| Что проверено и чем | [BETA-CHECKLIST.md](BETA-CHECKLIST.md) |
| Что умеет программа | [IMPLEMENTATION.md](IMPLEMENTATION.md) |
| Почему выбрано так | [decisions/](decisions/) |
| Как выглядит Франки | [brand/FRANKY-V2-CANON.md](brand/FRANKY-V2-CANON.md) |
| Что было раньше | [archive/](archive/README.md) и [CHANGELOG](../CHANGELOG.md) |

Если документ спорит с кодом, прав код, а документ нужно исправить в том же PR.

## Ветки

Рабочая ветка одна: `main`. Новая работа идёт в короткой ветке и попадает в `main` через PR. Старые ветки на GitHub закрыты для изменений и хранятся как архив, начинать от них новую работу не нужно.
