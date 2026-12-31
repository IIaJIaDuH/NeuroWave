"""WO-12b: типизированные события плеера при неизменном контракте слушателя."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from neurowave.audio import NullBackend
from neurowave.audio.dsp_controller import DspStatus
from neurowave.config import Settings
from neurowave.domain import Quality
from neurowave.player import PlayerService
from tests.conftest import make_track

EXPECTED_PAYLOAD_KEYS = {
    "paused": ("track",),
    "resumed": ("track",),
    "volume": ("volume", "requested"),
    "volume_limited": ("requested", "applied", "limit"),
    "stopped": ("track",),
    "output": ("output",),
    "output_lost": (),
    "track": ("track", "quality", "from_cache"),
    "cache_hit": ("track",),
    "wave_refill_failed": ("error",),
    "wave_extended": ("count",),
    "error": ("error", "kind"),
    "failed": ("error", "kind"),
    "finished": ("track",),
    "prefetched": ("track",),
    "dsp_applied": ("status",),
    "dsp_failed": ("status",),
}

PLAYER_SOURCE = Path(__file__).resolve().parents[1] / "src" / "neurowave" / "player.py"


def _player(adapter, listener) -> PlayerService:
    return PlayerService(
        adapter=adapter,
        backend=NullBackend(),
        settings=Settings(volume=55),
        listener=listener,
        prefetch=False,
    )


# --- совместимость: проходят и на старом коде -----------------------------
def test_listener_receives_plain_str(adapter):
    seen: list[tuple[type, dict]] = []
    player = _player(adapter, lambda name, payload: seen.append((type(name), payload)))
    try:
        player.play_tracks([make_track(1), make_track(2)])
        player.toggle_pause()
        player.toggle_pause()
        player.set_volume(40)
        player.stop()
    finally:
        player.close()
    assert seen
    assert all(kind is str for kind, _ in seen)
    assert all(type(payload) is dict for _, payload in seen)


def test_dsp_events_pass_through_with_same_payload(adapter):
    events: list[tuple[str, dict]] = []
    player = _player(adapter, lambda name, payload: events.append((name, payload)))
    try:
        status = DspStatus()
        player.dsp._notify("dsp_applied", status)
        player.dsp._notify("dsp_failed", status)
    finally:
        player.close()
    assert events == [
        ("dsp_applied", {"status": status.to_dict()}),
        ("dsp_failed", {"status": status.to_dict()}),
    ]
    assert all(type(name) is str for name, _ in events)


def test_player_event_sequence_and_payload_keys(adapter):
    events: list[tuple[str, dict]] = []
    player = _player(adapter, lambda name, payload: events.append((name, payload)))
    try:
        player.play_tracks([make_track(1)])
        player.toggle_pause()
        player.stop()
    finally:
        player.close()
    assert [name for name, _ in events if name in {"track", "paused", "stopped"}] == [
        "track",
        "paused",
        "stopped",
    ]
    for name, payload in events:
        assert tuple(payload) == EXPECTED_PAYLOAD_KEYS[name]


# --- новый модуль ---------------------------------------------------------
def test_every_event_name_has_a_class():
    from neurowave.events import EVENT_TYPES, EventName

    assert set(EVENT_TYPES) == set(EventName)
    for key, cls in EVENT_TYPES.items():
        assert cls.name is key


def test_payload_keys_match_previous_contract():
    from neurowave.events import EVENT_TYPES, EventName

    assert {name.value for name in EventName} == set(EXPECTED_PAYLOAD_KEYS)
    for name, cls in EVENT_TYPES.items():
        sample = cls(**{key: None for key in EXPECTED_PAYLOAD_KEYS[name.value]})
        assert tuple(sample.payload().keys()) == EXPECTED_PAYLOAD_KEYS[name.value]


def test_payload_is_shallow():
    from neurowave.events import TrackStarted

    track, quality = make_track(1), Quality("mp3", 320)
    payload = TrackStarted(track=track, quality=quality, from_cache=False).payload()
    assert payload["track"] is track
    assert payload["quality"] is quality
    assert payload["from_cache"] is False


def test_player_emits_only_event_objects():
    tree = ast.parse(PLAYER_SOURCE.read_text(encoding="utf-8"))
    calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "_emit"
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "self"
    ]
    assert calls
    for call in calls:
        assert len(call.args) == 1 and not call.keywords, ast.dump(call)
        arg = call.args[0]
        assert not isinstance(arg, ast.Constant), f"строковое событие в строке {call.lineno}"
        if isinstance(arg, ast.Call):
            assert isinstance(arg.func, ast.Name) and arg.func.id[:1].isupper(), call.lineno
        else:
            # допускается только переменная распознанного события в _notify_dsp
            assert isinstance(arg, ast.Name), call.lineno


def test_parse_event_round_trip():
    from neurowave.events import EVENT_TYPES, TrackStarted, parse_event

    track, quality = make_track(1), Quality("flac", None, True)
    original = TrackStarted(track=track, quality=quality, from_cache=True)
    parsed = parse_event(original.name.value, original.payload())
    assert parsed == original
    for name, cls in EVENT_TYPES.items():
        sample = cls(**{key: object() for key in EXPECTED_PAYLOAD_KEYS[name.value]})
        assert parse_event(name.value, sample.payload()) == sample


def test_parse_event_unknown_returns_none():
    from neurowave.events import parse_event

    assert parse_event("no_such_event", {"x": 1}) is None


def test_parse_event_tolerates_extra_and_missing_keys():
    from neurowave.events import Paused, parse_event

    assert parse_event("paused", {"track": 1, "extra": 2}) == Paused(track=1)
    assert parse_event("paused", {}) == Paused(track=None)


def test_event_name_values_are_plain_strings():
    from neurowave.events import EventName

    assert type(EventName.TRACK.value) is str
    assert EventName.TRACK == "track"


@pytest.mark.parametrize("name", sorted(EXPECTED_PAYLOAD_KEYS))
def test_unknown_payload_never_raises_in_parse(name):
    from neurowave.events import parse_event

    assert parse_event(name, {}) is not None
