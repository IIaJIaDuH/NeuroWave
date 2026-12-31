# Design system — Deep Space (proposal)
> 31.12.2026 окно собрано по макетам владельца. Действующие цвета: `ui/theme/tokens.py`, материалы: `ui/components/skin.py`. Таблица ниже сохранена как история.

Основой является [BRAND-BOOK](../brand/BRAND-BOOK.md).
| Token | HEX | Purpose |
|---|---|---|
| Midnight | #0B101A | фон |
| Panel | #151F2B | поверхности |
| Mint | #81F2B1 | бренд, play, active |
| Cyan | #37D7E8 | графики, звук |
| Violet | #9B6DE5 | Franky, motion |
| Ivory | #F2F4F0 | текст |
| Muted | #A9B5C2 | вторичный текст |
| Amber | #E8B45B | предупреждения |
| Error (new) | #F87171 | ошибки |
| Border (new) | #263344 | разделители |
| Hover (new) | #1C2938 | hover |

Spacing 4/8/12/16/24/32; карточки radius 12–16, кнопки 8–12, обложки квадратные. Основной текст 14–16, meta 12–13, заголовки 20–32 логических px. Системный гротеск с кириллицей, табличные цифры времени. Контраст AA 4.5:1 обычный, 3:1 крупный и значимые границы. Неон только акцент, не весь экран; без тяжёлого blur. SVG единый стиль 1.5–2px; лицензии проверять. Состояния default/hover/pressed/focus/disabled/loading/error; фокус явный. Анимации 120–220мс, reduced-motion отключает.
Темы Deep Space, Monochrome, High Contrast — предложения. Цвета не менять в существующем runtime до отдельного PR.
Лого: Neyrowave + голова Franky, вторичный знак голова, tray монохром. Канон [FRANKY-V2-CANON](../brand/FRANKY-V2-CANON.md), не менять лицо/ухмылку/очки/наушники/швы. 
