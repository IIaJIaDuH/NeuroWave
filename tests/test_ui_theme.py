"""Токены темы и QSS без Qt: контраст WCAG и полнота селекторов."""

from __future__ import annotations

import re

import pytest

from neurowave.ui.theme import DEEP_SPACE, Tokens, build_stylesheet, contrast_ratio

OBJECT_NAMES = (
    "Topbar",
    "Sidebar",
    "NavButton",
    "PlayerBar",
    "PrimaryButton",
    "Hero",
    "Muted",
    "StatusError",
    "Warning",
)

COLOR_FIELDS = (
    "midnight",
    "panel",
    "mint",
    "cyan",
    "violet",
    "ivory",
    "muted",
    "amber",
    "error",
    "border",
    "hover",
    "disabled",
)

# Пары, которые реально используются в интерфейсе (текст на фоне).
AA_PAIRS = [
    ("ivory", "midnight"),
    ("ivory", "panel"),
    ("muted", "midnight"),
    ("muted", "panel"),
    ("midnight", "mint"),  # текст на кнопке play и «Волна»
    ("mint", "panel"),
    ("error", "panel"),
]


def _color(name: str) -> str:
    value = getattr(DEEP_SPACE, name)
    assert isinstance(value, str)
    return value


def test_black_on_white_is_21() -> None:
    assert contrast_ratio("#000000", "#FFFFFF") == pytest.approx(21.0, rel=1e-3)


def test_same_colour_is_one() -> None:
    assert contrast_ratio("#81F2B1", "#81F2B1") == pytest.approx(1.0)


def test_contrast_is_symmetric() -> None:
    assert contrast_ratio("#F2F4F0", "#0B101A") == contrast_ratio("#0B101A", "#F2F4F0")


@pytest.mark.parametrize("bad", ["fff", "#FFF", "#GGGGGG", "81F2B1", ""])
def test_contrast_rejects_bad_hex(bad: str) -> None:
    with pytest.raises(ValueError):
        contrast_ratio(bad, "#000000")


@pytest.mark.parametrize(("fg", "bg"), AA_PAIRS, ids=[f"{f}/{b}" for f, b in AA_PAIRS])
def test_used_pairs_meet_aa(fg: str, bg: str) -> None:
    # Все пары из плана проходят AA, xfail не нужен. Если цвет когда-нибудь
    # перестанет проходить, тест упадёт: цвет менять без решения владельца нельзя.
    assert contrast_ratio(_color(fg), _color(bg)) >= 4.5


def test_tokens_are_hex_colours() -> None:
    for name in COLOR_FIELDS:
        assert re.fullmatch(r"#[0-9A-F]{6}", _color(name)), name


def test_default_is_deep_space() -> None:
    assert DEEP_SPACE == Tokens()
    assert DEEP_SPACE.space == (4, 8, 12, 16, 24, 32)


def test_stylesheet_has_every_object_name() -> None:
    sheet = build_stylesheet()
    for name in OBJECT_NAMES:
        assert f"#{name}" in sheet, name


def test_stylesheet_contains_every_token_colour() -> None:
    # violet в QSS этапа не нужен: это цвет Franky (UI-08), в таблице UI-01 его нет.
    sheet = build_stylesheet().lower()
    for name in COLOR_FIELDS:
        if name == "violet":
            continue
        assert _color(name).lower() in sheet, name


def test_stylesheet_has_focus_and_disabled_states() -> None:
    sheet = build_stylesheet()
    assert ":focus" in sheet
    assert ":disabled" in sheet
    assert ":checked" in sheet
    assert ":hover" in sheet


def test_stylesheet_braces_balance() -> None:
    sheet = build_stylesheet()
    assert sheet.count("{") == sheet.count("}")
    assert sheet.count("{") > 0


def test_stylesheet_uses_custom_tokens() -> None:
    custom = Tokens(mint="#00FF88")
    assert "#00FF88" in build_stylesheet(custom)
    assert "#00FF88" not in build_stylesheet()


def test_disabled_text_is_distinct_but_readable() -> None:
    """Выключенная кнопка отличима от активной и всё ещё читается (UI-02)."""
    sheet = build_stylesheet()
    assert f"QPushButton:disabled {{ color: {DEEP_SPACE.disabled}" in sheet
    assert contrast_ratio(DEEP_SPACE.disabled, DEEP_SPACE.midnight) >= 3.0
    assert contrast_ratio(DEEP_SPACE.ivory, DEEP_SPACE.disabled) >= 2.0
    assert contrast_ratio(DEEP_SPACE.muted, DEEP_SPACE.disabled) >= 1.5


def test_plain_buttons_have_secondary_style() -> None:
    sheet = build_stylesheet()
    assert "QPushButton { " in sheet
    assert "QPushButton:hover" in sheet
