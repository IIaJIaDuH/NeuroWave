"""Разделы окна NeuroWave: порядок и названия из FRONTEND-SPEC, раздел 2. Без Qt."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Section:
    id: str
    title: str
    group: str  # "music" | "tools"
    icon: str  # короткий символ для свёрнутой панели
    ready: bool  # есть ли настоящая страница в этом этапе
    stage: str = ""  # где появится, если не ready: "UI-02", "UI-03", ...


HOME = "home"

SECTIONS: tuple[Section, ...] = (
    Section("home", "Главная", "music", "⌂", True),
    Section("wave", "Моя волна", "music", "≈", False, "UI-02"),
    Section("search", "Поиск", "music", "⌕", False, "UI-02"),
    Section("library", "Медиатека", "music", "▤", False, "UI-02"),
    Section("favorites", "Избранное", "music", "♥", False, "UI-02"),
    Section("playlists", "Плейлисты", "music", "☰", False, "UI-02"),
    Section("podcasts", "Подкасты", "music", "◉", False, "UI-02"),
    Section("soundlab", "Sound Lab", "tools", "♬", True),
    Section("usb", "USB Mixtape", "tools", "⏏", False, "UI-06"),
    Section("franky", "DJ Franky", "tools", "☺", False, "UI-08"),
    Section("settings", "Настройки", "tools", "⚙", False, "UI-09"),
)

_BY_ID = {item.id: item for item in SECTIONS}


def section(section_id: str) -> Section:
    """Раздел по id; неизвестный id даёт главную."""
    return _BY_ID.get(section_id, _BY_ID[HOME])
