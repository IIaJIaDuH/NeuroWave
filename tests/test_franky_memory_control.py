from __future__ import annotations

import json

import pytest

from neurowave.franky.memory_control import MemoryControl, validate_profile
from neurowave.franky.memory import MemoryStore
from neurowave.franky.taste import Observation, Outcome
from tests.conftest import make_track


@pytest.mark.parametrize("name", ["", "../personal", "/tmp/abc", "a b", "x" * 33])
def test_profile_validation(name):
    with pytest.raises(ValueError):
        validate_profile(name)


def test_controls_persist_only_after_consent(player, tmp_path):
    directory = tmp_path / "franky"
    control = MemoryControl(player, directory)
    assert not control.run("refresh", "personal").active
    assert not directory.exists()
    assert control.run("enable", "personal").active
    assert not directory.exists()
    item = make_track(1, provider="yandex", duration_ms=2000)
    player.play_track(item)
    token = player.memory_poll_token()
    assert token is not None
    player.memory_poll_sample(token, 0, 0)
    player.memory_poll_sample(token, 1000, 1000)
    player.memory_poll_sample(token, 2000, 2000)
    player.backend.finish()
    view = control.run("disable", "personal")
    assert not view.active and not view.draining
    assert view.sessions == 1 and view.completed == 1
    assert view.listened_ms == 2000 and view.artists[0][0] == "artist 1"
    assert control.run("refresh", "guest").sessions == 0


def test_switch_drops_old_poll_token(player, tmp_path):
    control = MemoryControl(player, tmp_path)
    control.run("enable", "one")
    player.play_track(make_track(1, provider="yandex"))
    token = player.memory_poll_token()
    assert token is not None
    control.run("disable", "one")
    control.run("enable", "two")
    player.play_track(make_track(2, provider="yandex"))
    fresh = player.memory_poll_token()
    assert fresh is not None
    player.memory_poll_sample(token, 0, 0)
    player.memory_poll_sample(fresh, 1000, 1000)
    player.memory_poll_sample(fresh, 2000, 2000)
    player.backend.finish()
    view = control.run("disable", "two")
    assert view.listened_ms == 1000


def test_disable_does_not_save_the_unfinished_track(player, tmp_path):
    directory = tmp_path / "franky"
    control = MemoryControl(player, directory)
    control.run("enable", "personal")
    player.play_track(make_track(1, provider="yandex"))
    token = player.memory_poll_token()
    assert token is not None
    player.memory_poll_sample(token, 0, 0)
    player.memory_poll_sample(token, 1000, 1000)
    view = control.run("disable", "personal")
    assert not view.active and not view.draining and view.sessions == 0
    assert not directory.exists()


def test_export_and_clear_only_when_inactive(player, tmp_path):
    store = MemoryStore(tmp_path / "personal.db", enabled=True)
    store.record(Observation("session", make_track(1, provider="yandex"), 150_000, Outcome.FINISHED))
    control = MemoryControl(player, tmp_path)
    dest = tmp_path / "export.json"
    control.run("enable", "personal")
    control.run("clear", "personal")
    control.run("export", "personal", dest)
    assert not dest.exists()
    assert store.observations()
    control.run("disable", "personal")
    control.run("export", "personal", dest)
    assert dest.stat().st_mode & 0o777 == 0o600
    assert json.loads(dest.read_text())[0]["session_id"] == "session"
    original = dest.read_bytes()
    control.run("export", "personal", dest)
    assert dest.read_bytes() == original
    assert control.run("clear", "personal").sessions == 0
    assert dest.read_bytes() == original

def test_unsupported_backend_cannot_enable(player, tmp_path):
    control = MemoryControl(player, tmp_path, recording_supported=False)
    assert not control.run("enable", "personal").active
    assert player.memory_recorder() is None


def test_broken_memory_is_not_reported_as_empty(player, tmp_path):
    path = tmp_path / "personal.db"
    path.write_bytes(b"not a database")
    path.chmod(0o600)
    view = MemoryControl(player, tmp_path).run("refresh", "personal")
    assert not view.read_ok
    assert "Не удалось" in view.message

def test_viewmodel_memory_gateway_disables_recording_on_null_backend(player, tmp_path):
    from neurowave.ui.viewmodel import PlayerViewModel

    vm = PlayerViewModel(player)
    try:
        control = vm.memory_control(tmp_path / "franky")
        assert control is not None and not control.recording_supported
        assert not control.run("enable", "personal").active
        assert not (tmp_path / "franky").exists()
    finally:
        vm.close()
