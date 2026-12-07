# NEYROWAVE — DJ Franky | Frontend design hub

**Статус:** проектирование; не готовый UI и не разрешение на переписывание ядра. Ветка front от main 1b0fb57. Название продукта Neyrowave — рабочее; техническое имя neurowave сохраняется.

> Собран из кода. Оживлён музыкой.

Музыка — на первом месте, Franky — характер, Sound Lab — инженерия. Linux Mint, нативный лёгкий клиент, качественный звук, несколько источников, никакого обязательного ИИ.

## Начать здесь

- [Полная спецификация интерфейса](FRONTEND-SPEC.md)
- [Дизайн-система](DESIGN-SYSTEM.md)
- [Архитектура и состояния](ARCHITECTURE.md)
- [План реализации и приёмки](ROADMAP-QA.md)
- [Реестр изображений](ASSETS.md)
- [Макеты экранов](mockups/README.md)
- [Оригинальные брендовые документы](../brand/README.md)
- [USB Mixtape](../features/usb-mixtape/README.md)
- [ADR-0003 Qt](../decisions/0003-ui-foundation.md)
- [ADR-0005 аудиодвижок](../decisions/0005-audio-engine.md)

## Что утверждено / что предложено
Утверждён DJ Franky v1 (17.11.2026), исходное направление футуристичного тёмного интерфейса, Linux-first и независимость музыки от AI. Qt Widgets и отдельный mpv — принятые инженерные решения. Палитра брендбука — кандидат; размеры, варианты тем, компоновка и этапы ниже — предложение к утверждению владельцем. Наличие документа не означает реализации.

## Правило работы
Не изменять main, не смешивать с QA-ветками, не подключать FFT/AI до стабилизации. Перед кодом сверить актуальный main, способности провайдеров и состояния PR. Каждый этап — отдельный PR и измеряемая приёмка.

## Franky — preview

![Franky preview](../../assets/brand/franky/franky-preview-128.webp)

128px derivative from owner-supplied WebP, not the canonical PNG. See asset register.

## Archived original plans
- [Product plan, 15 November](source/NeuroWave_Linux_Player_Plan_TZ_v1_2026-11-15.md)
- [Sound Lab and Desktop roadmap, 16 November](source/NeuroWave_Roadmap_ADR0005_SoundLab_Desktop_v1_2026-11-16.md)
