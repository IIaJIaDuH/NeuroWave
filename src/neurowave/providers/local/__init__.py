"""Провайдер локальных файлов: регистрация (spec) и адаптер без сети и DRM."""

from .adapter import LocalMusicAdapter, default_root
from .spec import LOCAL_INFO, LOCAL_SPEC, build, check_dependencies

__all__ = [
    "LOCAL_INFO",
    "LOCAL_SPEC",
    "LocalMusicAdapter",
    "build",
    "check_dependencies",
    "default_root",
]
