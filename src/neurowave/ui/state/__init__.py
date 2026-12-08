"""Состояние окна: размер, позиция, раздел. Без Qt."""

from .preferences import (
    NOWPLAYING_MODES,
    UiPreferences,
    clamp_geometry,
    default_path,
    load_preferences,
    save_preferences,
)

__all__ = [
    "NOWPLAYING_MODES",
    "UiPreferences",
    "clamp_geometry",
    "default_path",
    "load_preferences",
    "save_preferences",
]
