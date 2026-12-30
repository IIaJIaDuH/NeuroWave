"""Знак NeuroWave. В малых кеглях оставляем только силуэт, очки и оголовье."""

from functools import lru_cache
from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

SIZES = (16, 32, 48, 64, 128, 256, 512)


def badge(size: int, mode: str = "app") -> str:
    lime = {"paused": "#afb995", "stopped": "#969b9f"}.get(mode, "#c3fc24")
    ink = "#101014"
    line = max(1.4, 80 / size)
    details = ""
    if size >= 32:
        details += f'<path d="M24 48h10l5 3M36 16l-6 6h6l-4 6" fill="none" stroke="{ink}" stroke-width="{line}"/>'
    if size >= 48:
        details += f'<path d="M9 30v10m46-10v10" stroke="{ink}" stroke-width="2"/>'
    if size >= 64:
        details += '<path d="M20 33h9l-4 5h-5zm16 0h9l-4 5h-5z" fill="#b188ff"/>'
    if size >= 128:
        details += '<path d="M23 34l-3 3m19-3-3 3M17 22v-5l5-3" stroke="white" opacity=".7" fill="none"/>'
    if size >= 256:
        details += '<path d="M27 19l4 3m-2-5 4 3m6 19 4-5" stroke="#416224"/>'
    if size >= 512:
        details += '<path d="M3 31Q4 5 32 4t29 27" stroke="#fff" opacity=".5" fill="none"/>'
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" viewBox="0 0 64 64">
    <path d="M2 27Q3 1 32 1t30 26v19H52L44 60H20L12 46H2Z" stroke="{ink}" stroke-width="2" fill="{ink}"/>
    <g fill="{lime}">
    <path d="M5 32V26Q7 4 32 4t27 22v6h-4Q55 9 32 9T9 32Z"/>
    <rect x="4" y="26" width="9" height="18" rx="3"/><rect x="51" y="26" width="9" height="18" rx="3"/>
    <path d="M16 21l5-6 9 3 9-3 9 5v23l-7 13H23l-7-13Z"/></g>
    <path d="M15 29l17 2 17-2-2 11-8 2-7-6-6 6-9-2Z" fill="{ink}"/>{details}</svg>"""


@lru_cache(maxsize=4)
def face_icon(mode: str = "app") -> QIcon:
    icon = QIcon()
    for size in SIZES:
        pix = QPixmap(size, size)
        pix.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pix)
        QSvgRenderer(badge(size, mode).encode()).render(painter)
        painter.end()
        icon.addPixmap(pix)
    return icon
