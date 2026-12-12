from __future__ import annotations

import pytest

from neurowave.ui.franky.motion import FrankyMotion, Pose


@pytest.mark.parametrize(
    ("cue", "eyes", "mouth"),
    [
        ("blink", "closed", "smile"),
        ("wink-left", "wink-left", "smirk"),
        ("wink-right", "wink-right", "smirk"),
        ("smile", "neutral", "smile"),
        ("smirk", "neutral", "smirk"),
        ("grin", "neutral", "grin"),
        ("laugh", "closed", "laugh"),
        ("annoyed", "angry", "grimace"),
        ("surprise", "wide", "surprised"),
    ],
)
def test_expression_releases_to_rest(cue: str, eyes: str, mouth: str) -> None:
    motion = FrankyMotion(0, seed=0)
    motion.express(0.1, cue)
    pose = motion.step(0.11)
    assert (pose.eyes, pose.mouth) == (eyes, mouth)
    assert motion.step(2) == Pose("neutral", "smile", 0, 0, 0.32)


def test_resting_blink_and_reduced_motion() -> None:
    motion = FrankyMotion(0, seed=0)
    assert motion.step(5.74).eyes == "closed"
    assert motion.step(5.85).eyes == "neutral"
    reduced = FrankyMotion(0, seed=0, reduced_motion=True)
    assert reduced.step(5.74).eyes == "neutral"
    reduced.express(6, "wink-right")
    assert reduced.step(6.1) == Pose("wink-right", "smirk", 0, 0, 0.32)


def test_speech_changes_visemes_and_can_be_interrupted() -> None:
    motion = FrankyMotion(0)
    motion.speak(1, 2)
    assert [motion.step(time).mouth for time in (1, 1.15, 1.26, 1.37)] == ["talk", "pucker", "talk", "smile"]
    motion.express(1.5, "surprise")
    assert motion.step(1.6).mouth == "surprised"
    motion.express(1.7, "neutral")
    assert motion.step(1.8).mouth == "smile"
    with pytest.raises(ValueError, match="positive"):
        motion.speak(2, float("inf"))


def test_explicit_beat_bounded_motion_and_stale_audio_recovery() -> None:
    motion = FrankyMotion(0)
    motion.feed_audio(0.1, 1, 1, True)
    assert motion.step(0.2).drop == 0
    motion.set_playing(True)
    motion.feed_audio(0.3, 1, 1, True)
    hit = motion.step(0.42)
    assert 0 < hit.angle <= 4
    assert 0 < hit.drop <= 9
    assert 0.32 < hit.light <= 1
    assert motion.step(2) == Pose("neutral", "smile", 0, 0, 0.32)
    motion.feed_audio(2.1, float("nan"), float("inf"), False)
    assert motion.step(2.2) == Pose("neutral", "smile", 0, 0, 0.32)


def test_detected_onset_only_once_for_continuous_bass() -> None:
    motion = FrankyMotion(0)
    motion.set_playing(True)
    motion.feed_audio(0.1, 0.7, 0.6)
    assert motion.step(0.24).angle > 0
    for index in range(1, 20):
        now = 0.24 + index * 0.03
        motion.feed_audio(now, 0.7, 0.6)
        motion.step(now)
    assert motion.step(0.85).angle == 0
    motion.feed_audio(0.9, 0.05, 0.1)
    motion.feed_audio(0.95, 0.8, 0.7)
    assert motion.step(1.08).angle < 0
    motion.set_playing(False)
    assert motion.step(2).light == 0.32


def test_authoritative_false_does_not_infer_a_beat() -> None:
    motion = FrankyMotion(0)
    motion.set_playing(True)
    motion.feed_audio(0.2, 1, 1, False)
    assert motion.step(0.31).angle == 0
