"""Мелочи из ревью (A-8, WO-15): версия, ключи треков, очередь, next_track."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

import neurowave
from neurowave.audio import NullBackend
from neurowave.audio.dsp_profiles import DspMode
from neurowave.config import Settings
from neurowave.domain import Track
from neurowave.errors import CacheError
from neurowave.player import PlayerService
from neurowave.queue import Queue
from tests.conftest import FakeAdapter, make_track


# --- версия: один источник правды ------------------------------------------
def test_version_comes_from_package_metadata():
    from importlib.metadata import version

    assert neurowave.__version__ == version("neurowave")


def test_user_agent_uses_package_version():
    from neurowave.soundcloud import client as soundcloud_client
    from neurowave.spotify import client as spotify_client

    expected = f"NeuroWave/{neurowave.__version__}"
    assert neurowave.USER_AGENT.startswith(expected)
    assert soundcloud_client.USER_AGENT == neurowave.USER_AGENT
    assert spotify_client.USER_AGENT == neurowave.USER_AGENT


def test_cache_download_sends_package_user_agent(tmp_path, monkeypatch):
    from neurowave.storage import cache as cache_module

    seen: dict[str, str] = {}

    def fake_urlopen(request, timeout=None):
        seen.update(request.headers)
        raise OSError("сеть не нужна")

    monkeypatch.setattr(cache_module.urllib.request, "urlopen", fake_urlopen)
    cache = cache_module.MediaCache(tmp_path, quota_bytes=1_000_000)
    with pytest.raises((OSError, CacheError)):
        cache_module.download_to_cache(cache, "k", "https://audio.test/a.mp3")
    assert seen.get("User-agent") == neurowave.USER_AGENT


# --- Track.split_key ---------------------------------------------------------
@pytest.mark.parametrize(
    ("key", "expected"),
    [
        ("yandex:123", ("yandex", "123")),
        ("yandex:123:456", ("yandex", "123:456")),  # trackId:albumId
        ("123:456", (None, "123:456")),  # голый id Яндекса — не провайдер «123»
        ("local:/music/a:b.flac", ("local", "/music/a:b.flac")),
        ("/music/a:b.flac", (None, "/music/a:b.flac")),
        ("plain", (None, "plain")),
        (":123", (None, ":123")),
    ],
)
def test_split_key_only_treats_provider_names_as_prefix(key, expected):
    assert Track.split_key(key) == expected


def test_split_key_round_trips_track_key():
    track = make_track(1, id="123:456", provider="yandex")
    assert Track.split_key(track.key) == ("yandex", "123:456")


# --- Queue.insert_next -------------------------------------------------------
def test_insert_next_into_empty_queue_makes_track_current():
    queue = Queue()
    queue.insert_next(make_track(1))
    assert queue.current is not None and queue.current.id == "1"


def test_insert_next_after_current():
    queue = Queue()
    queue.add(make_track(1))
    queue.add(make_track(3))
    assert queue.insert_next(make_track(2)) == 1
    assert queue.current.id == "1"
    assert [t.id for t in queue.items] == ["1", "2", "3"]


# --- next_track возвращает фактически играющий трек ------------------------
def _player(adapter: FakeAdapter) -> PlayerService:
    return PlayerService(
        adapter=adapter,
        backend=NullBackend(),
        settings=Settings(volume=50),
        prefetch=False,
    )


def test_next_track_returns_track_that_actually_plays():
    adapter = FakeAdapter([make_track(i) for i in (1, 2, 3)])
    adapter.fail_ids = {"2"}
    player = _player(adapter)
    try:
        player.play_tracks(adapter.tracks)
        track = player.next_track()
        assert track is not None
        assert track.id == "3"  # «2» не разрешился, играет «3»
        assert player.current_track.id == "3"
    finally:
        player.close()


def test_next_track_returns_none_when_nothing_could_start():
    adapter = FakeAdapter([make_track(i) for i in (1, 2)])
    adapter.fail_ids = {"2"}
    player = _player(adapter)
    try:
        player.play_tracks(adapter.tracks)
        assert player.next_track() is None
    finally:
        player.close()


# --- DspMode в _handle_key ---------------------------------------------------
def test_handle_key_toggles_by_dsp_mode_enum():
    from neurowave.cli import _handle_key

    requested: list[str] = []
    status = SimpleNamespace(mode=DspMode.ENHANCED, name="x")
    player = SimpleNamespace(
        dsp=SimpleNamespace(status=status),
        set_dsp_mode=lambda mode: requested.append(mode) or SimpleNamespace(mode=DspMode.PURE, name="x"),
    )
    assert _handle_key(player, "e") is True
    assert requested == ["pure"]


def test_viewmodel_toggle_pure_uses_dsp_mode_enum():
    from neurowave.ui.viewmodel import PlayerViewModel

    requested: list[str] = []
    vm = PlayerViewModel.__new__(PlayerViewModel)
    vm.player = SimpleNamespace(dsp=SimpleNamespace(status=SimpleNamespace(mode=DspMode.ENHANCED)))
    vm.set_mode = requested.append
    vm.toggle_pure()
    vm.player.dsp.status.mode = DspMode.PURE
    vm.toggle_pure()
    assert requested == ["pure", "enhanced"]
