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
from math import pi, sin
from random import Random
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
    QRadialGradient,
    QLinearGradient,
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
    ("#0E0830", "#7923C6", "#FF8FE7"),
    ("#020E22", "#006E97", "#67FFE9"),
    ("#090F20", "#215CA6", "#FF9660"),
    ("#1E051A", "#CA2158", "#FFD781"),
    ("#150C2B", "#9D296B", "#EF8ABE"),
    ("#02141B", "#167666", "#DFFF96"),
    ("#110928", "#4A41C9", "#9DEBFF"),
    ("#1B102A", "#A3522C", "#FFCA78"),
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
    if physical <= 220:
        _PLACEHOLDERS[cache_key] = canvas
        if len(_PLACEHOLDERS) > MEMORY_LIMIT:
            _PLACEHOLDERS.popitem(last=False)
    return canvas


def _paint_art(painter: QPainter, key: str) -> None:
    """Миниатюрные пейзажи для треков без обложки. Положение света и рельеф зависят от ключа."""
    seed = blake2b(key.encode(), digest_size=8).digest()
    rng = Random(seed)
    dark, dusk, light = map(QColor, _PALETTES[seed[0] % len(_PALETTES)])
    kind = seed[1] % 4
    sky = QLinearGradient(0, 10, 0, 94)
    for stop, color in [(0, dark), (0.49, dusk), (0.62, light), (0.9, dark)]:
        sky.setColorAt(stop, color)
    painter.fillRect(QRectF(0, 0, 100, 100), sky)
    painter.setPen(Qt.PenStyle.NoPen)
    for _ in range(53):
        painter.fillRect(
            QRectF(rng.random() * 100, rng.random() * 53, 0.52, 0.52), QColor(255, 255, 255, rng.randrange(40, 220))
        )
    x, y = rng.randrange(29, 72), rng.randrange(35, 51)
    pos = QPointF(x, y)
    radius = rng.randrange(10, 23)
    halo = QRadialGradient(pos, radius * 2)
    halo.setColorAt(0, light)
    faint = QColor(light)
    faint.setAlpha(0)
    halo.setColorAt(1, faint)
    painter.fillRect(QRectF(0, 0, 100, 100), halo)
    # Дополнительные композиции для разных альбомов одного исполнителя.
    motif = seed[2] % 7
    if motif in (1, 5):
        painter.setPen(QPen(light, 0.75))
        for row in range(24):
            wave = QPainterPath(QPointF(0, 30 + row * 2))
            for step in range(81):
                u = step / 80
                height = 13 * sin(pi * u) ** 2 * (sin(15 * u + row * 0.25) + 0.5 * sin(41 * u + row * 0.48))
                wave.lineTo(100 * u, 30 + row * 2 + height)
            painter.drawPath(wave)
        return
    painter.setBrush(light)
    painter.drawEllipse(pos, radius, radius)
    if motif == 2:
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for i in range(8):
            painter.setPen(QPen(dark if i % 2 else light, 1))
            painter.save()
            painter.translate(x, y)
            painter.rotate(22 * i)
            painter.drawEllipse(QPointF(0, 0), 42, 12)
            painter.restore()
        return
    if kind == 0:
        painter.setBrush(dark)
        painter.drawEllipse(pos, radius - 1.5, radius - 1.5)
    if kind == 1:
        for i in range(6):
            painter.fillRect(QRectF(x - radius, y + 3 * i, radius * 2, 0.55 + i * 0.3), dusk)
    if kind == 2:
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(light, 0.38))
        for i in (5, 9, 19):
            painter.drawEllipse(pos, radius + i, radius + i)
        painter.setPen(Qt.PenStyle.NoPen)
    for layer in range(4):
        base = 60 + layer * 7
        path = QPainterPath(QPointF(-1, 101))
        phase = rng.uniform(0, 2 * pi)
        for i in range(-1, 103):
            high = base + sin(phase + i * 0.11) * 6 + sin(i * 0.28 + phase) * 2.3 - rng.uniform(0, 2.3)
            path.lineTo(i, high)
        path.lineTo(102, 101)
        shade = QColor(dark)
        shade.setAlpha(105 + layer * 50)
        painter.fillPath(path, shade)
    if kind in (1, 3) and seed[3] % 7 != 5:
        for i in range(0, 100, 4):
            h = rng.randrange(6, 23) + abs(x - i) * 0.25
            painter.fillRect(QRectF(i, 78 - h, 4, 25 + h), dark)
            for j in range(int(h / 2)):
                if rng.random() < 0.36:
                    painter.fillRect(QRectF(i + 1, 79 - h + 2 * j, 1.6, 0.55), light)
    else:
        sea = QLinearGradient(0, 67, 0, 94)
        sea.setColorAt(0, dusk)
        sea.setColorAt(1, dark)
        painter.fillRect(QRectF(0, 67, 100, 34), sea)
        for i in range(48):
            width = rng.uniform(1, 10)
            painter.setOpacity(0.65 - i / 80)
            painter.fillRect(QRectF(x + rng.gauss(0, 4) - width / 2, 67 + i * 0.38, width, 0.45), light)
        painter.setOpacity(1)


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
