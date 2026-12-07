"""Spotify как «пульт»: каталог и управление Spotify Connect без потока.

Никакого извлечения аудио: поток остаётся в приложении Spotify, ядро только
командует устройством (`DELEGATED_PLAYBACK`). Сеть живёт в
:mod:`neurowave.providers.spotify.client` и подменяется транспортом в тестах.
"""

from .adapter import SpotifyAdapter, SpotifyDevice
from .client import HttpResponse, SpotifyClient, UrllibTransport
from .spec import (
    SPOTIFY_INFO,
    SPOTIFY_SPEC,
    build,
    check_dependencies,
    parse_credentials,
)

__all__ = [
    "HttpResponse",
    "SPOTIFY_INFO",
    "SPOTIFY_SPEC",
    "SpotifyAdapter",
    "SpotifyClient",
    "SpotifyDevice",
    "UrllibTransport",
    "build",
    "check_dependencies",
    "parse_credentials",
]
