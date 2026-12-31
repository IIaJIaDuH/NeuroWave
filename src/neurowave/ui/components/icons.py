"""Vector icons shared by the desktop UI."""

from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

_HEART = "M12 20.5 4.5 13a4.6 4.6 0 0 1 6.5-6.5l1 1 1-1a4.6 4.6 0 0 1 6.5 6.5Z"
_PATHS = {
    "home": "M3 10.5 12 3l9 7.5M5.5 9v11.5h13V9M10 20.5V15h4v5.5",
    "wave": "M2 12h3l2-4 3 10 4-12 3 6h5",
    "library": "M21 12a9 9 0 1 0-18 0 9 9 0 0 0 18 0Zm-5 0a4 4 0 1 0-8 0 4 4 0 0 0 8 0Zm-3.4 0a.6.6 0 1 0-1.2 0 .6.6 0 0 0 1.2 0Z",
    "grid": "M4 4h6v6H4Zm10 0h6v6h-6ZM4 14h6v6H4Zm10 0h6v6h-6Z",
    "list": "M4 6h.1M4 12h.1M4 18h.1M9 6h11M9 12h11M9 18h11",
    "bolt": "M13.5 2 5 13.5h5.5L9 22l9-12.5h-5.8Z",
    "face": "M6 4h12v11l-3 5H9l-3-5ZM9 11h1.5m3 0H15m-5.5 5h5",
    "playlists": "M4 6h.1M4 12h.1M4 18h.1M9 6h11M9 12h11M9 18h11",
    "queue": "M4 6h16M4 11h16M4 16h10M17 16l4 2.5-4 2.5Z",
    "nowplaying": "M4 20V13M8 20V8M12 20V11M16 20V5M20 20V10",
    "podcasts": "M9 19l-1-6h8l-1 6a3 3 0 0 1-6 0ZM7 15a8 8 0 1 1 10 0M12 10a1.5 1.5 0 1 0 0-3 1.5 1.5 0 0 0 0 3Z",
    "soundlab": "M9 3h6M10 3v6L4.5 18.5A1.7 1.7 0 0 0 6 21h12a1.7 1.7 0 0 0 1.5-2.5L14 9V3M7.5 14.5h9",
    "usb": "M12 21V3m-3 3 3-3 3 3m-3 10-5-3v-3m5 8 5-3v-3M5 7h4v3H5Zm12 5a1.5 1.5 0 1 0 0-3 1.5 1.5 0 0 0 0 3Z",
    "play": "M7 4.5v15L20 12Z",
    "pause": "M8.5 5v14m7-14v14",
    "next": "M5 5v14l10-7Z M19 5v14",
    "previous": "M19 5v14L9 12Z M5 5v14",
    "stop": "M6 6h12v12H6Z",
    "mini": "M3 5h18v14H3Zm10 8h5v3h-5Z",
    "expand": "M3 9V3h6m6 0h6v6m0 6v6h-6m-6 0H3v-6",
    "collapse": "M3 9h6V3m6 0v6h6m0 6h-6v6m-6 0v-6H3",
    "heart": _HEART,
    "heart-fill": _HEART,
    "volume": "M3 9h4l5-4v14l-5-4H3Zm12 0a4 4 0 0 1 0 6m2.5-8.5a7.5 7.5 0 0 1 0 11",
    "mute": "M3 9h4l5-4v14l-5-4H3Zm13 1 4 4m0-4-4 4",
    "headphones": "M4 13v-2a8 8 0 0 1 16 0v2M4 12h2.5L8 13.5v5L6.5 20H4l-1-1v-6Zm16 0h-2.5L16 13.5v5l1.5 1.5H20l1-1v-6Z",
    "settings": (
        "m10 3-.8 2.2-1.7 1-2.3-.4-2 3.4 1.5 1.8v2l-1.5 1.8 2 3.4 2.3-.4 1.7 1 .8 2.2h4"
        "l.8-2.2 1.7-1 2.3.4 2-3.4-1.5-1.8v-2l1.5-1.8-2-3.4-2.3.4-1.7-1L14 3Z"
        "M15 12a3 3 0 1 0-6 0 3 3 0 0 0 6 0Z"
    ),
    "shuffle": "M3 6h2c4.5 0 6.5 12 11 12h5m-3-3 3 3-3 3M3 18h2c1.7 0 2.9-1.8 4-4m4-4c1-2 2-4 4-4h4m-3-3 3 3-3 3",
    "repeat": "M4 12V8a3 3 0 0 1 3-3h13m-3-3 3 3-3 3M20 12v4a3 3 0 0 1-3 3H4m3-3-3 3 3 3",
    "more": "M4 12h.1m7.9 0h.1m7.9 0h.1",
    "search": "M16.5 10a6.5 6.5 0 1 0-13 0 6.5 6.5 0 0 0 13 0Zm-1.9 4.6 5 5",
    "clock": "M21 12a9 9 0 1 0-18 0 9 9 0 0 0 18 0Zm-9-5v5l3 2",
    "up": "m6 15 6-6 6 6",
    "down": "m6 9 6 6 6-6",
    "check": "m4 12 5 5L20 6",
    "close": "m6 6 12 12M18 6 6 18",
    "minus": "M5 12h14",
    "alert": "M12 4 2.5 20h19ZM12 10v4.5m0 2.7v.1",
    "plus": "M12 5v14M5 12h14",
    "refresh": "M20 9a8 8 0 0 0-14-3L3 9m0-5v5h5m-4 6a8 8 0 0 0 14 3l3-3m0 5v-5h-5",
    "back": "m10 6-6 6 6 6m-6-6h16",
    "forward": "m14 6 6 6-6 6m6-6H4",
    "music": "M10 17V6l10-2v11m-10 2c0 2-5 3-5 .5S10 15 10 17Zm10-2c0 2-5 3-5 .5S20 13 20 15Z",
    "trash": "M4 6h16M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7",
    "pin": "m15 3 6 6-3 1-3 3-1 4-7-7 4-1 3-3ZM10.5 13.5 4 20",
    "brand": "M2.5 17 7.5 7l4.5 10 4.5-10L21.5 7",
}
_FILLED = {"play", "stop", "heart-fill", "bolt"}
_DENSITIES = (1, 1.25, 1.5, 1.75, 2, 2.5, 3)


@lru_cache(maxsize=128)
def _render_icon(name: str, color: str, size: int) -> QIcon:
    glyph = _PATHS[name]
    fill = color if name in _FILLED else "none"
    stroke = 2.5 if name in {"brand", "more", "pause"} else 1.8
    svg = QSvgRenderer(
        QByteArray(
            (
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
                f'<path d="{glyph}" fill="{fill}" stroke="{color}" stroke-width="{stroke}" '
                'stroke-linecap="round" stroke-linejoin="round"/></svg>'
            ).encode()
        )
    )
    result = QIcon()
    for density in _DENSITIES:
        pixels = round(size * density)
        pixmap = QPixmap(pixels, pixels)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        svg.render(painter)
        painter.end()
        pixmap.setDevicePixelRatio(density)
        result.addPixmap(pixmap)
    return result


def icon(name: str, color: str = "#F7F7FA", size: int = 20) -> QIcon:
    """Return a themed icon with rasterizations for standard display densities."""
    return QIcon(_render_icon(name, QColor(color).name(), size))
