"""Общие части транспорта: прогресс с перемоткой, кнопка ♥, ряд «назад / играть / вперёд».

Их используют плеер-бар, мини-плеер и раздел «Сейчас играет», поэтому логика
перемотки (D-01) и неизвестной длительности (D-06) живёт только здесь.
Состояние берётся из ``UiState``, команды идут через ``PlayerViewModel``.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QLinearGradient, QPaintEvent, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QStyle,
    QStyleOptionButton,
    QStyleOptionSlider,
    QStylePainter,
    QWidget,
)

from ...domain import Track
from ..data.like_controller import LIKE_TITLE, PENDING_TEXT, UNLIKE_TITLE, LikeController
from ..data.likes import LikeStatus
from ..theme import DEEP_SPACE as colors
from ..timefmt import mmss
from ..viewmodel import PlayerViewModel, UiState
from .icons import icon

Guarded = Callable[[str, Callable[[], Any]], None]


class ConsoleSlider(QSlider):
    """A calibrated seek rail or segmented gain fader, using Qt's actual handle geometry.

    The ruler measures position, never implied audio intensity. Drag, keyboard,
    wheel and accessibility stay with QSlider, including inverted layouts.
    """

    def __init__(self, *, volume: bool = False) -> None:
        super().__init__(Qt.Orientation.Horizontal)
        self._volume = volume
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(20)
        self.setStyleSheet("""
            QSlider { background: transparent; }
            QSlider::groove:horizontal { height: 12px; background: transparent; }
            QSlider::handle:horizontal { width: 10px; margin: -3px 0; background: transparent; }
        """)

    def paintEvent(self, event: QPaintEvent) -> None:
        option = QStyleOptionSlider()
        self.initStyleOption(option)
        thumb = self.style().subControlRect(
            QStyle.ComplexControl.CC_Slider, option, QStyle.SubControl.SC_SliderHandle, self
        )
        p = QPainter(self)
        try:
            marker = thumb.center().x()
            lo = thumb.width() // 2
            hi = self.width() - lo - 1
            if hi <= lo:
                return
            ink = QColor(colors.mint if self.isEnabled() else colors.disabled)
            dim = QColor("#525B59")
            if self._volume:
                # Empty spaces between LED segments remain visible even at 100%.
                for x in range(lo, hi, 6):
                    lit = (x < marker) != option.upsideDown
                    p.fillRect(x, 6, min(4, hi - x), 9, ink if lit else dim)
            else:
                p.fillRect(lo, 12, hi - lo, 3, dim)
                if self.isEnabled():
                    start, stop = (marker, hi) if option.upsideDown else (lo, marker)
                    p.fillRect(start, 12, stop - start, 3, ink)
                divisions = max(10, (hi - lo) // 75 * 10)
                for i in range(divisions + 1):
                    x = lo + round((hi - lo) * i / divisions)
                    height = 7 if i % 10 == 0 else 4 if i % 5 == 0 else 2
                    p.fillRect(x, 9 - height, 1, height, dim)
            if self.isEnabled():
                pick = QColor(colors.ivory if not self.isSliderDown() else colors.mint)
                p.fillRect(marker - 3, 2, 6, 16, QColor(colors.midnight))
                p.fillRect(marker - 1, 2, 3, 16, pick)
                p.fillRect(marker - 3, 1, 7, 3, pick)
            if self.hasFocus():
                p.setPen(QColor(colors.ivory))
                p.drawRect(self.rect().adjusted(0, 0, -1, -1))
        finally:
            p.end()


def _deck_face(rect: QRectF, cut: float) -> QPainterPath:
    path = QPainterPath()
    path.moveTo(rect.left(), rect.top())
    path.lineTo(rect.right() - cut, rect.top())
    path.lineTo(rect.right(), rect.top() + cut)
    path.lineTo(rect.right(), rect.bottom())
    path.lineTo(rect.left(), rect.bottom())
    path.closeSubpath()
    return path


def track_subtitle(snap: UiState) -> str:
    artists = snap.track.artists if snap.track is not None else ()
    return ", ".join(artists) or snap.subtitle or (f"Источник: {snap.quality}" if snap.quality else "")


class IconButton(QPushButton):
    """Кнопка рисует векторный знак, сохраняя текстовое представление действия."""

    def __init__(self, symbol: str, name: str, size: int = 34, *, primary: bool = False, glyph: str = "") -> None:
        super().__init__(glyph)
        self._appearance: tuple[str, str] | None = None
        self._key = symbol in {"play", "previous", "next", "stop", "mini"}
        self._primary = primary
        self._color = colors.midnight if primary else colors.ivory if self._key else colors.muted
        self._icon_size = 22 if primary else 19
        self.setObjectName("PrimaryButton" if primary else "IconButton")
        # Wide transport keys recall the stop/play/skip bank of a physical deck.
        width = round(size * 1.85) if primary else round(size * 1.32) if symbol in {"previous", "next"} else size
        self.setFixedSize(width, size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(name)
        self.setToolTip(name)
        self.setIconSize(QSize(self._icon_size, self._icon_size))
        self.set_symbol(symbol)
        background = colors.mint if primary else "transparent"
        hover = "#D7FF87" if primary else colors.hover
        pressed = "#AEE343" if primary else colors.border
        self.setStyleSheet(f"""
            QPushButton {{ background: {background}; border: 1px solid transparent;
                border-radius: {colors.radius_button}px; padding: 0; }}
            QPushButton:hover {{ background: {hover}; }}
            QPushButton:pressed {{ background: {pressed}; }}
            QPushButton:checked {{ background: {colors.border}; }}
            QPushButton:focus {{ border: 1px solid {colors.mint}; }}
            QPushButton#PrimaryButton:focus {{ border: 2px solid {colors.ivory}; }}
        """)

    def set_symbol(self, symbol: str, color: str | None = None) -> None:
        appearance = symbol, color or self._color
        if appearance != self._appearance:
            self._appearance = appearance
            self.setIcon(icon(*appearance, self._icon_size))

    def paintEvent(self, event: QPaintEvent) -> None:
        if self._key:
            self._draw_key()
            return
        option = QStyleOptionButton()
        self.initStyleOption(option)
        option.text = ""
        painter = QStylePainter(self)
        try:
            painter.drawControl(QStyle.ControlElement.CE_PushButton, option)
        finally:
            painter.end()

    def _draw_key(self) -> None:
        p = QPainter(self)
        try:
            p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
            enabled = self.isEnabled()
            pressed, primary = self.isDown() and enabled, self._primary
            box = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
            cut = 8.0 if primary else 3.0
            p.fillPath(_deck_face(box, cut), QColor("#080A09"))
            key = box.adjusted(1, 3 if pressed else 1, -1, -2 if pressed else -4)
            face = _deck_face(key, cut)
            top = QColor(colors.mint if primary else "#3D4343")
            if not enabled:
                top = QColor(colors.hover)
            elif self.underMouse():
                top = top.lighter(116)
            if pressed:
                top = top.darker(119)
            gradient = QLinearGradient(0, key.top(), 0, key.bottom())
            gradient.setColorAt(0, top)
            gradient.setColorAt(1, top.darker(110 if primary else 132))
            p.fillPath(face, gradient)
            edge = "#9BC647" if primary else "#4C5351"
            highlight = "#E6FFAC" if primary else "#666B69"
            p.setPen(QPen(QColor(edge if enabled else colors.border), 1))
            p.drawPath(face)
            p.fillRect(QRectF(key.left(), key.top(), key.width() - cut, 1), QColor(highlight if enabled else colors.border))
            if self.hasFocus():
                p.setPen(QPen(QColor(colors.ivory if primary else colors.mint), 1.7))
                p.drawPath(face)
            size = self._icon_size
            x, y = key.center().x() - size / 2, key.center().y() - size / 2
            mode = QIcon.Mode.Normal if enabled else QIcon.Mode.Disabled
            self.icon().paint(p, QRect(round(x), round(y), size, size), Qt.AlignmentFlag.AlignCenter, mode)
        finally:
            p.end()


class ProgressControl(QWidget):
    """Ползунок перемотки и подпись «позиция / длительность».

    Неизвестная или нулевая длительность: ``--:--``, ползунок выключен, а
    отпускание не шлёт ложный ``seek(0)`` (D-06). ``resolution`` — число шагов
    ползунка; значение влияет только на точность, но не на логику.
    """

    def __init__(self, vm: PlayerViewModel, guarded: Guarded, resolution: int = 1000) -> None:
        super().__init__()
        self.setObjectName("Transparent")
        self._vm = vm
        self._guarded = guarded
        self._dragging = False
        self._seekable = False
        self._length = 0
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        self.seek = ConsoleSlider()
        self.seek.setRange(0, resolution)
        self.seek.setAccessibleName("Перемотка")
        self.time_label = QLabel("0:00 / 0:00")
        self.time_label.setObjectName("Muted")
        self.time_label.setStyleSheet(f"font: bold 12px 'DejaVu Sans Mono'; color: {colors.ivory};")
        self.time_label.setMinimumWidth(85)
        self.time_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self.seek, 1)
        row.addWidget(self.time_label)
        self.seek.sliderPressed.connect(self._pressed)
        self.seek.sliderReleased.connect(self._released)

    def _pressed(self) -> None:
        self._dragging = True

    def _released(self) -> None:
        self._dragging = False
        # Длительность неизвестна или нулевая: перемотка недоступна, и
        # отпускание ползунка не должно отправлять ложный seek(0).
        if not self._seekable or self._length <= 0:
            return
        target = int(self.seek.value() * self._length / self.seek.maximum())
        self._guarded("Перемотка", lambda: self._vm.seek(target))

    def update_state(self, snap: UiState) -> None:
        seekable = snap.duration_known and snap.duration_ms > 0
        self._seekable = seekable
        self._length = snap.duration_ms if seekable else 0
        duration_text = mmss(snap.duration_ms if snap.duration_known else None)
        self.time_label.setText(f"{mmss(snap.position_ms)} / {duration_text}")
        self.seek.setEnabled(seekable)
        if not self._dragging:
            self.seek.blockSignals(True)
            self.seek.setValue(int(snap.progress * self.seek.maximum()))
            self.seek.blockSignals(False)


@dataclass(frozen=True)
class LikePresentation:
    """Как показать ♥ для трека: глиф, имя действия, доступность и подсказка."""

    glyph: str
    name: str
    enabled: bool
    tooltip: str


def like_presentation(likes: LikeController | None, track: Track | None) -> LikePresentation:
    """♥ только для подтверждённого сервисом лайка; пока ответа нет, вид прежний."""
    if track is None or likes is None:
        return LikePresentation(
            "♡", LIKE_TITLE, False, "Нет текущего трека" if likes is not None else LIKE_TITLE
        )
    view = likes.view(track)
    allowed, reason = likes.can_like(track)
    name = UNLIKE_TITLE if likes.next_op(track) == "unlike" else LIKE_TITLE
    if view.status is LikeStatus.PENDING:
        tip = PENDING_TEXT
    elif view.status is LikeStatus.FAILED:
        tip = f"{view.message.rstrip('.')}. Нажмите, чтобы повторить."
    else:
        tip = name if allowed else reason
    return LikePresentation("♥" if view.liked is True else "♡", name, allowed, tip)


class LikeButton(IconButton):
    """Кнопка ♥ текущего трека через ``LikeController``."""

    def __init__(self, likes: LikeController | None, size: int = 32) -> None:
        super().__init__("heart", LIKE_TITLE, size, glyph="♡")
        self._likes = likes
        self._track: Track | None = None
        self.clicked.connect(self._on_click)
        self.refresh_like()
        if likes is not None:
            # Подписка снимается при удалении виджета; лямбда сам виджет не держит.
            self.destroyed.connect(likes.on_change(self.refresh_like))

    def set_track(self, track: Track | None) -> None:
        self._track = track
        if track is not None and self._likes is not None:
            self._likes.seed((track,))
        self.refresh_like()

    def _on_click(self) -> None:
        track, likes = self._track, self._likes
        if track is not None and likes is not None:
            likes.toggle(track)

    def refresh_like(self) -> None:
        view = like_presentation(self._likes, self._track)
        self.setText(view.glyph)
        self.set_symbol("heart-fill" if view.glyph == "♥" else "heart", colors.mint if view.glyph == "♥" else None)
        self.setAccessibleName(view.name)
        self.setEnabled(view.enabled)
        self.setToolTip(view.tooltip)


class TransportRow(QWidget):
    """«Предыдущий / Играть-Пауза / Следующий» для мини-плеера и «Сейчас играет»."""

    def __init__(self, vm: PlayerViewModel, guarded: Guarded, size: int = 36, play_size: int | None = None) -> None:
        super().__init__()
        self.setObjectName("Transparent")
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(3)
        self.prev_button = IconButton("previous", "Предыдущий трек", size, glyph="⏮")
        self.play_button = IconButton("play", "Воспроизвести", play_size or size + 8, primary=True, glyph="▶")
        self.next_button = IconButton("next", "Следующий трек", size, glyph="⏭")
        for button in (self.prev_button, self.play_button, self.next_button):
            row.addWidget(button)
        self.prev_button.clicked.connect(lambda: guarded("Предыдущий", vm.previous))
        self.play_button.clicked.connect(lambda: guarded("Пауза", vm.toggle))
        self.next_button.clicked.connect(lambda: guarded("Следующий", vm.next))

    def update_state(self, snap: UiState) -> None:
        # Без трека Play нечего запускать: кнопка выключена, а не ошибка.
        self.play_button.setEnabled(snap.track is not None)
        name = "Пауза" if snap.is_playing else "Воспроизвести"
        if self.play_button.accessibleName() == name:
            self.play_button.setToolTip(name if snap.track is not None else "Очередь пуста")
            return
        self.play_button.setText("⏸" if snap.is_playing else "▶")
        self.play_button.set_symbol("pause" if snap.is_playing else "play")
        self.play_button.setAccessibleName(name)
        self.play_button.setToolTip(name if snap.track is not None else "Очередь пуста")


__all__ = [
    "ConsoleSlider",
    "Guarded",
    "IconButton",
    "LikeButton",
    "LikePresentation",
    "ProgressControl",
    "TransportRow",
    "like_presentation",
    "track_subtitle",
]
