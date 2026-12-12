"""Обложки в окне: сервис загрузки с памятью и виджет ``CoverView`` (UI-02d).

Путь обложки: адрес из ``Track.cover_url`` → :class:`CoverService` ставит
запрос в :class:`~neurowave.ui.data.loader.Loader` (ключ ``cover:<url>``) →
рабочий поток зовёт ``CoverFetcher.fetch`` (сеть, диск) → байты возвращаются
в GUI-поток → ``QPixmap.loadFromData`` → память (LRU) → сигнал ``ready`` →
виджеты и таблица перерисовываются. Сетевых и дисковых вызовов в GUI-потоке
нет; ``QPixmap`` создаётся только здесь, из байтов, в GUI-потоке.

Пока оригинал недоступен, виджет показывает абстрактный рисунок, связанный
с ключом трека. Размер обложки сохраняется при загрузке и при отказе.
"""

from __future__ import annotations

import time
from collections import OrderedDict
from collections.abc import Callable
from hashlib import blake2b
from typing import Any, Protocol

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QGuiApplication,
    QPaintEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import QLabel

from neurowave.domain import Track

from ..data.covers import cover_url_for
from ..data.loader import Loader, LoadResult
from ..data.page_state import PageStatus
from ..theme import DEEP_SPACE

COVER_SIZE_SMALL = 200  # плеер-бар, мини-плеер, таблицы
COVER_SIZE_LARGE = 400  # Album Focus
MEMORY_LIMIT = 200  # картинок в памяти
MAX_SIDE = 512  # крупнее в памяти не держим
FAIL_RETRY_S = 60.0  # столько отказ считается свежим: повторного запроса нет
MAX_FAILED = 1000
KEY_PREFIX = "cover:"
PLACEHOLDER = "♪"

STATE_EMPTY = "empty"  # у трека нет обложки (или загружать нечем)
STATE_LOADING = "loading"
STATE_IMAGE = "image"
STATE_FAILED = "failed"  # обложка есть, но загрузить или показать не вышло


class Fetcher(Protocol):
    def fetch(self, url: str) -> bytes | None: ...


def decode_cover(data: bytes) -> QPixmap | None:
    """Байты → ``QPixmap`` (только GUI-поток). Пустое или битое — ``None``."""
    if not data:
        return None
    pixmap = QPixmap()
    if not pixmap.loadFromData(data) or pixmap.isNull():
        return None
    if max(pixmap.width(), pixmap.height()) > MAX_SIDE:
        pixmap = pixmap.scaled(
            MAX_SIDE, MAX_SIDE, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
        )
    return pixmap


def _device_ratio() -> float:
    screen = QGuiApplication.primaryScreen()
    return float(screen.devicePixelRatio()) if screen is not None else 1.0


def _rounded(canvas: QPixmap, radius: float) -> QPainter:
    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    path = QPainterPath()
    width = canvas.width() / canvas.devicePixelRatio()
    height = canvas.height() / canvas.devicePixelRatio()
    path.addRoundedRect(QRectF(0, 0, width, height), radius, radius)
    painter.setClipPath(path)
    return painter


def render_cover(source: QPixmap, side: int, radius: int) -> QPixmap:
    """Квадрат ``side``×``side`` со скруглёнными углами; картинка заполняет его, лишнее обрезается."""
    ratio = _device_ratio()
    physical = max(1, round(side * ratio))
    scaled = source.scaled(
        physical,
        physical,
        Qt.AspectRatioMode.KeepAspectRatioByExpanding,
        Qt.TransformationMode.SmoothTransformation,
    )
    canvas = QPixmap(physical, physical)
    canvas.setDevicePixelRatio(ratio)
    canvas.fill(Qt.GlobalColor.transparent)
    painter = _rounded(canvas, radius)
    painter.drawPixmap(
        round((physical - scaled.width()) / 2 / ratio), round((physical - scaled.height()) / 2 / ratio), scaled
    )
    painter.end()
    return canvas


_PLACEHOLDERS: OrderedDict[tuple[str, int, int, float], QPixmap] = OrderedDict()
_PALETTES = (
    ("#E3DCCE", "#201E1D", "#FA5229"),
    ("#146351", "#E6E4C9", "#F7B25D"),
    ("#D94F39", "#262527", "#F3DDC3"),
    ("#CEE1D4", "#24477F", "#F05524"),
    ("#232230", "#C5B3E4", "#FB806F"),
    ("#D9AA49", "#211E24", "#EEE2C8"),
    ("#263342", "#9AC6CD", "#E8DDC6"),
    ("#9A282C", "#EDD29A", "#1B1B21"),
)


def placeholder_pixmap(side: int, radius: int, key: str = "") -> QPixmap:
    """Абстрактная обложка; ключ трека определяет палитру и композицию."""
    ratio = _device_ratio()
    cache_key = (key, side, radius, ratio)
    cached = _PLACEHOLDERS.get(cache_key)
    if cached is not None:
        _PLACEHOLDERS.move_to_end(cache_key)
        return cached
    physical = max(1, round(side * ratio))
    canvas = QPixmap(physical, physical)
    canvas.setDevicePixelRatio(ratio)
    canvas.fill(Qt.GlobalColor.transparent)
    painter = _rounded(canvas, radius)
    try:
        painter.scale(side / 100, side / 100)
        _paint_art(painter, key)
    finally:
        painter.end()
    if side <= 96:
        _PLACEHOLDERS[cache_key] = canvas
        if len(_PLACEHOLDERS) > MEMORY_LIMIT:
            _PLACEHOLDERS.popitem(last=False)
    return canvas


def _paint_art(painter: QPainter, key: str) -> None:
    """Procedural two-ink record sleeves; no downloads and no per-frame work."""
    palette, layout, phase, tilt = blake2b(key.encode(), digest_size=4).digest()
    paper, ink, accent = map(QColor, _PALETTES[palette % len(_PALETTES)])
    painter.fillRect(QRectF(0, 0, 100, 100), paper)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.save()
    painter.translate(50, 50)
    painter.rotate((tilt % 4) * 90)
    style = (layout + phase + tilt) % 5
    if style == 0:
        # Die-cut spindle and offset concentric grooves.
        center = QPointF(18, 8)
        painter.setBrush(ink)
        painter.drawEllipse(center, 55, 55)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(paper, 1.4))
        for r in range(25, 54, 5):
            painter.drawEllipse(center, r, r)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(accent)
        painter.drawEllipse(center, 20, 20)
        painter.setBrush(paper)
        painter.drawEllipse(center, 3, 3)
    elif style == 1:
        # A hard-edged sun rising through opaque slats.
        painter.setBrush(accent)
        painter.drawEllipse(QPointF(6, -6), 35, 35)
        for i in range(7):
            painter.fillRect(QRectF(-50, -6 + 8 * i, 100, 1.6 + i), ink)
    elif style == 2:
        # Repeated, overprinted half-discs.
        for row in range(3):
            for col in range(3):
                painter.setBrush(accent if col + 3 * row == phase % 9 else ink)
                cell = QRectF(-47 + 32 * col, -47 + 32 * row, 31, 31)
                painter.drawPie(cell, (row - col) * 90 * 16, 240 * 16)
    elif style == 3:
        painter.rotate(29)
        for i in range(7):
            painter.fillRect(QRectF(-61 + i * 18, -76, 10, 152), ink)
        painter.setBrush(accent)
        painter.drawEllipse(QPointF(0, 0), 24, 24)
    else:
        painter.rotate(45)
        for i in range(7):
            side = 113 - 13 * i
            painter.fillRect(QRectF(-side / 2, -side / 2, side, side), ink if i % 2 == 0 else paper)
        painter.fillRect(QRectF(-12, -12, 24, 24), accent)
    painter.restore()


def average_color(pixmap: QPixmap) -> QColor:
    """Средний цвет картинки (сжатие до одного пикселя)."""
    image = pixmap.toImage().scaled(
        1, 1, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation
    )
    return image.pixelColor(0, 0)


class CoverService(QObject):
    """Загрузка обложек через ``Loader`` и память декодированных картинок.

    ``request(url)`` не блокирует: ставит загрузку и возвращается. Повторный
    запрос того же адреса, пока загрузка идёт или картинка в памяти, нового
    запроса не создаёт. Отказ помнится ``FAIL_RETRY_S`` секунд. Без
    ``fetcher`` (нет шлюза) запросов нет вообще — только заглушки.
    """

    #: Загрузка адреса закончилась (картинка в памяти или отказ).
    ready = Signal(str)

    def __init__(
        self,
        loader: Loader,
        fetcher: Fetcher | None,
        limit: int = MEMORY_LIMIT,
        clock: Callable[[], float] = time.monotonic,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._loader = loader
        self._fetcher = fetcher
        self._limit = max(1, int(limit))
        self._clock = clock
        self._images: OrderedDict[str, QPixmap] = OrderedDict()
        self._pending: set[str] = set()
        self._failed: dict[str, float] = {}

    @property
    def enabled(self) -> bool:
        return self._fetcher is not None

    @property
    def pending_count(self) -> int:
        return len(self._pending)

    def peek(self, url: str) -> QPixmap | None:
        """Картинка из памяти (освежает запись) или ``None``; ничего не загружает."""
        pixmap = self._images.get(url)
        if pixmap is not None:
            self._images.move_to_end(url)
        return pixmap

    def status(self, url: str) -> str:
        if url in self._images:
            return STATE_IMAGE
        if url in self._pending:
            return STATE_LOADING
        if self._is_fresh_failure(url):
            return STATE_FAILED
        return STATE_EMPTY

    def request(self, url: str) -> bool:
        """Поставить загрузку, если она нужна; ``True`` — запрос действительно создан."""
        fetcher = self._fetcher
        if fetcher is None or url in self._images or url in self._pending or self._is_fresh_failure(url):
            if url in self._images:
                self._images.move_to_end(url)
            return False
        self._pending.add(url)
        # Сеть и диск — только внутри этой лямбды, в рабочем потоке загрузчика.
        self._loader.request(
            KEY_PREFIX + url,
            lambda: _as_items(fetcher.fetch(url)),
            "загрузить обложку",
        )
        return True

    def handles(self, key: str) -> bool:
        return key.startswith(KEY_PREFIX)

    def apply(self, result: LoadResult) -> None:
        """Результат загрузчика (GUI-поток): байты → ``QPixmap`` → память → ``ready``."""
        url = result.key.removeprefix(KEY_PREFIX)
        self._pending.discard(url)
        pixmap: QPixmap | None = None
        if result.state.status is PageStatus.READY and result.state.items:
            data = result.state.items[0]
            if isinstance(data, (bytes, bytearray)):
                pixmap = decode_cover(bytes(data))
        if pixmap is None:
            self._remember_failure(url)
        else:
            self._failed.pop(url, None)
            self._images[url] = pixmap
            self._images.move_to_end(url)
            while len(self._images) > self._limit:
                self._images.popitem(last=False)
        self.ready.emit(url)

    def _is_fresh_failure(self, url: str) -> bool:
        stamp = self._failed.get(url)
        return stamp is not None and self._clock() - stamp < FAIL_RETRY_S

    def _remember_failure(self, url: str) -> None:
        self._failed[url] = self._clock()
        while len(self._failed) > MAX_FAILED:
            self._failed.pop(next(iter(self._failed)))


def _as_items(data: bytes | None) -> list[bytes]:
    """Результат загрузчика — набор; ``bytes`` сам по себе был бы набором чисел."""
    return [data] if data else []


class CoverView(QLabel):
    """Обложка фиксированного размера с абстрактным рисунком до загрузки.

    Размер не меняется ни при загрузке, ни при отказе. Ответ для прежнего
    трека игнорируется: виджет помнит только адрес нынешнего.
    """

    #: Состояние (``state``) изменилось.
    changed = Signal()

    def __init__(
        self,
        side: int,
        request_size: int = COVER_SIZE_SMALL,
        service: CoverService | None = None,
        radius: int = DEEP_SPACE.radius_button,
        parent: Any = None,
    ) -> None:
        super().__init__(PLACEHOLDER, parent)
        self.setObjectName("Cover")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setAccessibleName("Обложка трека")
        self.setFixedSize(side, side)
        self._side = side
        self._radius = radius
        self._request_size = request_size
        self._service: CoverService | None = None
        self._url: str | None = None
        self._track_key = ""
        self._placeholder: QPixmap | None = None
        self._source: QPixmap | None = None
        self._state = STATE_EMPTY
        if service is not None:
            self.set_service(service)

    @property
    def state(self) -> str:
        return self._state

    @property
    def side(self) -> int:
        return self._side

    def set_service(self, service: CoverService | None) -> None:
        if self._service is not None:
            self._service.ready.disconnect(self._on_ready)
        self._service = service
        self._url = None
        if service is not None:
            service.ready.connect(self._on_ready)

    def show_track(self, track: Track | None) -> None:
        """Обложка трека; вызывается каждый кадр, при том же адресе ничего не делает."""
        url = cover_url_for(track.cover_url if track is not None else None, self._request_size)
        key = track.key if track is not None else ""
        if url == self._url and key == self._track_key:
            return
        self._track_key = key
        self._placeholder = None
        self._url = url
        service = self._service
        if url is None or service is None:
            self._set_placeholder(STATE_EMPTY)
            return
        pixmap = service.peek(url)
        if pixmap is not None:
            self._set_image(pixmap)
            return
        service.request(url)
        self._set_placeholder(service.status(url))

    def set_side(self, side: int) -> None:
        """Сменить размер (Album Focus подгоняется под окно)."""
        side = max(1, int(side))
        if side == self._side:
            return
        self._side = side
        self._placeholder = None
        self.setFixedSize(side, side)
        if self._state == STATE_IMAGE and self._source is not None:
            self._set_image(self._source)

    def average_color(self) -> QColor | None:
        return average_color(self._source) if self._state == STATE_IMAGE and self._source is not None else None

    def _on_ready(self, url: str) -> None:
        if url != self._url or self._service is None:
            return  # ответ про прежний трек
        pixmap = self._service.peek(url)
        if pixmap is not None:
            self._set_image(pixmap)
        else:
            self._set_placeholder(STATE_FAILED)

    def _set_image(self, source: QPixmap) -> None:
        self._source = source
        self.setText("")
        self.setPixmap(render_cover(source, self._side, self._radius))
        self._set_state(STATE_IMAGE)

    def _set_placeholder(self, state: str) -> None:
        self._source = None
        self.clear()
        self.setText(PLACEHOLDER)
        self._set_state(state)
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        if self._source is not None:
            super().paintEvent(event)
            return
        if self._placeholder is None:
            self._placeholder = placeholder_pixmap(self._side, self._radius, self._track_key)
        painter = QPainter(self)
        try:
            painter.drawPixmap(0, 0, self._placeholder)
        finally:
            painter.end()

    def _set_state(self, state: str) -> None:
        self._state = state
        self.changed.emit()


__all__ = [
    "COVER_SIZE_LARGE",
    "COVER_SIZE_SMALL",
    "CoverService",
    "CoverView",
    "average_color",
    "decode_cover",
    "placeholder_pixmap",
    "render_cover",
]
