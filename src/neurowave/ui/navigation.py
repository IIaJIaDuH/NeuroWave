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
    Section("wave", "Моя волна", "music", "≈", True),
    Section("search", "Поиск", "music", "⌕", True),
    Section("library", "Медиатека", "music", "▤", True),
    Section("favorites", "Избранное", "music", "♥", True),
    Section("playlists", "Плейлисты", "music", "☰", True),
    Section("queue", "Очередь", "music", "≡", True),
    Section("nowplaying", "Сейчас играет", "music", "♪", True),
    Section("podcasts", "Подкасты", "music", "◉", False, "после беты"),
    Section("soundlab", "Sound Lab", "tools", "♬", True),
    Section("usb", "USB Mixtape", "tools", "⏏", False, "UI-06"),
    Section("franky", "DJ Franky", "tools", "☺", False, "UI-08"),
    Section("settings", "Настройки", "tools", "⚙", False, "UI-09"),
)

def stage_text(item: Section) -> str:
    """«на этапе UI-09» или «после беты»: для подсказок и заглушек."""
    return f"на этапе {item.stage}" if item.stage.startswith("UI") else item.stage


_BY_ID = {item.id: item for item in SECTIONS}


def section(section_id: str) -> Section:
    """Раздел по id; неизвестный id даёт главную."""
    return _BY_ID.get(section_id, _BY_ID[HOME])
