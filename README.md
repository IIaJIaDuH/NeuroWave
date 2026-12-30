# NeuroWave

[![tests](https://github.com/IIaJIaDuH/NeuroWave/actions/workflows/tests.yml/badge.svg)](https://github.com/IIaJIaDuH/NeuroWave/actions/workflows/tests.yml)
[![Python 3.10–3.13](https://img.shields.io/badge/python-3.10–3.13-3776AB)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-81F2B1)](LICENSE)

**Лёгкий музыкальный плеер для Linux с эквалайзером, выбором аудиовыхода и характером.** Играет Яндекс Музыку из вашего аккаунта и файлы с диска, без тяжёлого браузера. За пультом DJ Franky: собран из кода, оживлён музыкой.

![Главный экран NeuroWave](docs/images/window-home.webp)

*Снимок сделан в тестовом режиме Qt offscreen, без живого рабочего стола.*

> Публичное имя проекта Neyrowave, техническое NeuroWave. Переименование пакета и папок отложено.
> Это **неофициальный клиент**: проект не связан с Яндексом и не одобрен им.

## Что умеет

- **Музыка.** «Моя волна», поиск, лайки, плейлисты, очередь, повтор и перемешивание.
- **Источники.** Яндекс Музыка и локальные файлы. SoundCloud и Spotify есть как дополнительные: SoundCloud играет доступные треки, Spotify работает только пультом.
- **Звук.** Режим Pure без обработки и Enhanced с эквалайзером и лимитером. Программа сверяет, что фильтр действительно применился.
- **Sound Lab.** Сравнение профилей A/B, спектр на 32 или 64 полосы, пик и RMS в dBFS. Анализатор включается вручную.
- **Выходы.** Bluetooth и HDMI выбираются в приложении, показывается реальный кодек.
- **Окно.** Экраны музыки, Sound Lab, мини-плеер, трей, настройки и диагностика.
- **Терминал.** Всё основное работает и без окна.
- **DJ Franky.** Необязательный маскот с мимикой. Может двигаться под музыку. Плеером не управляет.

Чего пока нет: реплик Франки, ИИ-диджея, подкастов, текстов песен и USB Mixtape.

## Быстрый старт

Рассчитано на Linux Mint. Нужны Python 3.10 или новее и `mpv`.

### Простая установка

```bash
sudo apt install git python3-venv mpv g++ pipewire-bin
git clone https://github.com/IIaJIaDuH/NeuroWave.git
cd NeuroWave
./packaging/install.sh
```

Скрипт работает без root: ставит программу в `~/.local/share/neurowave-app`, команду в `~/.local/bin/neurowave` и ярлыки в меню и на рабочий стол. `g++` и `pipewire-bin` нужны только для анимации Франки. Если чего-то не хватает, скрипт напечатает одну команду `sudo apt install`.

```bash
neurowave doctor      # проверить окружение
neurowave login       # войти в Яндекс через браузер
neurowave app         # открыть окно
```

Если команда `neurowave` не находится, выйдите из системы и войдите снова.

| Что нужно | Команда из папки проекта |
|---|---|
| Обновить | `git switch main && git pull && ./packaging/install.sh` |
| Вернуть предыдущую версию | `./packaging/install.sh rollback` |
| Узнать активную версию | `./packaging/install.sh status` |
| Удалить программу, оставив данные | `./packaging/install.sh uninstall` |

Подробности: [Помощь](docs/HELP.md#обновление-и-откат).

### Для разработки

Здесь код запускается прямо из папки проекта.

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e '.[desktop,local]'
python tools/build_franky.py      # анимация Франки, нужен g++
neurowave app
```

Ярлык на такую копию ставит `./packaging/install-desktop.sh`. Он заменит ярлык простой установки. Проверки и порядок работы: [CONTRIBUTING](CONTRIBUTING.md).

**Без аккаунта:** `neurowave --provider local app` играет файлы из `~/Music`.

Остальные команды: `neurowave --help` и [справка по командам](docs/IMPLEMENTATION.md#команды).

## Состояние

**Личная бета.** Автор уже слушает на ней музыку. Публичных сборок нет.

- Известные сбои и порядок их исправления: [ROADMAP](docs/ROADMAP.md#сейчас).
- Что проверено живьём, а что только тестами: [BETA-CHECKLIST](docs/BETA-CHECKLIST.md).
- Что изменилось: [CHANGELOG](CHANGELOG.md).

## Куда смотреть

| Хочу | Документ |
|---|---|
| Понять, что где лежит и что править | [Карта проекта](docs/PROJECT-MAP.md) |
| Разобраться в устройстве | [Архитектура](docs/ARCHITECTURE.md) |
| Внести изменение | [CONTRIBUTING](CONTRIBUTING.md) |
| Починить или сообщить о сбое | [Помощь](docs/HELP.md) |
| Настроить Франки | [DJ Franky 2.0](docs/brand/FRANKY-ENGINE-2.md) |
| Найти любой документ | [Указатель](docs/README.md) |

![Sound Lab: сравнение профилей](docs/images/window-soundlab.webp)

*Sound Lab, снимок в режиме Qt offscreen. Играет синтетический сигнал. Спектр и уровни измерены по потоку mpv, кривая A/B расчётная.*

## Приватность

Настройки, история и журнал хранятся на вашем компьютере. Токен лежит в системном хранилище паролей, а если оно недоступно, в файле с правами 0600. В журнале токены и подписанные ссылки скрыты. Подробнее: [Помощь](docs/HELP.md).

## Лицензия

Код под [MIT](LICENSE), обоснование в [ADR-0006](docs/decisions/0006-license.md). Зависимости сохраняют свои лицензии: например, `yandex-music` и PySide6 под LGPL-3.0, `mpv` обычно под GPL. Полный список: [THIRD-PARTY-NOTICES](docs/THIRD-PARTY-NOTICES.md). Рисунки Франки MIT автоматически не покрывает.

Проект не предназначен для обхода подписки, DRM или ограничений доступа. Используйте только свою учётную запись.
