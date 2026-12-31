"""Общие части транспорта: прогресс с перемоткой, кнопка ♥, ряд «назад / играть / вперёд».

Их используют плеер-бар, мини-плеер и раздел «Сейчас играет», поэтому логика
перемотки (D-01) и неизвестной длительности (D-06) живёт только здесь.
Состояние берётся из ``UiState``, команды идут через ``PlayerViewModel``.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPaintEvent, QPainter, QPen, QRadialGradient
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
        self.length=0
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(20)
        self.setStyleSheet("""
            QSlider { background: transparent; }
            QSlider::groove:horizontal { height: 12px; background: transparent; }
            QSlider::handle:horizontal { width: 14px; margin: -3px 0; background: transparent; }
        """)

    def keyPressEvent(self,event):
        before=self.value()
        super().keyPressEvent(event)
        if self.value()!=before and self.length:
            self.sliderReleased.emit()

    def wheelEvent(self,event):
        before=self.value()
        super().wheelEvent(event)
        if self.value()!=before and self.length:
            self.sliderReleased.emit()

    def mouseMoveEvent(self,event):
        super().mouseMoveEvent(event)
        if self.length and self.isEnabled():
            from PySide6.QtWidgets import QToolTip
            pos=max(0.,min(1.,(event.position().x()-5)/max(1,self.width()-10)))
            QToolTip.showText(event.globalPosition().toPoint(), mmss(round(pos*self.length)),self)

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
                return
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            y = 10.0
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#050505"))
            p.drawRoundedRect(QRectF(lo - 2, y - 4, hi - lo + 4, 8), 3, 3)
            p.setBrush(QColor("#3b3b35"))
            p.drawRoundedRect(QRectF(lo, y - 1.5, hi - lo, 3), 1.5, 1.5)
            divisions = max(12, (hi - lo) // 12)
            for i in range(divisions + 1):
                x = lo + round((hi - lo) * i / divisions)
                p.fillRect(QRectF(x, y - 5, 1, 2.5), QColor("#5b594f"))
                if i % 4 == 0:
                    p.fillRect(QRectF(x, y + 5, 1, 4), QColor("#7a776b"))
            if self.isEnabled():
                start, stop = (marker, hi) if option.upsideDown else (lo, marker)
                p.setBrush(QColor(196, 247, 53, 42))
                p.drawRoundedRect(QRectF(start - 1, y - 6, stop - start + 2, 12), 5, 5)
                p.setBrush(ink)
                p.drawRoundedRect(QRectF(start, y - 2, stop - start, 4), 2, 2)
                spot = QPointF(marker + 0.5, y)
                grow = 1.0 if self.underMouse() or self.isSliderDown() else 0.0
                p.setBrush(QColor(196, 247, 53, 60))
                p.drawEllipse(spot, 9 + grow, 9 + grow)
                p.setBrush(QColor(colors.mint))
                p.drawEllipse(spot, 7 + grow, 7 + grow)
                p.setBrush(QColor("#20230f"))
                p.drawEllipse(spot, 5 + grow, 5 + grow)
                p.setBrush(QColor("#d9d8c8"))
                p.drawEllipse(spot, 3.4 + grow, 3.4 + grow)
            if self.hasFocus():
                p.setPen(QColor(colors.ivory))
                p.drawRect(self.rect().adjusted(0, 0, -1, -1))
        finally:
            p.end()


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
        self._icon_size = 22 if primary else 23 if symbol in {"previous", "next"} else 19
        self.setObjectName("PrimaryButton" if primary else "IconButton")
        # Wide transport keys recall the stop/play/skip bank of a physical deck.
        width = round(size * 1.16) if primary else round(size * 1.2) if symbol in {"previous", "next"} else size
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
            if primary:
                p.translate(box.center())
                r = box.height() / 2
                color = QColor(colors.mint if enabled else colors.steel)
                p.setPen(Qt.PenStyle.NoPen)
                if enabled:
                    halo = QRadialGradient(0, 0, r)
                    for at, alpha in ((0.72, 110), (0.86, 60), (1, 0)):
                        halo.setColorAt(at, QColor(196, 247, 53, alpha))
                    p.setBrush(halo)
                    p.drawEllipse(QPointF(), r, r)
                p.setBrush(QColor("#0a0c05"))
                p.drawEllipse(QPointF(), r - 3, r - 3)
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(QPen(QColor(colors.ivory) if self.hasFocus() else color, 1.7))
                p.drawEllipse(QPointF(), r - 3.6, r - 3.6)
                inner = r - (9.2 if pressed else 7.6)
                shine = QRadialGradient(0, -inner * 0.45, inner * 1.6)
                shine.setColorAt(0, color.lighter(126 if self.underMouse() else 114))
                shine.setColorAt(0.6, color.lighter(108 if self.underMouse() else 98))
                shine.setColorAt(1, color.darker(126))
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(shine)
                p.drawEllipse(QPointF(), inner, inner)
                radius = round(inner * 0.52)
                self.icon().paint(p, -radius, -radius, 2 * radius, 2 * radius)
                return
            if enabled and (self.underMouse() or pressed or self.hasFocus()):
                p.setPen(QPen(QColor(colors.mint if self.hasFocus() else "#5d701c"), 1.2))
                p.setBrush(QColor("#1b200c"))
                p.drawRoundedRect(box.adjusted(1, 1, -1, -1), 7, 7)
            key = box.translated(0, 1 if pressed else 0)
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

    def __init__(self, vm: PlayerViewModel, guarded: Guarded, resolution: int = 1000, *, split: bool = False) -> None:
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
        self.time_label.setStyleSheet(f"font-size: 14px; color: {colors.ivory};")
        self.time_label.setMinimumWidth(85)
        # Пульт: позиция слева, длительность справа, как на магнитофоне.
        self.passed = QLabel("0:00")
        self.passed.setStyleSheet(f"font-size: 15px; color: {colors.mint};")
        self.length = QLabel("0:00")
        self.length.setStyleSheet(f"font-size: 15px; color: {colors.muted};")
        self.time_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        if split:
            for label in (self.passed, self.length):
                label.setMinimumWidth(38)
                label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.time_label.setParent(self)
            self.time_label.hide()  # полная строка остаётся для подсказки и чтецов
            row.addWidget(self.passed)
            row.addWidget(self.seek, 1)
            row.addWidget(self.length)
        else:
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
        self.seek.length=self._length
        duration_text = mmss(snap.duration_ms if snap.duration_known else None)
        self.time_label.setText(f"{mmss(snap.position_ms)} / {duration_text}")
        self.passed.setText(mmss(snap.position_ms))
        self.length.setText(duration_text)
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
        self._presentation: LikePresentation | None = None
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
        if self._presentation == view:
            return
        self._presentation = view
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
