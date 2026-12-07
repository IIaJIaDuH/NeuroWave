"""Провайдер Spotify: каталог и пульт Spotify Connect (без потока)."""

from __future__ import annotations

from collections.abc import Mapping

from ..spotify import SpotifyAdapter
from ..spotify.auth import SpotifyCredentials
from .base import AuthKind, Capability, ProviderContext, ProviderInfo, ProviderSpec

SPOTIFY_INFO = ProviderInfo(
    id="spotify",
    title="Spotify",
    capabilities=frozenset({Capability.CATALOG, Capability.DELEGATED_PLAYBACK}),
    auth=AuthKind.API_TOKEN,
    implemented=True,
    cache_allowed=False,
    subscription="Premium",
    health_host="api.spotify.com",
    summary="Каталог и пульт Spotify Connect: звук остаётся в приложении Spotify",
    notes=(
        "Web API не отдаёт ссылку на поток, поэтому mpv не участвует и кеша нет. "
        "Управление воспроизведением требует Premium и активного устройства; "
        "Linux-SDK Spotify нет, поэтому включён только режим «пульт»."
    ),
)


def check_dependencies() -> list[tuple[str, bool, str]]:
    """Проверки для `doctor`: внешних пакетов не нужно."""
    return [
        (
            "spotify API",
            True,
            "стандартная библиотека; поток отдаёт только приложение Spotify",
        )
    ]


def parse_credentials(token: str, extras: Mapping[str, str | None]) -> str:
    """Ключ + refresh token/client id → строка для хранилища."""
    return SpotifyCredentials(
        access_token=token,
        refresh_token=(extras.get("refresh_token") or "").strip() or None,
        client_id=(extras.get("client_id") or "").strip() or None,
    ).to_storage()


def build(context: ProviderContext) -> SpotifyAdapter:
    return SpotifyAdapter(token=context.token)


SPOTIFY_SPEC = ProviderSpec(
    info=SPOTIFY_INFO,
    factory=build,
    dependency_check=check_dependencies,
    parse_credentials=parse_credentials,
)
