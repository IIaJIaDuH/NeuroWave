"""Общие части транспорта: прогресс с перемоткой, кнопка ♥, ряд «назад / играть / вперёд».

Их используют плеер-бар, мини-плеер и раздел «Сейчас играет», поэтому логика
перемотки (D-01) и неизвестной длительности (D-06) живёт только здесь.
Состояние берётся из ``UiState``, команды идут через ``PlayerViewModel``.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QPaintEvent
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QStyle,
    QStyleOptionButton,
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

SLIDER_STYLE = f"""
QSlider::groove:horizontal {{ height: 3px; background: {colors.border}; border-radius: 1px; }}
QSlider::sub-page:horizontal {{ background: {colors.mint}; border-radius: 1px; }}
QSlider::sub-page:horizontal:disabled {{ background: {colors.border}; }}
QSlider::handle:horizontal {{ background: {colors.mint}; width: 8px; margin: -3px 0; border-radius: 4px; }}
QSlider::handle:horizontal:hover, QSlider::handle:horizontal:focus {{ background: {colors.ivory}; }}
QSlider::handle:horizontal:disabled {{ background: {colors.disabled}; }}
"""


def track_subtitle(snap: UiState) -> str:
    artists = snap.track.artists if snap.track is not None else ()
    return ", ".join(artists) or snap.subtitle or (f"Источник: {snap.quality}" if snap.quality else "")


class IconButton(QPushButton):
    """Кнопка рисует векторный знак, сохраняя текстовое представление действия."""

    def __init__(self, symbol: str, name: str, size: int = 34, *, primary: bool = False, glyph: str = "") -> None:
        super().__init__(glyph)
        self._appearance: tuple[str, str] | None = None
        self._color = colors.midnight if primary else colors.muted
        self._icon_size = 22 if primary else 19
        self.setObjectName("PrimaryButton" if primary else "IconButton")
        self.setFixedSize(size, size)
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
                border-radius: {size // 2}px; padding: 0; }}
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
        option = QStyleOptionButton()
        self.initStyleOption(option)
        option.text = ""
        painter = QStylePainter(self)
        try:
            painter.drawControl(QStyle.ControlElement.CE_PushButton, option)
        finally:
            painter.end()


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
        self.seek = QSlider(Qt.Orientation.Horizontal)
        self.seek.setRange(0, resolution)
        self.seek.setMinimumHeight(14)
        self.seek.setStyleSheet(SLIDER_STYLE)
        self.seek.setAccessibleName("Перемотка")
        self.time_label = QLabel("0:00 / 0:00")
        self.time_label.setObjectName("Muted")
        self.time_label.setStyleSheet(f"font-size: {colors.font_meta}px;")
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
        row.setSpacing(8)
        self.prev_button = IconButton("previous", "Предыдущий трек", size, glyph="⏮")
        self.play_button = IconButton("play", "Воспроизвести", play_size or size + 8, primary=True, glyph="▶")
        self.next_button = IconButton("next", "Следующий трек", size, glyph="⏭")
        for button in (self.prev_button, self.play_button, self.next_button):
            row.addWidget(button)
        self.prev_button.clicked.connect(lambda: guarded("Предыдущий", vm.previous))
        self.play_button.clicked.connect(lambda: guarded("Пауза", vm.toggle))
        self.next_button.clicked.connect(lambda: guarded("Следующий", vm.next))

    def update_state(self, snap: UiState) -> None:
        name = "Пауза" if snap.is_playing else "Воспроизвести"
        if self.play_button.accessibleName() == name:
            return
        self.play_button.setText("⏸" if snap.is_playing else "▶")
        self.play_button.set_symbol("pause" if snap.is_playing else "play")
        self.play_button.setAccessibleName(name)
        self.play_button.setToolTip(name)


__all__ = [
    "Guarded",
    "IconButton",
    "LikeButton",
    "LikePresentation",
    "ProgressControl",
    "TransportRow",
    "like_presentation",
    "track_subtitle",
]
