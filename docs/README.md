# Указатель документов

Если открываешь проект впервые, читай по порядку: [карта](PROJECT-MAP.md), [архитектура](ARCHITECTURE.md), [CONTRIBUTING](../CONTRIBUTING.md).

## Сейчас

| Документ | На какой вопрос отвечает |
|---|---|
| [PROJECT-MAP.md](PROJECT-MAP.md) | Где что лежит и какой файл править |
| [ROADMAP.md](ROADMAP.md) | Что делаем сейчас и что потом |
| [ROADMAP-2027.md](ROADMAP-2027.md) | Предлагаемая продуктовая дорожная карта и ближайшая итерация |
| [TASK-CLAUDE-SOUNDLAB-PRO.md](TASK-CLAUDE-SOUNDLAB-PRO.md) | Задание Claude: общий PCM-анализ и спектроанализатор |
| [BETA-CHECKLIST.md](BETA-CHECKLIST.md) | Что проверено, чем и что открыто |
| [manual-test.md](manual-test.md) | Ручная проверка 0.1.0 на компьютере владельца: установка, обновление с `front`, пункты с местом для результата |
| [IMPLEMENTATION.md](IMPLEMENTATION.md) | Что умеет программа, команды и ограничения |
| [ARCHITECTURE.md](ARCHITECTURE.md) | Как устроены слои и что нельзя нарушать |
| [HELP.md](HELP.md) | Что делать, если не работает |
| [RISKS.md](RISKS.md) | Что может сломаться и как это снижаем |
| [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md) | Лицензии зависимостей и рисунков |
| [SMOKE-SPRINT1.md](SMOKE-SPRINT1.md) | Ручная проверка терминальной части на Mint |
| [SPEC.md](SPEC.md) | Исходное техническое задание |

## Решения

| ADR | Решение |
|---|---|
| [0001](decisions/0001-research-first.md) | Сначала исследование |
| [0002](decisions/0002-python-core-prototype.md) | Ядро на Python |
| [0003](decisions/0003-ui-foundation.md) | Окно на Qt Widgets |
| [0004](decisions/0004-multi-provider.md) | Источники заявляют только реальные возможности |
| [0005](decisions/0005-audio-engine.md) | Отдельный mpv, IPC и lavfi |
| [0006](decisions/0006-license.md) | Лицензия MIT |
| [0007](decisions/0007-usb-mixtape.md) | USB Mixtape, предложение |
| [0008](decisions/0008-shared-pcm-capture.md) | Один захват PCM, независимые подписчики |

## Темы

- [brand/](brand/README.md): DJ Franky, канон v2, настройка анимации, характер.
- [front/](front/README.md): спецификация окна, дизайн-система и макеты.
- [features/usb-mixtape/](features/usb-mixtape/README.md): проект функции. **Кода в `main` нет.**
- [Галерея пульта NeuroWave](images/console/README.md) и снимки для README.

## Архив

[archive/](archive/README.md): законченные планы и отчёты на прошлые даты. Текущее состояние они не описывают.
