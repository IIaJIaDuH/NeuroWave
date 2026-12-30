from dataclasses import replace

import pytest

from neurowave.domain import Track
from neurowave.franky.taste import Observation, Outcome, build_profile, rank_candidates


def track(track_id: str = "1", **kwargs) -> Track:
    return replace(Track(track_id, "Song", ("Artist",), duration_ms=120_000, provider="yandex"), **kwargs)


def obs(session: str, item: Track, outcome: Outcome = Outcome.FINISHED, ms: int = 100_000) -> Observation:
    return Observation(session, item, ms, outcome)


def test_completion_and_early_skip_rank():
    good, bad, unknown = track("1"), track("2"), track("3", artists=("Other",))
    profile = build_profile([obs("a", good), obs("b", bad, Outcome.USER_SKIP, 1000)])
    result = rank_candidates(profile, [bad, unknown, good])
    assert [item.track for item in result] == [good, unknown, bad]
    assert result[0].reasons == ("track_affinity",)
    assert result[-1].reasons == ("track_skip",)


@pytest.mark.parametrize("outcome,ms", [(Outcome.FAILED, 500), (Outcome.STOPPED, 500),
    (Outcome.USER_SKIP, 60_000), (Outcome.FINISHED, 1000)])
def test_neutral_session(outcome, ms):
    assert not build_profile([obs("x", track(), outcome, ms)]).tracks


def test_unknown_duration_is_neutral():
    assert not build_profile([obs("x", track(duration_ms=None), Outcome.USER_SKIP, 10)]).tracks


def test_deduplicate_and_conflicting_session():
    item = obs("a", track())
    profile = build_profile([item, item])
    assert profile.tracks[item.track.key].count == 1
    with pytest.raises(ValueError):
        build_profile([item, replace(item, listened_ms=999)])


def test_provider_keys_and_artist_normalization():
    original = track(artists=(" Artist ", "artist"))
    other = track(provider="soundcloud", artists=("ARTIST",))
    profile = build_profile([obs("a", original)])
    assert profile.artists["artist"].count == 1
    assert other.key not in profile.tracks
    assert rank_candidates(profile, [other])[0].reasons == ("artist_affinity",)


def test_explicit_like_and_candidate_filter():
    skipped = track("1", liked=True)
    other = track("2")
    profile = build_profile([obs("a", skipped, Outcome.USER_SKIP, 1000)])
    result = rank_candidates(profile, [other, skipped, skipped, track("3", available=False), track("4", provider=None)])
    assert [item.track for item in result] == [skipped, other]
    assert "liked" in result[0].reasons


def test_cold_start_and_limit():
    a, b = track("1"), track("2")
    profile = build_profile([])
    assert [item.track for item in rank_candidates(profile, [b, a])] == [b, a]
    assert rank_candidates(profile, [a], limit=0) == ()
    with pytest.raises(ValueError):
        rank_candidates(profile, [a], limit=-1)


def test_profile_is_read_only_and_repeated_evidence_bounded():
    item = track()
    profile = build_profile(obs(str(i), item) for i in range(100))
    assert 0.9 < profile.tracks[item.key].affinity < 1
    with pytest.raises(TypeError):
        profile.tracks[item.key] = profile.tracks[item.key]


@pytest.mark.parametrize("session,item,ms", [("", track(), 1), ("a", track(provider=None), 1), ("a", track(), -1)])
def test_invalid_observations(session, item, ms):
    with pytest.raises(ValueError):
        obs(session, item, ms=ms)
