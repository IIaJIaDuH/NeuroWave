from __future__ import annotations

from types import SimpleNamespace

import pytest
from yandex_music.exceptions import NetworkError as YMNetworkError
from yandex_music.exceptions import UnauthorizedError as YMUnauthorizedError

from neurowave.errors import ApiError, AuthError, NetworkError, SubscriptionRequired, TrackUnavailable
from neurowave.yandex import YandexMusicAdapter


def fake_track(track_id: int = 5) -> SimpleNamespace:
    return SimpleNamespace(
        id=track_id,
        title="Song",
        artists=[SimpleNamespace(name="Artist")],
        albums=[SimpleNamespace(title="Album")],
        duration_ms=123_000,
        available=True,
    )


class FakeDownload:
    def __init__(self, codec: str, bitrate: int, link: str | None):
        self.codec = codec
        self.bitrate_in_kbps = bitrate
        self.direct_link = link
        self.preview = False


class FakeClient:
    def __init__(self):
        self.me = SimpleNamespace(
            uid=7, login="user", display_name="User", service_available=True
        )
        self.feedback_calls: list[tuple[tuple, dict]] = []
        self.network_failures = 0
        self.track = fake_track()

    def account_status(self):
        return SimpleNamespace(plus=True)

    def tracks_download_info(self, track_id, get_direct_links=False):
        if self.network_failures:
            self.network_failures -= 1
            raise YMNetworkError("boom")
        return [
            FakeDownload("mp3", 320, "https://cdn/mp3"),
            FakeDownload("flac", 1411, "https://cdn/flac"),
        ]

    def search(self, text, type_="all"):
        return SimpleNamespace(
            tracks=SimpleNamespace(results=[self.track]),
            artists=SimpleNamespace(results=[SimpleNamespace(id=1, name="Artist", cover=SimpleNamespace(uri="avatars.yandex.net/a/%%"))]),
            albums=SimpleNamespace(results=[SimpleNamespace(id=2, title="Album", year=2020, cover_uri="//avatars.yandex.net/b/%%")]),
            playlists=SimpleNamespace(
                results=[
                    SimpleNamespace(owner=SimpleNamespace(uid=3), kind=4, title="Playlist")
                ]
            ),
        )

    def rotor_station_tracks(self, station, queue=None):
        return SimpleNamespace(
            batch_id="batch-1",
            sequence=[SimpleNamespace(track=self.track, liked=True)],
        )

    def rotor_station_feedback(self, *args, **kwargs):
        self.feedback_calls.append((args, kwargs))
        return True

    def users_likes_tracks(self):
        return SimpleNamespace(fetch_tracks=lambda: [fake_track(9)])

    def users_likes_tracks_add(self, track_ids):
        return True

    def users_likes_tracks_remove(self, track_ids):
        return True

    def users_playlists_list(self):
        return [SimpleNamespace(kind=1, title="My list", track_count=3)]

    def users_playlists(self, kind):
        return SimpleNamespace(tracks=[SimpleNamespace(track_id=5)])

    def tracks(self, ids):
        return [fake_track(5)]


@pytest.fixture
def client() -> FakeClient:
    return FakeClient()


@pytest.fixture
def adapter(client: FakeClient) -> YandexMusicAdapter:
    return YandexMusicAdapter(client=client, retries=3, backoff=0.01, sleep=lambda _s: None)


def test_account_mapping(adapter):
    account = adapter.account()
    assert account.uid == 7
    assert account.login == "user"
    assert account.plus is True
    assert account.title == "User"


def test_search_mapping(adapter):
    results = adapter.search("song")
    assert len(results.tracks) == 1
    track = results.tracks[0]
    assert track.id == "5"
    assert track.artists == ("Artist",)
    assert track.album == "Album"
    assert results.artists[0].name == "Artist"
    assert results.artists[0].cover_url == "https://avatars.yandex.net/a/%%"
    assert results.albums[0].cover_url == "https://avatars.yandex.net/b/%%"
    assert results.playlists[0].id == "3:4"


def test_stream_prefers_best_quality(adapter):
    stream = adapter.stream_url("5")
    assert stream.url == "https://cdn/flac"
    assert stream.quality.lossless is True
    assert stream.quality.bitrate_kbps == 1411


def test_stream_without_direct_links_raises(client):
    client.tracks_download_info = lambda track_id, get_direct_links=False: []  # type: ignore
    adapter = YandexMusicAdapter(client=client)
    with pytest.raises(TrackUnavailable):
        adapter.stream_url("5")


def test_wave_mapping_and_feedback(adapter, client):
    tracks = adapter.wave_tracks()
    assert len(tracks) == 1
    assert tracks[0].liked is True
    assert adapter.wave_feedback("started", "5") is True
    args, kwargs = client.feedback_calls[-1]
    assert args[1] == "trackStarted"
    assert kwargs["batch_id"] == "batch-1"
    assert kwargs["track_id"] == "5"


def test_network_retry_then_success(client):
    client.network_failures = 2
    adapter = YandexMusicAdapter(client=client, retries=3, backoff=0.01, sleep=lambda _s: None)
    stream = adapter.stream_url("5")
    assert stream.url == "https://cdn/flac"


def test_network_failure_after_retries(client):
    client.network_failures = 10
    adapter = YandexMusicAdapter(client=client, retries=2, backoff=0.01, sleep=lambda _s: None)
    with pytest.raises(NetworkError):
        adapter.stream_url("5")


def test_unauthorized_maps_to_auth_error(client):
    def boom(*args, **kwargs):
        raise YMUnauthorizedError("401")

    client.search = boom  # type: ignore
    adapter = YandexMusicAdapter(client=client, retries=1, sleep=lambda _s: None)
    with pytest.raises(AuthError):
        adapter.search("song")


def test_liked_tracks(adapter):
    tracks = adapter.liked_tracks()
    assert tracks[0].id == "9"
    assert tracks[0].liked is True


def test_playlists_and_tracks(adapter):
    playlists = adapter.playlists()
    assert playlists[0].id == "1"
    assert playlists[0].subtitle == "3 треков"
    tracks = adapter.playlist_tracks(1)
    assert tracks[0].id == "5"


def test_missing_token_requires_login():
    adapter = YandexMusicAdapter()
    with pytest.raises(AuthError):
        _ = adapter.client


def test_account_reads_user_inside_status_wrapper(client):
    """Реальный API: ``client.me`` — это Status, пользователь лежит в ``me.account``."""
    client.me = SimpleNamespace(
        account=SimpleNamespace(
            uid=4242,
            login="listener",
            display_name="Слушатель Музыки",
            full_name="Музыки Слушатель",
            service_available=True,
        )
    )
    adapter = YandexMusicAdapter(client=client, retries=1, backoff=0.01, sleep=lambda _s: None)

    account = adapter.account()

    assert account.uid == 4242
    assert account.login == "listener"
    assert account.title == "Слушатель Музыки"


def test_account_normalizes_plus_object(client):
    """Плюс приходит объектом с ``has_plus``; сырое значение давало KeyError в CLI."""
    client.account_status = lambda: SimpleNamespace(
        plus=SimpleNamespace(has_plus=True, is_tutorial_completed=True, migrated=None)
    )
    adapter = YandexMusicAdapter(client=client, retries=1, backoff=0.01, sleep=lambda _s: None)

    assert adapter.account().plus is True


def test_account_without_plus_data_is_unknown(client):
    client.account_status = lambda: SimpleNamespace(plus=None)
    adapter = YandexMusicAdapter(client=client, retries=1, backoff=0.01, sleep=lambda _s: None)

    assert adapter.account().plus is None


def test_print_account_survives_unexpected_plus(capsys):
    """Вывод статуса не должен падать ни на каком типе plus."""
    from neurowave.cli import _print_account
    from neurowave.domain import AccountInfo

    _print_account(AccountInfo(display_name="X", plus={"has_plus": True}), False, "Плюс")

    assert "Подписка Плюс: неизвестно" in capsys.readouterr().out


# --- R-01: продолжение волны — id прошлого трека в queue, а не batch_id ---
def test_wave_continuation_passes_previous_track_id(adapter, client):
    seen: list[object] = []
    original = client.rotor_station_tracks

    def recording(station, queue=None):
        seen.append(queue)
        return original(station, queue=queue)

    client.rotor_station_tracks = recording  # type: ignore[method-assign]
    adapter.wave_tracks()
    adapter.wave_tracks(after="5")
    assert seen == [None, "5"]  # раньше вторым уходил batch_id «batch-1»


# --- R-09: плейлист из поиска (uid:kind) открывается у владельца ----------
def test_playlist_from_search_is_requested_from_its_owner(client):
    calls: list[tuple[object, object]] = []

    def users_playlists(kind, user_id=None):
        calls.append((kind, user_id))
        return SimpleNamespace(tracks=[SimpleNamespace(track_id=5)])

    client.users_playlists = users_playlists  # type: ignore[method-assign]
    adapter = YandexMusicAdapter(client=client)
    assert [track.id for track in adapter.playlist_tracks("3:4")] == ["5"]
    assert [track.id for track in adapter.playlist_tracks(1)] == ["5"]
    assert calls == [("4", "3"), ("1", None)]


def test_stream_preview_only_requires_plus(client):
    """Без Плюса сервис отдаёт отрывок: он не должен играть как полный трек."""
    preview = FakeDownload("mp3", 320, "https://cdn/preview")
    preview.preview = True
    client.tracks_download_info = lambda track_id, get_direct_links=False: [preview]  # type: ignore
    adapter = YandexMusicAdapter(client=client)
    with pytest.raises(SubscriptionRequired, match="Плюс"):
        adapter.stream_url("5")


def test_stream_prefers_full_track_over_preview(client):
    preview = FakeDownload("flac", 1411, "https://cdn/preview")
    preview.preview = True
    full = FakeDownload("mp3", 192, "https://cdn/full")
    client.tracks_download_info = lambda track_id, get_direct_links=False: [preview, full]  # type: ignore
    adapter = YandexMusicAdapter(client=client)
    assert adapter.stream_url("5").url == "https://cdn/full"


@pytest.mark.parametrize("values,expected",[
    ((50,50,50,50),("all","default")),
    ((25,100,95,30),("active","discover")),
    ((90,50,25,80),("fun","favorite")),
    ((20,50,45,45),("sad","default")),
    ((50,10,70,70),("calm","default")),
])
def test_wave_controls_leave_language_unchanged(adapter,client,values,expected):
    calls=[]
    def tune(station,mood,diversity,language):
        calls.append((mood,diversity,language))
        return True
    client.rotor_station_settings2=tune
    assert adapter.tune_wave(*values)
    assert calls==[(*expected,"")]


def test_dislike_uses_the_documented_track_mark(adapter, client):
    calls = []
    client.users_dislikes_tracks_add = lambda ids: calls.append(ids) or True
    assert adapter.dislike("5") is True
    assert calls == [["5"]]
    assert not client.feedback_calls


@pytest.mark.parametrize("values,expected", [
    ((None, None, 90, None), ("sad", "discover")),
    ((None, 90, None, None), ("active", "popular")),
])
def test_wave_tuning_keeps_the_untouched_setting_of_the_account(adapter, client, values, expected):
    from types import SimpleNamespace

    calls = []
    current = SimpleNamespace(settings2=SimpleNamespace(mood_energy="sad", diversity="popular"))
    client.rotor_station_info = lambda station: [current]
    client.rotor_station_settings2 = lambda station, mood, diversity, language: calls.append((mood, diversity)) or True
    assert adapter.tune_wave(*values)
    assert calls == [expected]


def test_wave_tuning_does_not_guess_unread_settings(adapter, client):
    calls = []
    client.rotor_station_info = lambda station: []
    client.rotor_station_settings2 = lambda *a, **k: calls.append(a) or True
    with pytest.raises(ApiError):
        adapter.tune_wave(None, None, 90, None)
    assert not calls
