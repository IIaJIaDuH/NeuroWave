"""Токены студийной темы NeuroWave и генерация QSS. Без Qt: только строки и числа.

Здесь задана палитра актуального интерфейса NeuroWave. Функции контраста
используются в тестах для проверки сочетаний текста и фона.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_HEX_RE = re.compile(r"#[0-9A-Fa-f]{6}")


@dataclass(frozen=True)
class Tokens:
    """Цвета, радиусы, отступы и размеры шрифта одной темы."""

    midnight: str = "#0B0C0C"   # фон
    panel: str = "#151616"      # поверхности
    mint: str = "#C4F735"       # бренд, play, активный пункт
    cyan: str = "#57DEEF"       # графики, звук
    violet: str = "#A26AFF"     # Franky
    ivory: str = "#EFEDE6"      # основной текст
    muted: str = "#A9A8A0"      # вторичный текст
    amber: str = "#E8B45B"      # предупреждения
    error: str = "#F87171"      # ошибки
    border: str = "#34332F"     # разделители
    hover: str = "#22241F"      # hover
    disabled: str = "#7C8381"   # текст выключенных элементов (отличим от muted)
    black: str = "#060708"
    steel: str = "#47494A"
    rim: str = "#86857F"
    lamp: str = "#EBCE97"
    mono: str = "Sofia Sans Semi Condensed"
    sans: str = "Sofia Sans Semi Condensed"
    key_edge: str = "#98B41A"
    key_face: str = "#0C0D09"
    key_highlight: str = "#363D08"
    glow: int = 65
    radius_card: int = 4
    radius_button: int = 3
    space: tuple[int, ...] = (4, 8, 12, 16, 24, 32)
    font_body: int = 15
    font_meta: int = 13
    font_title: int = 25


DEEP_SPACE = Tokens()


def _parse_hex(color: str) -> tuple[int, int, int]:
    """Разобрать цвет вида #RRGGBB; иначе ValueError."""
    if not _HEX_RE.fullmatch(color):
        raise ValueError(f"Ожидался цвет вида #RRGGBB, получено {color!r}")
    return int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)


def _linear(channel: int) -> float:
    """Гамма-декодирование канала по WCAG 2.x."""
    value = channel / 255
    if value <= 0.03928:
        return value / 12.92
    return ((value + 0.055) / 1.055) ** 2.4


def _luminance(color: str) -> float:
    red, green, blue = _parse_hex(color)
    return 0.2126 * _linear(red) + 0.7152 * _linear(green) + 0.0722 * _linear(blue)


def contrast_ratio(fg: str, bg: str) -> float:
    """Коэффициент контраста WCAG 2.x между двумя цветами #RRGGBB.

    Результат от 1.0 (одинаковые цвета) до 21.0 (чёрный на белом).
    Порядок аргументов не важен. Неверный формат — ValueError.
    """
    first, second = _luminance(fg), _luminance(bg)
    lighter, darker = max(first, second), min(first, second)
    return (lighter + 0.05) / (darker + 0.05)


def _rules(tokens: Tokens) -> list[tuple[str, str]]:
    """Правила QSS: (селектор, объявления). Скобки добавляет _render."""
    t = tokens
    return [
        ("#Counter", f"background: {t.black}; border: 1px solid #4b473f; border-radius: 5px; color: {t.mint}; padding: 5px 11px; font-size: 14px; letter-spacing: 0.5px;"),
        ("#Legend", f"color: {t.muted}; font-size: 13px; letter-spacing: 1px;"),
        ("#Lime", f"color: {t.mint}; font-size: 13px;"),
        ("QMainWindow, QWidget", f"background-color: {t.midnight}; color: {t.ivory}; font-size: {t.font_body}px; font-family: \"{t.sans}\", \"DejaVu Sans\";"),
        ("QLabel", "background: transparent;"),
        ("#Topbar", f"background: qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #28292b,stop:1 #151618); border-bottom: 1px solid {t.steel};"),
        ("#Sidebar", f"background-color: {t.panel};"),
        ("#PlayerBar", f"background-color: {t.panel}; border-top: 1px solid {t.border};"),
        (
            "#NavButton",
            f"background: transparent; color: {t.muted}; border: none; "
            f"border-radius: {t.radius_button}px; padding: 8px 12px; text-align: left;",
        ),
        ("#NavButton:hover", f"background-color: {t.hover};"),
        ("#NavButton:checked", f"color: {t.mint}; background-color: {t.hover}; font-weight: bold;"),
        (
            "QPushButton",
            f"background: qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #24241f,stop:0.12 #191a18,stop:1 #0e0e0e); "
            f"color: {t.ivory}; border: 1px solid #4b4840; border-top-color: #6b675d; "
            f"border-bottom-color: #1c1b18; border-radius: 5px; "
            "font-size: 14px; padding: 6px 12px;",
        ),
        ("QPushButton:hover", "background: #20250f; border-color: #8aa81f;"),
        ("QPushButton:pressed", f"background: {t.midnight}; border-color: {t.border}; padding: 8px 12px 6px;"),
        ("QPushButton:checked", f"background: #1b2307; color: {t.mint}; border-color: #8aa81f;"),
        ("#PrimaryButton:hover", "background: #d9ff5c; border-color: #ecffb0;"),
        ("#PrimaryButton:pressed", "background: #9cc41c; border-color: #7f9f15; padding: 8px 16px 6px;"),
        # Квадратные кнопки-иконки (⚙, транспорт): отступы съели бы глиф.
        ("#IconButton", "padding: 0px;"),
        (
            "#PrimaryButton",
            "background: qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #d3f84f,stop:0.5 #b6e022,stop:1 #93b911); color: #10140a; "
            "border: 1px solid #dcff7a; border-bottom-color: #5d770a; border-radius: 6px; padding: 7px 16px; font-weight: bold;",
        ),
        ("#PrimaryButton:disabled", f"background: {t.hover}; color: {t.muted}; border-color: {t.border};"),
        ("QPushButton:disabled", f"color: {t.disabled}; background: {t.panel}; border: 1px solid {t.border}; border-bottom-width: 2px;"),
        ("#NavButton:disabled", f"color: {t.disabled};"),
        # Фокус явный: рамка cyan (DESIGN-SYSTEM). Id-селекторы идут отдельно,
        # потому что их border из базового правила перебил бы общий селектор.
        ("QPushButton:focus, #NavButton:focus, #PrimaryButton:focus", f"border-color: {t.cyan};"),
        (
            "#Hero",
            f"background-color: {t.panel}; border-radius: {t.radius_card}px;",
        ),
        ("#Segment", "background: #0d0d0c; border: 1px solid #45423b; border-radius: 0; font-size: 13px; padding: 6px 8px;"),
        ("#Segment:hover", f"color: {t.mint}; background: #171a0d;"),
        ("#Segment:checked", f"background: #1b2307; color: {t.mint}; border: 1px solid #7c981a;"),
        ("#Tab", "background: #111211; border: 1px solid #3f3c36; border-bottom: 2px solid #3f3c36; border-radius: 0; font-size: 15px; padding: 7px 16px;"),
        ("#Tab:hover", f"color: {t.mint}; background: #171a0d;"),
        ("#Tab:checked", f"background: #1b1c19; color: {t.ivory}; border: 1px solid #5a564c; border-bottom: 2px solid {t.mint};"),
        ("#Segment:focus, #Tab:focus", f"border-color: {t.ivory};"),
        ("#Muted", f"color: {t.muted}; font-size: {t.font_meta}px;"),
        ("#PageTitle, #SectionTitle", f"color: {t.ivory}; font-size: {t.font_title + 3}px; font-weight: bold;"),
        ("#PrimaryButton:focus", f"border-color: {t.ivory};"),
        ("#StatusError", f"color: {t.error};"),
        ("#Warning", f"color: {t.amber};"),
    ]


def _render(rules: list[tuple[str, str]]) -> str:
    """Собрать QSS. Фигурные скобки ставятся здесь, парность гарантирована."""
    return "\n".join(f"{selector} {{ {body} }}" for selector, body in rules) + "\n"


def build_stylesheet(tokens: Tokens = DEEP_SPACE) -> str:
    """QSS для окна. Селекторы по objectName; применять к окну, не к приложению."""
    return _render(_rules(tokens))
