"""Состояние окна: размер, позиция, раздел. Без Qt."""

from .preferences import (
    UiPreferences,
    clamp_geometry,
    default_path,
    load_preferences,
    save_preferences,
)

__all__ = [
    "UiPreferences",
    "clamp_geometry",
    "default_path",
    "load_preferences",
    "save_preferences",
]
