"""Яндекс Музыка как провайдер: единственный, у кого сейчас есть поток в mpv."""

from __future__ import annotations

from typing import Callable

from .adapter import YandexMusicAdapter
from ..base import AuthKind, Capability, ProviderContext, ProviderInfo, ProviderSpec

YANDEX_INFO = ProviderInfo(
    id="yandex",
    title="Яндекс Музыка",
    capabilities=frozenset(
        {
            Capability.CATALOG,
            Capability.LIBRARY,
            Capability.PLAYLISTS,
            Capability.PERSONAL_RADIO,
            Capability.DIRECT_STREAM,
        }
    ),
    auth=AuthKind.OAUTH_DEVICE,
    implemented=True,
    subscription="Плюс",
    health_host="api.music.yandex.net",
    cover_hosts=frozenset({"avatars.yandex.net"}),
    logout_message="Токен удалён. Персональные данные больше не запрашиваются.",
    summary="«Моя волна», поиск, библиотека и playlists; поток играет mpv",
    notes=(
        "Неофициальный API: функции могут меняться. Lossless показывается только "
        "по фактическому кодеку потока."
    ),
)


#: Минимальная проверенная версия неофициальной библиотеки Яндекс Музыки:
#: контракт ошибок (404/400/429) в более старых версиях другой.
YANDEX_MUSIC_MIN_VERSION = (3, 2)


def _version_pair(value: object) -> tuple[int, int]:
    """Первые два числа версии; ``0.0``, если версия не распознана."""
    numbers: list[int] = []
    for chunk in str(value or "").split(".")[:2]:
        digits = "".join(char for char in chunk if char.isdigit())
        numbers.append(int(digits) if digits else 0)
    while len(numbers) < 2:
        numbers.append(0)
    return numbers[0], numbers[1]


def check_dependencies() -> list[tuple[str, bool, str]]:
    """Проверки для `doctor`: библиотека yandex-music и её версия."""
    try:
        import yandex_music
    except ImportError:
        return [("yandex-music", False, "pip install yandex-music")]
    version = getattr(yandex_music, "__version__", "") or ""
    minimum = ".".join(str(part) for part in YANDEX_MUSIC_MIN_VERSION)
    if version and _version_pair(version) < YANDEX_MUSIC_MIN_VERSION:
        return [
            (
                "yandex-music",
                False,
                f"версия {version}: нужна ≥ {minimum} — pip install -U yandex-music",
            )
        ]
    return [("yandex-music", True, version or "установлена")]


def build(context: ProviderContext) -> YandexMusicAdapter:
    """Адаптер для сессии. Токен берётся из хранилища провайдера."""
    return YandexMusicAdapter(token=context.token)


def login(context: ProviderContext, on_code: Callable[[str, str], None]) -> str:
    """OAuth Device Flow: вернуть токен, не показывая и не логируя его."""
    return YandexMusicAdapter().device_login(on_code)


YANDEX_SPEC = ProviderSpec(
    info=YANDEX_INFO, factory=build, login=login, dependency_check=check_dependencies
)
