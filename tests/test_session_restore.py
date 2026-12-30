"""Восстановление очереди и позиции между запусками окна."""

from __future__ import annotations

import contextlib
import json
import sqlite3
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from neurowave.audio import NullBackend
from neurowave.config import Settings
from neurowave.domain import Quality, StreamInfo, Track
from neurowave.integrations.mpris import PlayerTarget
from neurowave.playback import session
from neurowave.player import PlayerService
from neurowave.providers.router import ProviderRouter
from neurowave.state import PlayerStatus
from neurowave.storage.db import Database

from .conftest import FakeAdapter, make_track


def build(db: Database, adapter: FakeAdapter | None = None, **kwargs) -> PlayerService:
    return PlayerService(
        adapter=adapter or FakeAdapter(),
        backend=NullBackend(),
        settings=Settings(),
        store=db,
        prefetch=False,
        **kwargs,
    )


@pytest.fixture
def db(tmp_path: Path):
    database = Database(tmp_path / "state.db")
    yield database
    database.close()


def first_run(db: Database, position_ms: int = 42_000, start: int = 1, **kwargs) -> None:
    player = build(db, **kwargs)
    player.open_session()
    player.play_tracks([make_track(i) for i in (1, 2, 3)], start)
    player.seek(position_ms)
    player.close()


def reopen(db: Database, adapter: FakeAdapter | None = None, **kwargs) -> PlayerService:
    player = build(db, adapter, **kwargs)
    player.open_session()
    return player


def loads(player: PlayerService) -> list:
    return [call for call in player.backend.calls if call[0] == "load"]


def test_restored_queue_is_stopped_and_silent(db: Database) -> None:
    first_run(db)
    player = reopen(db)

    assert player.state.status is PlayerStatus.STOPPED
    assert player.current_track.id == "2"
    assert [track.id for track in player.queue.items] == ["1", "2", "3"]
    assert 42_000 <= player.resume_position_ms < 43_000
    assert loads(player) == []
    assert ("play", None) not in player.backend.calls
    player.close()


@pytest.mark.parametrize(
    "play",
    [
        lambda player: player.toggle_pause(),
        lambda player: player.play_current(),
        lambda player: PlayerTarget(player).play_pause(),
    ],
    ids=["button", "play", "mpris"],
)
def test_first_play_starts_from_saved_position(db: Database, play) -> None:
    first_run(db)
    player = reopen(db)

    play(player)

    assert player.current_track.id == "2"
    assert 42_000 <= player.backend.position_ms() < 43_000
    assert player.resume_position_ms == 0
    player.close()


@pytest.mark.parametrize(
    "choose",
    [
        lambda player: player.next_track(),
        lambda player: player.previous_track(),
        lambda player: player.play_at(0, player.queue.items[0].key),
        lambda player: player.play_at(1, player.queue.items[1].key),
        lambda player: player.play_tracks([make_track(2)]),
    ],
    ids=["next", "previous", "other", "same-row", "new-list"],
)
def test_choosing_a_track_starts_from_zero(db: Database, choose) -> None:
    first_run(db)
    player = reopen(db)

    choose(player)

    assert player.state.status is PlayerStatus.PLAYING
    assert player.backend.position_ms() < 1_000
    player.close()


def test_seek_before_first_play_moves_the_saved_position(db: Database) -> None:
    first_run(db)
    player = reopen(db)

    player.seek(90_000)

    assert player.resume_position_ms == 90_000
    player.toggle_pause()
    assert 90_000 <= player.backend.position_ms() < 91_000
    player.close()


def test_position_survives_reopening_without_play(db: Database) -> None:
    first_run(db)
    reopen(db).close()

    assert 42_000 <= reopen(db).resume_position_ms < 43_000


def test_stop_forgets_the_position(db: Database) -> None:
    first_run(db)
    player = reopen(db)
    player.stop()
    player.close()

    again = reopen(db)
    assert again.current_track.id == "2"
    assert again.resume_position_ms == 0
    again.close()


@pytest.mark.parametrize("position", [175_000, 180_000, 999_000])
def test_position_at_the_end_starts_over(db: Database, position: int) -> None:
    first_run(db, position_ms=position)
    player = reopen(db)

    assert player.current_track.id == "2"
    assert player.resume_position_ms == 0
    player.close()


def stored(**changes) -> dict:
    queue = {"items": [make_track(1).to_dict()], "position": 0, "repeat": "off", "shuffle": False, "history": []}
    return session.encode(queue, 1_000, False) | changes


@pytest.mark.parametrize(
    "payload",
    [
        "не json",
        "[]",
        "{}",
        json.dumps(stored(version=2)),
        json.dumps({key: value for key, value in stored().items() if key != "version"}),
        json.dumps(stored(saved_at=time.time() - session.SESSION_MAX_AGE - 60)),
        json.dumps(stored(saved_at="вчера")),
        json.dumps(stored(items=[])),
        json.dumps(stored(items=[{"title": "без id"}])),
        json.dumps(stored(items=[make_track(1).to_dict() | {"duration_ms": "долго"}])),
        json.dumps(stored(items=[make_track(1).to_dict() | {"artists": "строка"}])),
        json.dumps(stored(position="1")),
        json.dumps(stored(history=5)),
    ],
)
def test_bad_snapshot_gives_an_empty_queue(db: Database, payload: str) -> None:
    db.save_queue({})
    with contextlib.closing(sqlite3.connect(db.path)) as raw, raw:
        raw.execute("UPDATE queue_state SET payload = ?", (payload,))

    player = reopen(db)

    assert player.queue.items == ()
    assert player.state.status is PlayerStatus.IDLE
    player.close()


def test_unavailable_restored_track_is_skipped_from_zero(db: Database) -> None:
    first_run(db)
    adapter = FakeAdapter()
    adapter.fail_ids = {"2"}
    player = reopen(db, adapter)

    player.toggle_pause()

    assert player.current_track.id == "3"
    assert player.backend.position_ms() < 1_000
    player.close()


def test_provider_that_is_not_configured_does_not_crash(db: Database) -> None:
    queue = {
        "items": [make_track(1, provider="gone").to_dict()],
        "position": 0,
        "repeat": "off",
        "shuffle": False,
        "history": [],
    }
    db.save_queue(session.encode(queue, 30_000, True))
    router = ProviderRouter({}, default="yandex")
    player = reopen(db, router=router)

    assert player.current_track.key == "gone:1"
    assert player.wave_active is False  # чужую волну основной провайдер не продолжает
    with pytest.raises(Exception, match="Не удалось запустить"):
        player.toggle_pause()
    assert player.state.status is PlayerStatus.STOPPED
    player.close()


def test_restored_wave_plays_the_queue_and_refills(db: Database) -> None:
    player = build(db)
    player.open_session()
    player.start_wave()
    player.close()
    adapter = FakeAdapter([make_track(i) for i in (4, 5)])
    again = reopen(db, adapter)

    assert again.wave_active is True
    assert [track.id for track in again.queue.items] == ["1", "2", "3"]
    again.toggle_pause()
    again.next_track()
    assert again.current_track.id == "2"
    assert [track.id for track in again.queue.items] == ["1", "2", "3", "4", "5"]
    again.close()


class SignedAdapter(FakeAdapter):
    def stream_url(self, track_id: str) -> StreamInfo:
        return StreamInfo(f"https://cdn.test/{track_id}.mp3?sign=SECRET-SIGN&token=SECRET", Quality("mp3", 320))


@pytest.mark.parametrize("provider", ["local", "yandex", "soundcloud"])
def test_snapshot_has_no_signed_links(db: Database, provider: str) -> None:
    track = make_track(
        1,
        provider=provider,
        url="https://example.test/track?secret_token=SECRET#t",
        cover_url="https://img.test/%%?sign=SECRET",
    )
    player = build(db, SignedAdapter())
    player.open_session()
    player.play_track(track)
    player.close()

    payload = json.dumps(db.load_queue())
    assert "SECRET" not in payload
    assert "cdn.test" not in payload
    assert "https://example.test/track" in payload
    assert "https://img.test/%%" in payload


def test_terminal_player_does_not_touch_the_window_snapshot(db: Database) -> None:
    first_run(db)
    before = db.load_queue()
    player = build(db)

    assert player.queue.items == ()
    player.play_tracks([make_track(9)])
    player.stop()
    player.close()

    assert db.load_queue() == before


def test_played_seconds_before_restore_do_not_prove_the_output(db: Database) -> None:
    """Обрыв сразу после восстановления не считается прослушиванием."""
    first_run(db)
    player = reopen(db)
    player.toggle_pause()

    player.backend._position = 42_000
    player.backend._playing = False
    player.backend.on_end("error")

    assert player._output_proven is False
    player.close()


class Disk:
    def __init__(self) -> None:
        self.writes: list[dict] = []
        self.fail = False

    def __call__(self, snapshot) -> None:
        if self.fail:
            raise OSError("диск")
        self.writes.append(dict(snapshot))


def test_keeper_writes_changes_at_once_and_position_rarely(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = SimpleNamespace(now=100.0)
    monkeypatch.setattr(session.time, "monotonic", lambda: clock.now)
    state = {"status": "playing", "position_ms": 0, "items": ["1"]}
    disk = Disk()

    def capture():
        queue = {
            "items": [{"id": name} for name in state["items"]],
            "position": 0,
            "repeat": "off",
            "shuffle": False,
        }
        return state["status"], session.encode(queue, state["position_ms"], False)

    keeper = session.SessionKeeper(capture, disk)
    keeper.tick()
    state["position_ms"] = 4_000
    clock.now += 4
    keeper.tick()
    assert len(disk.writes) == 1  # позиция не пишется на каждом шаге
    clock.now += session.POSITION_SECONDS
    keeper.tick()
    assert disk.writes[-1]["position_ms"] == 4_000
    state["status"] = "paused"
    keeper.tick()
    assert len(disk.writes) == 3
    clock.now += session.POSITION_SECONDS * 3
    keeper.tick()
    assert len(disk.writes) == 3  # на паузе нечего переписывать

    disk.fail = True
    state["items"] = ["1", "2"]
    keeper.tick()  # ошибка диска не выходит наружу
    disk.fail = False
    keeper.tick()
    assert len(disk.writes[-1]["items"]) == 2


def test_periodic_write_survives_a_crash(db: Database, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(session, "CHECK_SECONDS", 0.02)
    player = build(db)
    player.open_session()
    player.play_tracks([make_track(i) for i in (1, 2)])

    deadline = time.monotonic() + 5
    while db.load_queue() is None and time.monotonic() < deadline:
        time.sleep(0.02)
    # close() не зовётся: это авария
    again = reopen(db)

    assert again.current_track.id == "1"
    again.close()
    player.close()


def test_busy_player_skips_the_tick(db: Database) -> None:
    import threading

    player = build(db)
    player.play_tracks([make_track(1)])
    result: list = []
    with player._lock:
        worker = threading.Thread(target=lambda: result.append(player._capture_session()))
        worker.start()
        worker.join(2)
    assert result == [None]
    player.close()


def test_local_file_that_disappeared(db: Database, tmp_path: Path) -> None:
    from neurowave.providers.local import LocalMusicAdapter

    music = tmp_path / "music"
    music.mkdir()
    queue = {
        "items": [Track(id="нет.mp3", title="x", provider="local").to_dict()],
        "position": 0,
        "repeat": "off",
        "shuffle": False,
        "history": [],
    }
    db.save_queue(session.encode(queue, 5_000, False))
    adapter = LocalMusicAdapter(music)
    player = reopen(db, router=ProviderRouter({"local": lambda: adapter}, default="local"))

    with pytest.raises(Exception, match="Не удалось запустить"):
        player.toggle_pause()
    player.close()


def test_skip_before_first_play_is_not_wave_feedback(db: Database) -> None:
    player = build(db)
    player.open_session()
    player.start_wave()
    player.close()
    adapter = FakeAdapter([make_track(i) for i in (4, 5)])
    again = reopen(db, adapter)

    again.next_track()  # восстановленный трек в этом запуске не звучал
    assert [kind for kind, *_ in adapter.feedback] == ["started"]
    again.next_track()
    assert [kind for kind, *_ in adapter.feedback] == ["started", "skip", "started"]
    again.close()


def test_panel_shows_the_saved_position_before_first_play(db: Database) -> None:
    first_run(db)
    player = reopen(db)
    assert PlayerTarget(player).snapshot().position_us == player.resume_position_ms * 1000 > 0
    player.close()
