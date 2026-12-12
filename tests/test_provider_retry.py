"""Единые правила повторов у SoundCloud, Spotify и Яндекса (WO-10b)."""

from __future__ import annotations

import json

import pytest

from neurowave.errors import ApiError, NetworkError
from neurowave.soundcloud import HttpResponse as SCResponse
from neurowave.soundcloud import SoundCloudClient
from neurowave.spotify import HttpResponse as SpResponse
from neurowave.spotify import SpotifyClient

CDN_URL = "https://cf-media.sndcdn.com/abc.mp3?Policy=xyz"


class ZeroRng:
    def uniform(self, a, b):
        return 0.0


def sc(status=200, payload=None, headers=None) -> SCResponse:
    body = b"" if payload is None else json.dumps(payload).encode()
    return SCResponse(status=status, headers=headers or {}, body=body)


def sp(status=200, payload=None, headers=None) -> SpResponse:
    body = b"" if payload is None else json.dumps(payload).encode()
    return SpResponse(status=status, headers=headers or {}, body=body)


class ScTransport:
    def __init__(self, json_items=(), resolve_items=()):
        self.json_items = list(json_items)
        self.resolve_items = list(resolve_items)
        self.json_calls = 0
        self.resolve_calls = 0

    @staticmethod
    def _next(items):
        item = items.pop(0) if len(items) > 1 else items[0]
        if isinstance(item, Exception):
            raise item
        return item

    def json(self, url, headers, timeout):
        self.json_calls += 1
        return self._next(self.json_items)

    def resolve(self, url, headers, timeout):
        self.resolve_calls += 1
        return self._next(self.resolve_items)


class SpTransport:
    def __init__(self, items):
        self.items = list(items)
        self.calls = 0

    def request(self, method, url, headers, body, timeout):
        self.calls += 1
        item = self.items.pop(0) if len(self.items) > 1 else self.items[0]
        if isinstance(item, Exception):
            raise item
        return item


def sc_client(transport, retries=3, backoff=0.5):
    sleeps: list[float] = []
    client = SoundCloudClient(
        token="k", transport=transport, retries=retries, backoff=backoff,
        sleep=sleeps.append, rng=ZeroRng(),
    )
    return client, sleeps


def sp_client(transport, retries=3, backoff=0.5):
    sleeps: list[float] = []
    client = SpotifyClient(
        token="k", transport=transport, retries=retries, backoff=backoff,
        sleep=sleeps.append, rng=ZeroRng(), clock=lambda: 0.0,
    )
    return client, sleeps


# --- SoundCloud: JSON -----------------------------------------------------
def test_soundcloud_429_then_200_sleeps_once() -> None:
    transport = ScTransport([sc(429), sc(200, {"collection": []})])
    client, sleeps = sc_client(transport)
    assert client.search_tracks("x") == []
    assert transport.json_calls == 2
    assert len(sleeps) == 1


def test_soundcloud_429_honours_retry_after() -> None:
    transport = ScTransport([sc(429, headers={"retry-after": "1"}), sc(200, {"collection": []})])
    client, sleeps = sc_client(transport)
    client.search_tracks("x")
    assert sleeps == [1.0]


def test_soundcloud_persistent_429_keeps_message_and_attempts() -> None:
    transport = ScTransport([sc(429)])
    client, _ = sc_client(transport, retries=3)
    with pytest.raises(ApiError) as exc:
        client.search_tracks("x")
    assert "частоту" in str(exc.value)
    assert transport.json_calls == 3


# --- SoundCloud: stream_location -------------------------------------------
def test_stream_location_retries_503_then_redirect() -> None:
    transport = ScTransport(resolve_items=[SCResponse(status=503), SCResponse(302, {"Location": CDN_URL})])
    client, sleeps = sc_client(transport)
    assert client.stream_location("1") == CDN_URL
    assert transport.resolve_calls == 2
    assert len(sleeps) == 1


def test_stream_location_retries_network_error_then_redirect() -> None:
    transport = ScTransport(
        resolve_items=[NetworkError("обрыв"), SCResponse(302, {"Location": CDN_URL})]
    )
    client, _ = sc_client(transport)
    assert client.stream_location("1") == CDN_URL
    assert transport.resolve_calls == 2


def test_stream_location_retries_429_with_retry_after() -> None:
    transport = ScTransport(
        resolve_items=[SCResponse(429, {"Retry-After": "2"}), SCResponse(302, {"Location": CDN_URL})]
    )
    client, sleeps = sc_client(transport)
    assert client.stream_location("1") == CDN_URL
    assert sleeps == [2.0]


def test_stream_location_persistent_503_keeps_error() -> None:
    transport = ScTransport(resolve_items=[SCResponse(status=503)])
    client, _ = sc_client(transport, retries=3)
    with pytest.raises(NetworkError) as exc:
        client.stream_location("1")
    assert "CDN SoundCloud ответил 503" in str(exc.value)
    assert transport.resolve_calls == 3


def test_stream_location_persistent_network_error_is_raised() -> None:
    transport = ScTransport(resolve_items=[NetworkError("обрыв")])
    client, _ = sc_client(transport, retries=2)
    with pytest.raises(NetworkError):
        client.stream_location("1")
    assert transport.resolve_calls == 2


def test_stream_location_does_not_retry_404() -> None:
    from neurowave.errors import TrackUnavailable

    transport = ScTransport(resolve_items=[SCResponse(status=404)])
    client, sleeps = sc_client(transport)
    with pytest.raises(TrackUnavailable):
        client.stream_location("1")
    assert transport.resolve_calls == 1 and sleeps == []


# --- Spotify ---------------------------------------------------------------
def test_spotify_network_error_then_200() -> None:
    transport = SpTransport([NetworkError("обрыв"), sp(200, {"devices": []})])
    client, sleeps = sp_client(transport)
    assert client.devices() == []
    assert transport.calls == 2 and len(sleeps) == 1


def test_spotify_429_then_200() -> None:
    transport = SpTransport([sp(429, headers={"Retry-After": "1"}), sp(200, {"devices": []})])
    client, sleeps = sp_client(transport)
    assert client.devices() == []
    assert transport.calls == 2
    assert sleeps == [1.0]


def test_spotify_persistent_429_keeps_message() -> None:
    transport = SpTransport([sp(429)])
    client, _ = sp_client(transport, retries=3)
    with pytest.raises(ApiError) as exc:
        client.pause()
    assert "Spotify ограничил частоту запросов: подождите и повторите" in str(exc.value)
    assert transport.calls == 3


def test_spotify_persistent_network_error_after_retries() -> None:
    transport = SpTransport([NetworkError("обрыв")])
    client, _ = sp_client(transport, retries=3)
    with pytest.raises(NetworkError):
        client.devices()
    assert transport.calls == 3


def test_spotify_401_refresh_happens_once() -> None:
    from neurowave.spotify.auth import SpotifyCredentials

    credentials = SpotifyCredentials(access_token="stale", refresh_token="ref", client_id="cid")
    transport = SpTransport(
        [sp(401), sp(200, {"access_token": "fresh", "expires_in": 3600}), sp(401)]
    )
    client = SpotifyClient(
        credentials=credentials, transport=transport, clock=lambda: 0.0, sleep=lambda _: None
    )
    from neurowave.errors import AuthError

    with pytest.raises(AuthError):
        client.devices()
    assert transport.calls == 3  # запрос, refresh, повтор — второго refresh нет


# --- общий бюджет -----------------------------------------------------------
def test_soundcloud_total_wait_capped_at_4s() -> None:
    for item in (sc(503), sc(429), NetworkError("x")):
        client, sleeps = sc_client(ScTransport([item]), retries=10)
        with pytest.raises((ApiError, NetworkError)):
            client.search_tracks("x")
        assert sum(sleeps) <= 4.0
    client, sleeps = sc_client(ScTransport(resolve_items=[SCResponse(status=503)]), retries=10)
    with pytest.raises(NetworkError):
        client.stream_location("1")
    assert sum(sleeps) <= 4.0


def test_spotify_total_wait_capped_at_4s() -> None:
    for item in (sp(503), sp(429), NetworkError("x")):
        client, sleeps = sp_client(SpTransport([item]), retries=10)
        with pytest.raises((ApiError, NetworkError)):
            client.devices()
        assert sum(sleeps) <= 4.0


def test_yandex_total_wait_capped_at_4s() -> None:
    from yandex_music.exceptions import NetworkError as YMNetworkError

    from neurowave.yandex.adapter import YandexMusicAdapter

    sleeps: list[float] = []
    adapter = YandexMusicAdapter(
        token="t", client=object(), retries=10, sleep=sleeps.append, rng=ZeroRng()
    )

    def always_fail():
        raise YMNetworkError("boom")

    with pytest.raises(NetworkError):
        adapter._call(always_fail)
    assert 0 < sum(sleeps) <= 4.0
