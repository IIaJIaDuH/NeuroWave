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

    midnight: str = "#0B0B0D"   # фон
    panel: str = "#1C1D20"      # поверхности
    mint: str = "#C4F735"       # бренд, play, активный пункт
    cyan: str = "#57DEEF"       # графики, звук
    violet: str = "#A26AFF"     # Franky
    ivory: str = "#F5F1E7"      # основной текст
    muted: str = "#ABB0AC"      # вторичный текст
    amber: str = "#E8B45B"      # предупреждения
    error: str = "#F87171"      # ошибки
    border: str = "#303534"     # разделители
    hover: str = "#282D2E"      # hover
    disabled: str = "#7C8381"   # текст выключенных элементов (отличим от muted)
    black: str = "#060708"
    steel: str = "#47494A"
    rim: str = "#86857F"
    lamp: str = "#EBCE97"
    mono: str = "DejaVu Sans Mono"
    key_edge: str = "#98B41A"
    key_face: str = "#0C0D09"
    key_highlight: str = "#363D08"
    glow: int = 65
    radius_card: int = 4
    radius_button: int = 3
    space: tuple[int, ...] = (4, 8, 12, 16, 24, 32)
    font_body: int = 14
    font_meta: int = 12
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
        ("#Counter", f"background: {t.black}; border: 1px solid {t.steel}; border-radius: 4px; color: {t.mint}; padding: 6px 10px; font: bold 12px '{t.mono}';"),
        ("#Legend", f"color: {t.muted}; font: bold 11px '{t.mono}'; letter-spacing: 1.4px;"),
        ("QMainWindow, QWidget", f"background-color: {t.midnight}; color: {t.ivory}; font-size: {t.font_body}px; font-family: \"DejaVu Sans\";"),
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
            f"background: qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #52504b,stop:0.12 #302f2d,stop:0.85 #191919,stop:1 #272623); "
            f"color: {t.ivory}; border: 1px solid #45423e; border-top-color: #716c62; "
            f"border-bottom: 2px solid #090B0C; border-radius: {t.radius_button}px; "
            "font-size: 13px; font-weight: 600; padding: 7px 12px;",
        ),
        ("QPushButton:hover", "background: #373D3D; border-color: #69716E;"),
        ("QPushButton:pressed", f"background: {t.midnight}; border-color: {t.border}; padding: 8px 12px 6px;"),
        ("QPushButton:checked", f"background: {t.midnight}; color: {t.mint}; border-color: {t.border}; border-bottom: 2px solid {t.mint};"),
        ("#PrimaryButton:hover", "background: #D2FF87; border-color: #D2FF87;"),
        ("#PrimaryButton:pressed", "background: #A6DB3C; border-color: #A6DB3C; padding: 9px 16px 7px;"),
        # Квадратные кнопки-иконки (⚙, транспорт): отступы съели бы глиф.
        ("#IconButton", "padding: 0px;"),
        (
            "#PrimaryButton",
            f"background: {t.mint}; color: {t.midnight}; border: 1px solid {t.mint}; border-bottom: 2px solid #6F962C; "
            f"border-radius: {t.radius_button}px; padding: 8px 16px; font-weight: bold;",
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
        ("#Muted", f"color: {t.muted}; font-size: {t.font_meta}px;"),
        ("#PageTitle, #SectionTitle", f"color: {t.ivory}; font-size: {t.font_title + 5}px; "
         "font-weight: 800; letter-spacing: -1px;"),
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
