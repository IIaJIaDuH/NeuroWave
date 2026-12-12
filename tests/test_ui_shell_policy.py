"""Политика оболочки: закрытие в трей, подпись трея, метка кнопки, скрытие управления. Без Qt."""

from __future__ import annotations

import itertools

import pytest

from neurowave.ui.data.shell_policy import IdleHider, close_action, play_label, tray_tooltip
from neurowave.ui.viewmodel import UiState


@pytest.mark.parametrize(
    ("close_to_tray", "tray_available", "quitting"),
    list(itertools.product([False, True], repeat=3)),
)
def test_close_action_hides_only_when_all_conditions_hold(
    close_to_tray: bool, tray_available: bool, quitting: bool
) -> None:
    expected = "hide" if (close_to_tray and tray_available and not quitting) else "quit"
    assert close_action(close_to_tray, tray_available, quitting) == expected


def test_close_action_without_tray_always_quits() -> None:
    assert close_action(True, False, False) == "quit"


def test_close_action_default_setting_quits() -> None:
    assert close_action(False, True, False) == "quit"


def test_close_action_quitting_overrides_tray() -> None:
    assert close_action(True, True, True) == "quit"


def test_tooltip_without_track_is_app_title() -> None:
    assert tray_tooltip(UiState()) == "NeuroWave"


def test_tooltip_without_track_uses_custom_app_title() -> None:
    assert tray_tooltip(UiState(), app_title="Тест") == "Тест"


def test_tooltip_with_track_has_artist_and_title() -> None:
    state = UiState(title="Песня", subtitle="Артист — Альбом", is_playing=True)
    assert tray_tooltip(state) == "NeuroWave — Артист — Альбом — Песня"


def test_tooltip_with_title_only_skips_empty_part() -> None:
    assert tray_tooltip(UiState(title="Песня")) == "NeuroWave — Песня"


def test_tooltip_collapses_line_breaks_and_spaces() -> None:
    state = UiState(title="Строка\nвторая\t\tтретья", subtitle="")
    assert tray_tooltip(state) == "NeuroWave — Строка вторая третья"


def test_tooltip_long_title_is_cut_with_ellipsis() -> None:
    state = UiState(title="А" * 300)
    result = tray_tooltip(state)
    assert len(result) == 120
    assert result.endswith("…")


def test_tooltip_exact_limit_is_not_cut() -> None:
    title = "Б" * (120 - len("NeuroWave — "))
    result = tray_tooltip(UiState(title=title))
    assert len(result) == 120
    assert not result.endswith("…")


def test_tooltip_cut_does_not_leave_trailing_space_before_ellipsis() -> None:
    state = UiState(title="слово " * 40)
    result = tray_tooltip(state, limit=20)
    assert len(result) <= 20
    assert result.endswith("…")
    assert not result[:-1].endswith(" ")


def test_tooltip_unicode_is_counted_by_characters() -> None:
    state = UiState(title="😀" * 50)
    result = tray_tooltip(state, limit=30)
    assert len(result) == 30
    assert result.endswith("…")


def test_tooltip_tiny_limit_keeps_only_ellipsis() -> None:
    result = tray_tooltip(UiState(title="Длинное название"), limit=1)
    assert result == "…"


def test_tooltip_rejects_non_positive_limit() -> None:
    with pytest.raises(ValueError):
        tray_tooltip(UiState(), limit=0)


def test_play_label_while_playing_is_pause() -> None:
    assert play_label(UiState(is_playing=True)) == "Пауза"


@pytest.mark.parametrize("status", ["idle", "paused", "loading", "error"])
def test_play_label_otherwise_is_play(status: str) -> None:
    assert play_label(UiState(status=status, is_playing=False)) == "Играть"


def test_idle_hider_is_visible_before_any_activity() -> None:
    assert IdleHider().visible(10_000) is True


def test_idle_hider_default_delay_is_three_seconds() -> None:
    hider = IdleHider()
    assert hider.delay_ms == 3000
    hider.poke(0)
    assert hider.visible(2999) is True
    assert hider.visible(3000) is False


def test_idle_hider_poke_restarts_the_timer() -> None:
    hider = IdleHider(delay_ms=500)
    hider.poke(0)
    assert hider.visible(400) is True
    hider.poke(400)
    assert hider.visible(850) is True
    assert hider.visible(900) is False


def test_idle_hider_hides_and_stays_hidden_until_poke() -> None:
    hider = IdleHider(delay_ms=100)
    hider.poke(0)
    assert hider.visible(1_000) is False
    assert hider.visible(5_000) is False
    hider.poke(5_000)
    assert hider.visible(5_050) is True


def test_idle_hider_rejects_negative_delay() -> None:
    with pytest.raises(ValueError):
        IdleHider(delay_ms=-1)


def test_track_titled_like_the_app_is_still_shown() -> None:
    """Трек с названием «NeuroWave» — это трек, а не «нет трека»."""
    from neurowave.domain import Track
    from neurowave.ui.viewmodel import UiState

    track = Track(id="1", title="NeuroWave")
    state = UiState(title="NeuroWave", subtitle="", track=track)
    assert tray_tooltip(state) == "NeuroWave — NeuroWave"
