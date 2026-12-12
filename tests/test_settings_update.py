"""UI-09a B1: изменение настроек через ядро и view-model, строгая запись (гейты 1, 2, 5). Без Qt."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from neurowave.audio import NullBackend
from neurowave.config import UPDATABLE_SETTINGS, ConfigStore, Paths, Settings
from neurowave.dispatcher import CommandDispatcher
from neurowave.errors import ConfigError
from neurowave.player import PlayerService
from neurowave.ui.data.settings_model import EDITABLE
from neurowave.ui.viewmodel import PlayerViewModel
from tests.conftest import FakeAdapter


def _player(settings: Settings | None = None) -> PlayerService:
    backend = NullBackend()
    backend.is_running = True
    return PlayerService(adapter=FakeAdapter(), backend=backend, settings=settings or Settings(), prefetch=False)


def _store(home: Path) -> ConfigStore:
    return ConfigStore(Paths.resolve({"NEUROWAVE_HOME": str(home)}))


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# --- ядро ---------------------------------------------------------------------
def test_core_editable_set_matches_ui_model() -> None:
    assert UPDATABLE_SETTINGS == EDITABLE


def test_update_settings_applies_valid_changes() -> None:
    player = _player()
    result = player.update_settings({"reduced_motion": True, "cache_quota_gb": 5, "local_music_dir": "  /music "})
    assert result is player.settings
    assert player.settings.reduced_motion is True
    assert player.settings.cache_quota_gb == 5.0
    assert player.settings.local_music_dir == "/music"


@pytest.mark.parametrize(
    "changes",
    [
        {"volume": 10},  # не редактируется со страницы
        {"nonsense": 1},
        {"cache_quota_gb": -1},
        {"cache_ttl_days": -3},
        {"cache_quota_gb": "много"},
        {"cache_ttl_days": 1.5e400},
        {"reduced_motion": "возможно"},
    ],
)
def test_update_settings_rejects_without_partial_apply(changes: dict[str, Any]) -> None:
    player = _player()
    before = player.settings.to_dict()
    with pytest.raises(ConfigError):
        player.update_settings({"reduced_motion": True, **changes})
    assert player.settings.to_dict() == before  # даже допустимая часть не применена


# --- view-model -----------------------------------------------------------------
def test_viewmodel_update_settings_reports_command_done_with_id() -> None:
    player = _player()
    model = PlayerViewModel(player, dispatcher=CommandDispatcher())
    try:
        command_id = model.update_settings({"autoplay_wave_feedback": False})
        assert isinstance(command_id, int)
        assert model.dispatcher.wait_idle(3)
        done = [e for e in model.drain() if e.name == "command_done" and e.payload["command_id"] == command_id]
        assert len(done) == 1 and done[0].payload["command"] == "settings"
        assert player.settings.autoplay_wave_feedback is False
    finally:
        model.close()


def test_viewmodel_update_settings_error_has_command_id_and_safe_text() -> None:
    player = _player()
    model = PlayerViewModel(player, dispatcher=CommandDispatcher())
    try:
        command_id = model.update_settings({"cache_quota_gb": -2})
        assert model.dispatcher.wait_idle(3)
        events = model.drain()
        errors = [e for e in events if e.name == "command_error" and e.payload["command_id"] == command_id]
        assert len(errors) == 1
        assert "сохранить настройку" in errors[0].payload["message"]
        assert not any(e.name == "command_done" and e.payload.get("command_id") == command_id for e in events)
        assert player.settings.cache_quota_gb == 2.0
    finally:
        model.close()


def test_viewmodel_settings_snapshot_is_a_copy() -> None:
    player = _player()
    model = PlayerViewModel(player, dispatcher=CommandDispatcher())
    try:
        snap = model.settings_snapshot()
        snap.reduced_motion = True
        assert player.settings.reduced_motion is False
    finally:
        model.close()


# --- гейт 5: повреждённый config.json -------------------------------------------
def _settings_with_change(**changes: Any) -> tuple[Settings, dict[str, Any]]:
    settings = Settings()
    baseline = settings.to_dict()
    for key, value in changes.items():
        setattr(settings, key, value)
    return settings, baseline


@pytest.mark.parametrize("raw", ["{не json", "", "[1, 2]", "42"])
def test_strict_save_refuses_unreadable_file_and_keeps_it(tmp_path, raw: str) -> None:
    store = _store(tmp_path)
    store._paths.ensure()
    file = store._paths.settings_file
    file.write_text(raw, encoding="utf-8")
    before = _sha(file)
    settings, baseline = _settings_with_change(reduced_motion=True)
    with pytest.raises(ConfigError) as info:
        store.save_changes(settings, baseline, strict=True)
    assert _sha(file) == before
    assert "не будет перезаписан" in str(info.value)
    assert str(tmp_path) not in str(info.value)
    assert "не json" not in str(info.value)


def test_default_save_keeps_broken_file(tmp_path) -> None:
    """D-02: без явного strict=False битый файл не заменяется (как и в окне)."""
    store = _store(tmp_path)
    store._paths.ensure()
    store._paths.settings_file.write_text("{не json", encoding="utf-8")
    before = _sha(store._paths.settings_file)
    settings, baseline = _settings_with_change(reduced_motion=True)
    with pytest.raises(ConfigError):
        store.save_changes(settings, baseline)
    assert _sha(store._paths.settings_file) == before


def test_strict_save_writes_changes_over_readable_file(tmp_path) -> None:
    store = _store(tmp_path)
    store._paths.ensure()
    store._paths.settings_file.write_text(json.dumps({"provider": "local", "volume": 50}), encoding="utf-8")
    settings, baseline = _settings_with_change(cache_ttl_days=3)
    store.save_changes(settings, baseline, strict=True)
    data = json.loads(store._paths.settings_file.read_text(encoding="utf-8"))
    assert data["cache_ttl_days"] == 3
    assert data["provider"] == "local" and data["volume"] == 50  # чужие поля не откатились


def test_strict_save_without_file_creates_it(tmp_path) -> None:
    store = _store(tmp_path)
    settings, baseline = _settings_with_change(reduced_motion=True)
    store.save_changes(settings, baseline, strict=True)
    assert json.loads(store._paths.settings_file.read_text(encoding="utf-8"))["reduced_motion"] is True


def test_strict_save_without_changes_does_not_touch_broken_file(tmp_path) -> None:
    store = _store(tmp_path)
    store._paths.ensure()
    store._paths.settings_file.write_text("{не json", encoding="utf-8")
    settings = Settings()
    assert store.save_changes(settings, settings.to_dict(), strict=True) == settings.to_dict()


# --- A2: верхние границы квоты и срока, неизвестные ключи -------------------------
@pytest.mark.parametrize(
    ("changes", "expected_word"),
    [({"cache_quota_gb": 1024.0}, None), ({"cache_ttl_days": 3650}, None)],
)
def test_upper_bound_accepted(changes: dict[str, Any], expected_word: str | None) -> None:
    from neurowave.config import checked_update

    candidate = checked_update(Settings(), changes)
    assert candidate.cache_quota_gb <= 1024.0
    assert candidate.cache_ttl_days <= 3650


@pytest.mark.parametrize(
    ("changes", "word"),
    [
        ({"cache_quota_gb": 1025.0}, "гигабайт"),
        ({"cache_ttl_days": 3651}, "дней"),
        ({"cache_quota_gb": 1e300}, "гигабайт"),
        ({"cache_ttl_days": "5000"}, "дней"),  # числовая строка тоже не приводится молча
    ],
)
def test_above_upper_bound_rejected_with_russian_text(changes: dict[str, Any], word: str) -> None:
    from neurowave.config import checked_update

    with pytest.raises(ConfigError) as info:
        checked_update(Settings(), changes)
    assert word in str(info.value)
    assert "Traceback" not in str(info.value)


def test_file_value_above_bound_loads_as_bound(tmp_path) -> None:
    store = _store(tmp_path)
    store._paths.ensure()
    store._paths.settings_file.write_text(
        json.dumps({"cache_quota_gb": 5000, "cache_ttl_days": 10**12}), encoding="utf-8"
    )
    settings = store.load()
    assert settings.cache_quota_gb == 1024.0
    assert settings.cache_ttl_days == 3650


def test_unknown_key_survives_strict_save(tmp_path) -> None:
    store = _store(tmp_path)
    store._paths.ensure()
    store._paths.settings_file.write_text(
        json.dumps({"volume": 50, "future_option": 1, "nested_note": {"a": [1, 2]}}), encoding="utf-8"
    )
    settings, baseline = _settings_with_change(reduced_motion=True)
    store.save_changes(settings, baseline, strict=True)
    data = json.loads(store._paths.settings_file.read_text(encoding="utf-8"))
    assert data["future_option"] == 1
    assert data["nested_note"] == {"a": [1, 2]}
    assert data["reduced_motion"] is True


def test_unknown_key_survives_plain_save(tmp_path) -> None:
    store = _store(tmp_path)
    store._paths.ensure()
    store._paths.settings_file.write_text(json.dumps({"future_option": "x"}), encoding="utf-8")
    store.save(Settings(volume=33))
    data = json.loads(store._paths.settings_file.read_text(encoding="utf-8"))
    assert data["future_option"] == "x"
    assert data["volume"] == 33
