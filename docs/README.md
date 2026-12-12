# Указатель документов

Что читать сейчас, а что оставлено как исторический снимок.

## Актуальное

- [SPEC.md](SPEC.md) — концепция и ТЗ.
- [ARCHITECTURE.md](ARCHITECTURE.md) — архитектура: слои, потоки, границы модулей.
- [IMPLEMENTATION.md](IMPLEMENTATION.md) — что реализовано в коде и что дальше.
- [ROADMAP.md](ROADMAP.md) — дорожная карта и технический долг.
- [REVIEW-2026-12-07.md](REVIEW-2026-12-07.md) — код-ревью и порядок работ (WO).
- [RISKS.md](RISKS.md) — риски и ограничения.
- [BETA-CHECKLIST.md](BETA-CHECKLIST.md) — что проверено для беты и что открыто.
- [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md) — сторонние лицензии и гейты релиза.
- [SMOKE-SPRINT1.md](SMOKE-SPRINT1.md) — ручной smoke-чек-лист на целевой машине; на него ссылается IMPLEMENTATION.md как на действующий.
- [REPORT-2026-11-16.md](REPORT-2026-11-16.md) — отчёт о состоянии на 16.11.2026; ROADMAP.md ссылается на него как на текущий срез и список долга.
- [decisions/](decisions/) — решения по архитектуре (ADR):
  - [0001](decisions/0001-research-first.md) — Research-first, no premature fork;
  - [0002](decisions/0002-python-core-prototype.md) — Python-ядро как первый вертикальный срез;
  - [0003](decisions/0003-ui-foundation.md) — Основа интерфейса: Qt Widgets на PySide6, ядро в том же процессе;
  - [0004](decisions/0004-multi-provider.md) — Провайдеры музыки: возможности вместо обещаний;
  - [0005](decisions/0005-audio-engine.md) — Аудиодвижок: отдельный mpv + JSON IPC + lavfi;
  - [0006](decisions/0006-license.md) — лицензия проекта;
  - [0007](decisions/0007-usb-mixtape.md) — USB Mixtape: автономный экспорт в отдельном модуле.
- [front/](front/README.md) — фронтенд: спецификация интерфейса, дизайн-система Deep Space, архитектура UI, этапы UI-00…UI-09 и макеты.
- [brand/](brand/README.md) — бренд DJ Franky: брендбук, канон v1, характер, анимация под бит.
- [features/usb-mixtape/](features/usb-mixtape/README.md) — ТЗ, безопасность и архитектура USB Mixtape (функция не реализована).
- `plans/` — рабочие планы WO из ревью (поручения исполнителю, после выполнения — с пометкой «Выполнено»):
  - [WO-10a-provider-spec](plans/WO-10a-provider-spec.md) — Особые случаи провайдеров — в `ProviderSpec` (R-15);
  - [WO-10b-net-retry](plans/WO-10b-net-retry.md) — Общая политика повторов и HTTP-транспорт (R-16);
  - [WO-10c-provider-packages](plans/WO-10c-provider-packages.md) — Один пакет на провайдера (A-2);
  - [WO-11-cli-split](plans/WO-11-cli-split.md) — Разрезать `cli.py` (A-1);
  - [WO-11b-cli-reports](plans/WO-11b-cli-reports.md) — Жизненный цикл `Context` и отчёты `status`/`doctor` (остаток A-1);
  - [WO-12a-provider-protocols](plans/WO-12a-provider-protocols.md) — Протоколы по возможностям вместо `getattr` (A-3);
  - [WO-12b-typed-events](plans/WO-12b-typed-events.md) — Типизированные события плеера (A-6);
  - [WO-12c-mypy](plans/WO-12c-mypy.md) — mypy для ядра (T-2);
  - [WO-16-player-split](plans/WO-16-player-split.md) — Разгрузить `PlayerService` (A-4);
  - [WO-17-tooling](plans/WO-17-tooling.md) — Инструменты: ResourceWarning, метка `stress`, pre-commit, указатель документов;
  - [WO-18-mypy-ui](plans/WO-18-mypy-ui.md) — mypy для `ui` и `integrations` (остаток T-2);
  - [WO-08b-verbose-report](plans/WO-08b-verbose-report.md) — `--verbose` и `doctor --report`;
  - [BE-01-backend-debts](plans/BE-01-backend-debts.md) — долги ядра, найденные при работе над окном (выполнено);
  - стадии окна: [UI-01-shell](plans/UI-01-shell.md), [UI-02-music-screens](plans/UI-02-music-screens.md), [UI-02c-favorites](plans/UI-02c-favorites.md), [UI-02d-covers](plans/UI-02d-covers.md), [UI-03-soundlab](plans/UI-03-soundlab.md), [UI-05-nowplaying-mini-tray](plans/UI-05-nowplaying-mini-tray.md), [UI-09a-settings](plans/UI-09a-settings.md); статусы — в [front/ROADMAP-QA.md](front/ROADMAP-QA.md).

## Архив

Исторические документы, не обновляются.

- [SPRINT0-MEASUREMENTS.md](SPRINT0-MEASUREMENTS.md) — замеры Sprint 0: память, CPU, старт, Bluetooth/HDMI, PCM/DSP.
- [QA-RUN-2026-11-16.md](QA-RUN-2026-11-16.md) — QA-прогон Sprint 1 на живом окружении.
- [COMPARISON-CLOUDMUS-YAMUSIC.md](COMPARISON-CLOUDMUS-YAMUSIC.md) — сравнение с CloudMus и YaMusic.
