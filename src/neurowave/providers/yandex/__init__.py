"""Провайдер «Яндекс Музыка»: регистрация (spec) и сервисный слой (adapter)."""

from .adapter import YandexMusicAdapter
from .spec import (
    YANDEX_INFO,
    YANDEX_MUSIC_MIN_VERSION,
    YANDEX_SPEC,
    _version_pair,
    build,
    check_dependencies,
    login,
)

__all__ = [
    "YANDEX_INFO",
    "YANDEX_MUSIC_MIN_VERSION",
    "YANDEX_SPEC",
    "YandexMusicAdapter",
    "_version_pair",
    "build",
    "check_dependencies",
    "login",
]
