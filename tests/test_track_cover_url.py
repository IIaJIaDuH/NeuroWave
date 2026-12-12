"""UI-02d / A1: поле ``Track.cover_url`` и его (де)сериализация."""

from __future__ import annotations

from neurowave.domain import Track

COVER = "https://avatars.yandex.net/get-yandex-music-content/1/abc/%%"


def test_round_trip_keeps_cover_url() -> None:
    track = Track(id="1", title="Т", artists=("A",), provider="yandex", cover_url=COVER)

    data = track.to_dict()
    restored = Track.from_dict(data)

    assert data["cover_url"] == COVER
    assert restored == track
    assert restored.cover_url == COVER


def test_default_cover_url_is_none() -> None:
    assert Track(id="1", title="Т").cover_url is None


def test_to_dict_omits_key_when_cover_url_is_none() -> None:
    data = Track(id="1", title="Т", provider="local").to_dict()

    assert "cover_url" not in data


def test_to_dict_omits_key_when_cover_url_is_empty_string() -> None:
    data = Track(id="1", title="Т", cover_url="").to_dict()

    assert "cover_url" not in data


def test_to_dict_key_set_is_unchanged_without_cover() -> None:
    data = Track(id="7", title="Т", artists=("A",), album="L", duration_ms=1000).to_dict()

    assert set(data) == {
        "id",
        "title",
        "artists",
        "album",
        "duration_ms",
        "available",
        "liked",
        "provider",
        "url",
    }


def test_old_dict_without_key_loads_as_none() -> None:
    old = {"id": "5", "title": "Старый", "artists": ["X"], "provider": "yandex"}

    track = Track.from_dict(old)

    assert track.cover_url is None
    assert track.to_dict() == Track.from_dict(track.to_dict()).to_dict()


def test_empty_string_in_dict_loads_as_none() -> None:
    track = Track.from_dict({"id": "5", "title": "Т", "cover_url": ""})

    assert track.cover_url is None


def test_null_in_dict_loads_as_none() -> None:
    track = Track.from_dict({"id": "5", "title": "Т", "cover_url": None})

    assert track.cover_url is None
