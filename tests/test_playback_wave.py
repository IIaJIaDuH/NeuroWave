"""WaveSession без плеера: порог, дедупликация, сбой сети, feedback."""

from __future__ import annotations

from neurowave.domain import Track
from neurowave.events import PlayerEvent, WaveExtended, WaveRefillFailed
from neurowave.playback.wave import WaveSession
from neurowave.queue import Queue
from tests.conftest import make_track


class Harness:
    def __init__(self, batch: list[Track] | None = None, error: Exception | None = None) -> None:
        self.queue = Queue()
        self.batch = batch or []
        self.error = error
        self.fetch_calls: list[str | None] = []
        self.feedback_calls: list[tuple[str, str, float | None]] = []
        self.feedback_error: Exception | None = None
        self.events: list[PlayerEvent] = []
        self.wave = WaveSession(
            queue=lambda: self.queue,
            fetch=self._fetch,
            send_feedback=self._send,
            emit=self.events.append,
        )

    def _fetch(self, after: str | None) -> list[Track]:
        self.fetch_calls.append(after)
        if self.error is not None:
            raise self.error
        return list(self.batch)

    def _send(self, kind: str, key: str, played: float | None) -> None:
        self.feedback_calls.append((kind, key, played))
        if self.feedback_error is not None:
            raise self.feedback_error


def test_start_fetches_without_after_and_does_not_activate() -> None:
    harness = Harness(batch=[make_track(1)])
    assert [t.id for t in harness.wave.start()] == ["1"]
    assert harness.fetch_calls == [None]
    assert harness.wave.active is False


def test_refill_does_nothing_while_inactive() -> None:
    harness = Harness(batch=[make_track(9)])
    assert harness.wave.refill("1", force=True) is False
    assert harness.fetch_calls == []


def test_refill_respects_threshold_unless_forced() -> None:
    harness = Harness(batch=[make_track(10)])
    harness.queue.extend([make_track(i) for i in (1, 2, 3)])
    harness.queue.jump(0)  # впереди 2 > порога 1
    harness.wave.active = True
    assert harness.wave.refill("1") is False
    assert harness.fetch_calls == []
    assert harness.wave.refill("1", force=True) is True
    assert harness.fetch_calls == ["1"]
    assert [type(e) for e in harness.events] == [WaveExtended]
    event = harness.events[0]
    assert isinstance(event, WaveExtended) and event.count == 1


def test_refill_runs_when_few_tracks_left() -> None:
    harness = Harness(batch=[make_track(10)])
    harness.queue.extend([make_track(1), make_track(2)])
    harness.queue.jump(0)  # впереди 1 <= порога
    harness.wave.active = True
    assert harness.wave.refill("1") is True
    assert len(harness.queue) == 3


def test_refill_skips_recent_duplicates_and_unavailable() -> None:
    harness = Harness(
        batch=[make_track(1), make_track(5), make_track(5), make_track(6, available=False)]
    )
    harness.queue.extend([make_track(1)])
    harness.wave.active = True
    assert harness.wave.refill("1") is True
    assert [t.id for t in harness.queue.items] == ["1", "5"]
    event = harness.events[0]
    assert isinstance(event, WaveExtended) and event.count == 1


def test_refill_without_fresh_tracks_returns_false_and_silent() -> None:
    harness = Harness(batch=[make_track(1)])
    harness.queue.extend([make_track(1)])
    harness.wave.active = True
    assert harness.wave.refill("1") is False
    assert harness.events == []


def test_refill_network_failure_emits_event_and_keeps_queue() -> None:
    harness = Harness(error=ConnectionError("сеть пропала"))
    harness.queue.extend([make_track(1)])
    harness.wave.active = True
    assert harness.wave.refill("1") is False
    assert [type(e) for e in harness.events] == [WaveRefillFailed]
    event = harness.events[0]
    assert isinstance(event, WaveRefillFailed) and event.error == "сеть пропала"
    assert len(harness.queue) == 1


def test_feedback_ignored_when_inactive_or_no_key() -> None:
    harness = Harness()
    harness.wave.feedback("started", "1", None)
    assert harness.feedback_calls == []
    harness.wave.active = True
    harness.wave.feedback("started", None, None)
    assert harness.feedback_calls == []


def test_feedback_is_sent_and_errors_are_swallowed() -> None:
    harness = Harness()
    harness.wave.active = True
    harness.wave.feedback("skip", "1", 4.5)
    assert harness.feedback_calls == [("skip", "1", 4.5)]
    harness.feedback_error = RuntimeError("boom")
    harness.wave.feedback("finished", "2", 180.0)  # не бросает
    assert len(harness.feedback_calls) == 2
