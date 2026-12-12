from __future__ import annotations

import pytest

from neurowave.ui.franky.motion import FrankyMotion
from neurowave.ui.franky.reactions import AnalysisFrame, FrankyReactions, ReactionEvent, ReactionKind


@pytest.fixture
def scene() -> tuple[FrankyMotion, FrankyReactions]:
    motion = FrankyMotion(0, seed=0)
    rules = FrankyReactions(motion, enabled=True)
    rules.set_playing(0, True)
    return motion, rules


def test_third_consecutive_start_smirk_and_duplicate_track_event_is_ignored(scene) -> None:
    motion, rules = scene
    for generation, now, key, expected in (
        (1, 1.0, "local:a", "smile"),
        (2, 5.0, "local:a", None),
        (3, 8.0, "local:a", "smirk"),
        (4, 11.0, "local:a", None),
        (5, 17.0, "local:b", "smile"),
    ):
        assert rules.set_generation(generation)
        cue = ReactionEvent(ReactionKind.TRACK_STARTED, generation, now, key)
        assert rules.react(now, cue) == expected
        assert rules.react(now + 0.1, cue) is None
        if expected == "smirk":
            assert motion.step(now + 0.2).mouth == "smirk"
    assert not rules.set_generation(3)


def test_cooldowns_alternate_winks_and_rejected_cues_do_not_consume_them(scene) -> None:
    motion, rules = scene
    motion.speak(1, 1)
    assert rules.react(1.1, ReactionEvent(ReactionKind.LIKED, 0, 1.1)) is None
    assert rules.react(2.1, ReactionEvent(ReactionKind.LIKED, 0, 2.1)) == "wink-left"
    assert rules.react(17.0, ReactionEvent(ReactionKind.LIKED, 0, 17.0)) is None
    assert rules.react(17.2, ReactionEvent(ReactionKind.LIKED, 0, 17.2)) == "wink-right"
    assert rules.react(20.3, ReactionEvent(ReactionKind.JOKE, 0, 20.3)) == "laugh"
    assert rules.react(199, ReactionEvent(ReactionKind.JOKE, 0, 199)) is None
    assert rules.react(200.4, ReactionEvent(ReactionKind.JOKE, 0, 200.4)) == "laugh"


def test_priorities_play_failure_then_pause_and_manual_expression(scene) -> None:
    motion, rules = scene
    assert rules.react(1, ReactionEvent(ReactionKind.DISCOVERY, 0, 1)) == "surprise"
    assert rules.react(1.1, ReactionEvent(ReactionKind.RESUMED, 0, 1.1)) is None
    assert rules.react(1.2, ReactionEvent(ReactionKind.LIKED, 0, 1.2)) == "wink-left"
    rules.set_playing(1.3, False)
    assert motion.step(1.3).eyes == "neutral"
    assert rules.react(1.4, ReactionEvent(ReactionKind.LIKED, 0, 1.4)) is None
    assert rules.react(1.5, ReactionEvent(ReactionKind.PLAYBACK_FAILED, 0, 1.5)) == "annoyed"
    rules.set_playing(1.6, False)
    assert motion.step(1.6).eyes == "angry"
    motion.express(1.7, "wink-left")
    assert motion.step(1.71).eyes == "wink-left"
    assert motion.step(3).eyes == "neutral"


def test_stale_future_and_wrong_generation_events_are_ignored(scene) -> None:
    motion, rules = scene
    assert rules.react(5, ReactionEvent(ReactionKind.LIKED, 0, 2)) is None
    assert rules.react(5, ReactionEvent(ReactionKind.LIKED, 0, 5.1)) is None
    assert rules.set_generation(1)
    assert rules.react(5, ReactionEvent(ReactionKind.LIKED, 0, 5)) is None
    assert rules.react(5, ReactionEvent(ReactionKind.DISCOVERY, 1, 5)) == "surprise"
    assert rules.react(5.1, ReactionEvent(ReactionKind.LIKED, 1, 4.9)) is None
    assert rules.set_generation(2)
    assert motion.step(5.2).eyes == "neutral"


def test_confirmed_bass_needs_two_distinct_fresh_beats_in_context(scene) -> None:
    motion, rules = scene

    def frame(now: float, *, captured: float | None = None, bass: float = 0.9, beat: bool = True, gen: int = 0):
        return rules.feed_analysis(now, AnalysisFrame(gen, now if captured is None else captured, bass, 0.72, beat))

    assert frame(1, beat=False) is None
    assert frame(1.1) is None
    assert frame(1.2) is None
    assert frame(1.5, captured=1.2) is None
    assert frame(1.5, gen=2) is None
    assert frame(1.6, bass=0.55) is None
    assert frame(1.7) == "grin"
    assert motion.step(1.75).mouth == "grin"
    assert frame(2.2) is None
    assert rules.set_generation(1)
    assert frame(2.7, gen=1) is None
    rules.set_playing(2.8, False)
    rules.set_playing(2.9, True)
    assert frame(3, captured=2.85, gen=1) is None
    assert frame(3.2, gen=1) is None


def test_default_opt_out_and_reduced_motion(scene) -> None:
    motion, rules = scene
    assert FrankyReactions(motion).react(1, ReactionEvent(ReactionKind.LIKED, 0, 1)) is None
    assert rules.react(1, ReactionEvent(ReactionKind.DISCOVERY, 0, 1)) == "surprise"
    motion.reduced_motion = True
    rules.suspend()
    assert rules.react(2, ReactionEvent(ReactionKind.PLAYBACK_FAILED, 0, 2)) is None
    assert motion.step(2).eyes == "neutral"
    motion.reduced_motion = False
    rules.set_enabled(False)
    assert rules.react(7, ReactionEvent(ReactionKind.LIKED, 0, 7)) is None
    rules.set_enabled(True)
    assert rules.react(8, ReactionEvent(ReactionKind.LIKED, 0, 8)) == "wink-left"
