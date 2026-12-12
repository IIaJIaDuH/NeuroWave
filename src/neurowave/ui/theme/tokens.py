"""Токены темы Deep Space и генерация QSS. Без Qt: только строки и числа.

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

    midnight: str = "#0D0E12"   # фон
    panel: str = "#17181F"      # поверхности
    mint: str = "#C1FF52"       # бренд, play, активный пункт
    cyan: str = "#41E8F5"       # графики, звук
    violet: str = "#9B6DE5"     # Franky
    ivory: str = "#F7F7FA"      # основной текст
    muted: str = "#A6A6B5"      # вторичный текст
    amber: str = "#E8B45B"      # предупреждения
    error: str = "#F87171"      # ошибки
    border: str = "#2A2C36"     # разделители
    hover: str = "#23252F"      # hover
    disabled: str = "#717281"   # текст выключенных элементов (отличим от muted)
    radius_card: int = 12
    radius_button: int = 8
    space: tuple[int, ...] = (4, 8, 12, 16, 24, 32)
    font_body: int = 14
    font_meta: int = 12
    font_title: int = 22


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
        ("QMainWindow, QWidget", f"background-color: {t.midnight}; color: {t.ivory}; font-size: {t.font_body}px; font-family: DejaVu Sans;"),
        ("QLabel", "background: transparent;"),
        ("#Topbar", f"background-color: {t.panel}; border-bottom: 1px solid {t.border};"),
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
            f"background-color: {t.panel}; color: {t.ivory}; border: 1px solid {t.border}; "
            f"border-radius: {t.radius_button}px; padding: 6px 12px;",
        ),
        ("QPushButton:hover", f"background-color: {t.hover}; border-color: #505360;"),
        ("QPushButton:pressed", f"background-color: {t.border};"),
        ("QPushButton:checked", f"background-color: {t.hover}; color: {t.mint}; border-color: {t.mint};"),
        ("#PrimaryButton:hover", "background-color: #D2FF87;"),
        ("#PrimaryButton:pressed", "background-color: #A6DB3C;"),
        # Квадратные кнопки-иконки (⚙, транспорт): отступы съели бы глиф.
        ("#IconButton", "padding: 0px;"),
        (
            "#PrimaryButton",
            f"background-color: {t.mint}; color: {t.midnight}; border: none; "
            f"border-radius: {t.radius_button}px; padding: 8px 16px; font-weight: bold;",
        ),
        ("#PrimaryButton:disabled", f"background-color: {t.hover}; color: {t.muted};"),
        ("QPushButton:disabled", f"color: {t.disabled}; border-style: dashed;"),
        ("#NavButton:disabled", f"color: {t.disabled};"),
        # Фокус явный: рамка cyan (DESIGN-SYSTEM). Id-селекторы идут отдельно,
        # потому что их border из базового правила перебил бы общий селектор.
        ("QPushButton:focus, #NavButton:focus, #PrimaryButton:focus", f"border: 2px solid {t.cyan};"),
        (
            "#Hero",
            f"background-color: {t.panel}; border-radius: {t.radius_card}px;",
        ),
        ("#Muted", f"color: {t.muted}; font-size: {t.font_meta}px;"),
        ("#StatusError", f"color: {t.error};"),
        ("#Warning", f"color: {t.amber};"),
    ]


def _render(rules: list[tuple[str, str]]) -> str:
    """Собрать QSS. Фигурные скобки ставятся здесь, парность гарантирована."""
    return "\n".join(f"{selector} {{ {body} }}" for selector, body in rules) + "\n"


def build_stylesheet(tokens: Tokens = DEEP_SPACE) -> str:
    """QSS для окна. Селекторы по objectName; применять к окну, не к приложению."""
    return _render(_rules(tokens))
