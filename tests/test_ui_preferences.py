"""Состояние окна: чтение, запись, защита битого файла, геометрия. Без Qt."""

from __future__ import annotations

import json
import logging
import stat
from pathlib import Path

import pytest

from neurowave.config import Paths
from neurowave.ui.state import (
    UiPreferences,
    clamp_geometry,
    default_path,
    load_preferences,
    save_preferences,
)
from neurowave.ui.state import preferences as prefs_module

LOGGER = "neurowave.ui.state.preferences"
ONE_SCREEN = [(0, 0, 1920, 1080)]


def _state_file(tmp_path: Path) -> Path:
    return tmp_path / "ui-state.json"


def test_round_trip_keeps_values(tmp_path: Path) -> None:
    path = _state_file(tmp_path)
    original = UiPreferences(
        width=1280,
        height=800,
        x=100,
        y=50,
        maximized=True,
        section="soundlab",
        sidebar_collapsed=False,
    )
    save_preferences(original, path)
    assert load_preferences(path) == original


def test_default_values_round_trip(tmp_path: Path) -> None:
    path = _state_file(tmp_path)
    save_preferences(UiPreferences(), path)
    assert load_preferences(path) == UiPreferences()


def test_missing_file_gives_defaults_and_is_not_created(tmp_path: Path) -> None:
    path = _state_file(tmp_path)
    assert load_preferences(path) == UiPreferences()
    assert not path.exists()


def test_unknown_keys_survive_save(tmp_path: Path) -> None:
    path = _state_file(tmp_path)
    path.write_text(
        json.dumps({"future_key": {"nested": [1, 2]}, "width": 1000, "another": "x"}),
        encoding="utf-8",
    )
    save_preferences(UiPreferences(width=1200), path)
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert raw["future_key"] == {"nested": [1, 2]}
    assert raw["another"] == "x"
    assert raw["width"] == 1200


def test_broken_json_gives_defaults_and_bytes_unchanged(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    path = _state_file(tmp_path)
    broken = b'{"width": 1000, "height": ' + b"\xff\xfe not json"
    path.write_bytes(broken)
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        loaded = load_preferences(path)
    assert loaded == UiPreferences()
    assert path.read_bytes() == broken
    assert caplog.records, "предупреждение должно попасть в журнал"
    # В журнал не попадает содержимое файла.
    assert all("not json" not in record.getMessage() for record in caplog.records)


def test_non_object_json_gives_defaults_and_bytes_unchanged(tmp_path: Path) -> None:
    path = _state_file(tmp_path)
    content = b'[1, 2, "three"]'
    path.write_bytes(content)
    assert load_preferences(path) == UiPreferences()
    assert path.read_bytes() == content


def test_save_replaces_broken_file(tmp_path: Path) -> None:
    # Явная запись при закрытии окна заменяет битый файл. Чтение этого не делает.
    path = _state_file(tmp_path)
    path.write_bytes(b"{broken")
    save_preferences(UiPreferences(width=1111), path)
    assert load_preferences(path).width == 1111


def test_wrong_type_resets_only_that_field(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    path = _state_file(tmp_path)
    path.write_text(
        json.dumps({"width": "huge", "height": 700, "maximized": "yes", "section": "wave"}),
        encoding="utf-8",
    )
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        loaded = load_preferences(path)
    assert loaded.width == UiPreferences().width
    assert loaded.maximized is False
    assert loaded.height == 700
    assert loaded.section == "wave"
    assert any("width" in record.getMessage() for record in caplog.records)


def test_bool_is_not_accepted_as_int(tmp_path: Path) -> None:
    path = _state_file(tmp_path)
    path.write_text(json.dumps({"width": True, "x": False}), encoding="utf-8")
    loaded = load_preferences(path)
    assert loaded.width == UiPreferences().width
    assert loaded.x is None


def test_null_is_valid_for_optional_fields(tmp_path: Path) -> None:
    path = _state_file(tmp_path)
    path.write_text(json.dumps({"x": None, "sidebar_collapsed": None}), encoding="utf-8")
    loaded = load_preferences(path)
    assert loaded.x is None
    assert loaded.sidebar_collapsed is None


def test_every_field_has_a_type_check() -> None:
    from dataclasses import fields

    assert set(prefs_module._CHECKS) == {f.name for f in fields(UiPreferences)}


def test_saved_file_has_owner_only_permissions(tmp_path: Path) -> None:
    path = _state_file(tmp_path)
    save_preferences(UiPreferences(), path)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_default_path_follows_neurowave_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "home"
    monkeypatch.setenv("NEUROWAVE_HOME", str(home))
    assert default_path() == home / "state" / "ui-state.json"

    save_preferences(UiPreferences(section="soundlab"))
    assert (home / "state" / "ui-state.json").exists()
    assert load_preferences().section == "soundlab"


def test_default_path_falls_back_to_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data = tmp_path / "data"
    fake = Paths(tmp_path / "config", data, tmp_path / "cache", None)
    monkeypatch.setattr(Paths, "resolve", staticmethod(lambda env=None: fake))
    assert default_path() == data / "ui-state.json"


def test_clamp_raises_small_size_to_minimum() -> None:
    result = clamp_geometry(UiPreferences(width=400, height=300), ONE_SCREEN)
    assert (result.width, result.height) == (900, 600)


def test_clamp_hides_position_when_monitor_is_gone() -> None:
    prefs = UiPreferences(width=1000, height=700, x=2000, y=100)
    result = clamp_geometry(prefs, ONE_SCREEN)
    assert result.x is None
    assert result.y is None


def test_clamp_keeps_position_on_second_monitor() -> None:
    screens = [(0, 0, 1920, 1080), (1920, 0, 1920, 1080)]
    prefs = UiPreferences(width=1000, height=700, x=2000, y=100)
    result = clamp_geometry(prefs, screens)
    assert (result.x, result.y) == (2000, 100)


def test_clamp_shrinks_huge_size_to_screen() -> None:
    result = clamp_geometry(UiPreferences(width=5000, height=3000), ONE_SCREEN)
    assert (result.width, result.height) == (1920, 1080)


def test_clamp_uses_largest_screen_for_size_limit() -> None:
    screens = [(0, 0, 1280, 720), (0, 0, 2560, 1440)]
    result = clamp_geometry(UiPreferences(width=2000, height=1300), screens)
    assert (result.width, result.height) == (2000, 1300)


def test_clamp_with_no_screens_only_applies_minimum() -> None:
    prefs = UiPreferences(width=400, height=300, x=10, y=20)
    result = clamp_geometry(prefs, [])
    assert (result.width, result.height) == (900, 600)
    assert (result.x, result.y) == (10, 20)


def test_clamp_returns_copy_and_keeps_other_fields() -> None:
    prefs = UiPreferences(width=400, section="soundlab", maximized=True)
    result = clamp_geometry(prefs, ONE_SCREEN)
    assert result is not prefs
    assert prefs.width == 400
    assert result.section == "soundlab"
    assert result.maximized is True


# --- UI-05 (Часть A): трей, мини-плеер, Now Playing ----------------------


def test_new_fields_round_trip(tmp_path: Path) -> None:
    path = _state_file(tmp_path)
    original = UiPreferences(
        close_to_tray=True,
        mini_x=-120,
        mini_y=40,
        mini_pinned=True,
        nowplaying_mode="album",
    )
    save_preferences(original, path)
    assert load_preferences(path) == original


def test_new_fields_have_safe_defaults() -> None:
    prefs = UiPreferences()
    assert prefs.close_to_tray is False
    assert prefs.mini_x is None
    assert prefs.mini_y is None
    assert prefs.mini_pinned is False
    assert prefs.nowplaying_mode == "minimal"


@pytest.mark.parametrize("mode", ["minimal", "album", "spectrum", "franky"])
def test_known_nowplaying_modes_are_accepted(tmp_path: Path, mode: str) -> None:
    path = _state_file(tmp_path)
    path.write_text(json.dumps({"nowplaying_mode": mode}), encoding="utf-8")
    assert load_preferences(path).nowplaying_mode == mode


@pytest.mark.parametrize("value", ["karaoke", "", "ALBUM", 3, None, ["album"]])
def test_foreign_nowplaying_mode_falls_back_to_minimal(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, value: object
) -> None:
    path = _state_file(tmp_path)
    path.write_text(json.dumps({"nowplaying_mode": value, "width": 1000}), encoding="utf-8")
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        loaded = load_preferences(path)
    assert loaded.nowplaying_mode == "minimal"
    assert loaded.width == 1000
    assert any("nowplaying_mode" in record.getMessage() for record in caplog.records)


def test_new_fields_wrong_type_reset_only_that_field(tmp_path: Path) -> None:
    path = _state_file(tmp_path)
    path.write_text(
        json.dumps(
            {
                "close_to_tray": "yes",
                "mini_x": True,
                "mini_y": 1.5,
                "mini_pinned": 1,
                "height": 700,
            }
        ),
        encoding="utf-8",
    )
    loaded = load_preferences(path)
    assert loaded.close_to_tray is False
    assert loaded.mini_x is None
    assert loaded.mini_y is None
    assert loaded.mini_pinned is False
    assert loaded.height == 700


def test_new_optional_fields_accept_null(tmp_path: Path) -> None:
    path = _state_file(tmp_path)
    path.write_text(json.dumps({"mini_x": None, "mini_y": 30}), encoding="utf-8")
    loaded = load_preferences(path)
    assert loaded.mini_x is None
    assert loaded.mini_y == 30


def test_reading_new_fields_never_rewrites_file(tmp_path: Path) -> None:
    path = _state_file(tmp_path)
    content = json.dumps(
        {"close_to_tray": "bad", "nowplaying_mode": "karaoke", "future": [1]}
    ).encode("utf-8")
    path.write_bytes(content)
    load_preferences(path)
    assert path.read_bytes() == content


def test_save_keeps_unknown_keys_next_to_new_fields(tmp_path: Path) -> None:
    path = _state_file(tmp_path)
    path.write_text(json.dumps({"future_key": "keep", "mini_pinned": False}), encoding="utf-8")
    save_preferences(UiPreferences(mini_pinned=True, close_to_tray=True), path)
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert raw["future_key"] == "keep"
    assert raw["mini_pinned"] is True
    assert raw["close_to_tray"] is True
    assert raw["nowplaying_mode"] == "minimal"


def test_unknown_band_count_falls_back(tmp_path: Path) -> None:
    path = tmp_path / "ui-state.json"
    for value in (48, 0, True, "64"):
        path.write_text(json.dumps({"soundlab_bands": value, "soundlab_analyzer": True}), encoding="utf-8")
        loaded = load_preferences(path)
        assert loaded.soundlab_bands == 32 and loaded.soundlab_analyzer
