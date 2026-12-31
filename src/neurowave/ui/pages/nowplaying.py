"""Раздел «Сейчас играет» с режимами Minimal, Album Focus и DJ Franky.

Режимы Minimal (крупные название и исполнитель) и Album Focus (обложка 400×400
и приглушённый фон по среднему цвету картинки; без обложки — заглушка и текст
«нет обложки»). Транспорт и прогресс (общие с плеер-баром,
``components/transport.py``). В полном экране рамка окна скрыта, а элементы
управления прячутся через ``IdleHider`` и возвращаются по движению мыши или
клавише. Часы и интервал таймера задаёт вызывающий код, поэтому тесты
не ждут секунд. Команды идут только через методы ``PlayerViewModel``.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QEvent, QObject, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFontMetrics, QLinearGradient, QPainter, QResizeEvent
from PySide6.QtWidgets import QSizePolicy, QButtonGroup, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ..components import skin
from ..components.cover import COVER_SIZE_LARGE, CoverService, CoverView
from ..components.elided import ElidedLabel
from ..components.plate import Plate, cached
from ..components.vinyl import Vinyl
from ..components.deck_queue import DeckQueue
from ..components.spectrum import AnalyzerCard
from ..components.transport import Guarded, LikeButton, ProgressControl, TransportRow
from ..data.like_controller import LikeController
from ..data.shell_policy import IdleHider
from ..state import NOWPLAYING_MODES, UiPreferences
from ..theme import DEEP_SPACE
from ..viewmodel import PlayerViewModel, UiState

IDLE_MS = 3000
TICK_MS = 250
ENTER_TEXT = "⛶ Полный экран"
EXIT_TEXT = "Выйти из полноэкранного режима (Esc)"
#: Режим → (подпись, причина недоступности); у доступного режима причины нет.
MODES: dict[str, tuple[str, str]] = {
    "minimal": ("Minimal", ""),
    "album": ("Album Focus", ""),
    "spectrum": ("Спектр", ""),
    "franky": ("Franky", ""),
}
MODE_TIPS = {
    "minimal": "Крупные название и исполнитель",
    "album": "Крупная обложка трека",
    "spectrum": "Спектр на 32 или 64 полосы, пик и RMS двух каналов",
    "franky": "DJ Franky 2.0 · мимика и движение в ритм музыки",
}
NO_COVER_TEXT = "нет обложки"
ALBUM_SIDE = 520
ALBUM_MIN_SIDE = 160
ALBUM_OVERHEAD = 216  # всё остальное по высоте: шапка, подписи, управление, отступы
BACKDROP_MIX = 0.22  # доля цвета обложки в фоне: фон остаётся тёмным
_ACTIVITY = (QEvent.Type.MouseMove, QEvent.Type.MouseButtonPress, QEvent.Type.KeyPress)


def _monotonic_ms() -> int:
    return int(time.monotonic() * 1000)


class _Stage(QWidget):
    """Стол проигрывателя. Подписи держатся у нижнего края поверх диска."""

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("Transparent")
        self.captions: QWidget | None = None
        self.rail: QWidget | None = None

    def place(self) -> None:
        if self.captions is None or self.rail is None:
            return
        width = self.width() - (self.rail.width() + 3 if not self.rail.isHidden() else 0)
        height = self.captions.sizeHint().height()
        self.captions.setGeometry(0, self.height() - height, width, height)
        self.captions.raise_()

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        self.place()

    def paintEvent(self, event) -> None:
        with QPainter(self) as p:
            p.drawPixmap(0, 0, cached(self, f"stage{self.rail is not None and self.rail.isHidden()}", self._draw))

    def _draw(self, p: QPainter) -> None:
        side = self.rail.width() + 3 if self.rail is not None and not self.rail.isHidden() else 0
        r = QRectF(0, 0, self.width() - side, self.height())
        skin.metal(p, r)
        p.fillRect(r, QColor(0, 0, 0, 105))
        skin.nine(p, "plate", r)


class _Fade(QWidget):
    """Затемнение под названием, чтобы белый текст читался поверх пластинки."""

    def paintEvent(self, event) -> None:
        with QPainter(self) as p:
            shade = QLinearGradient(0, 0, 0, self.height())
            shade.setColorAt(0, QColor(8, 9, 9, 0))
            shade.setColorAt(0.45, QColor(8, 9, 9, 165))
            shade.setColorAt(1, QColor(8, 9, 9, 225))
            p.fillRect(self.rect().adjusted(9, 0, -9, -7), shade)


class NowPlayingPage(QWidget):
    """Страница раздела; сама же и её виджет (``widget`` — для единообразия со страницами)."""

    def __init__(
        self,
        vm: PlayerViewModel,
        guarded: Guarded,
        likes: LikeController | None,
        prefs: UiPreferences,
        on_fullscreen: Callable[[bool], None] | None = None,
        idle_ms: int = IDLE_MS,
        tick_ms: int = TICK_MS,
        clock: Callable[[], int] | None = None,
        covers: CoverService | None = None,
        external_transport: bool = False,
    ) -> None:
        super().__init__()
        self._vm = vm
        self._likes = likes
        self.franky: Any = None
        self._prefs = prefs
        self._on_fullscreen = on_fullscreen
        self._clock = clock if clock is not None else _monotonic_ms
        self._hider = IdleHider(idle_ms)
        self._track: Any = None
        self._fullscreen = False
        self._external_transport = external_transport
        self._album_on = False
        self._mode = "minimal"
        self.backdrop_color: QColor | None = None
        self.setObjectName("NowPlaying")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        root = QVBoxLayout(self)
        root.setContentsMargins(5, 4, 5, 3)
        root.setSpacing(4)

        # --- шапка: режимы и кнопка полного экрана -------------------------
        self.header = QWidget()
        self.header.setObjectName("Transparent")
        header = QHBoxLayout(self.header)
        header.setContentsMargins(8, 0, 8, 0)
        header.setSpacing(2)
        self.modes = Plate()
        self.modes.setFixedHeight(42)
        tabs = QHBoxLayout(self.modes)
        tabs.setContentsMargins(20, 5, 20, 5)
        tabs.setSpacing(4)
        header.addWidget(self.modes)
        self.mode_buttons: dict[str, QPushButton] = {}
        group = QButtonGroup(self)
        group.setExclusive(True)
        # Включён может быть только готовый режим; остальное в файле — Minimal.
        saved = prefs.nowplaying_mode if prefs.nowplaying_mode in NOWPLAYING_MODES else "minimal"
        active = saved if not MODES[saved][1] else "minimal"
        for mode, (label, reason) in MODES.items():
            button = QPushButton(label)
            button.setCheckable(True)
            button.setObjectName("NowPlayingMode")
            button.setAccessibleName(label)
            ready = not reason
            button.setEnabled(ready)
            if not ready:
                button.setText(f"{label} · скоро")
                button.setAccessibleName(f"{label} — скоро")
                button.setStyleSheet(f"color: {DEEP_SPACE.disabled};")
            button.setToolTip(reason or MODE_TIPS.get(mode, label))
            bold_font = button.font()
            bold_font.setBold(True)
            bold_font.setPixelSize(DEEP_SPACE.font_body)
            button.setMinimumWidth(QFontMetrics(bold_font).horizontalAdvance(button.text()) + 28)
            button.setChecked(mode == active)
            self.mode_buttons[mode] = button
            group.addButton(button)
            tabs.addWidget(button)
        for mode in ("minimal", "album", "spectrum", "franky"):
            self.mode_buttons[mode].toggled.connect(lambda checked, name=mode: self._on_mode_toggled(name, checked))
        header.addStretch(1)
        self.fullscreen_button = QPushButton(ENTER_TEXT)
        self.fullscreen_button.setAccessibleName("Полный экран")
        self.fullscreen_button.setToolTip("Полный экран (F11)")
        self.fullscreen_button.clicked.connect(self._toggle_fullscreen)
        header.addWidget(self.fullscreen_button)
        root.addWidget(self.header)
        self.mode_note = QLabel("F11 — полный экран")
        self.mode_note.setObjectName("Muted")
        root.addWidget(self.mode_note)
        self.mode_note.hide()
        self.stage = _Stage()
        self.vinyl = Vinyl(260, request_size=COVER_SIZE_LARGE, service=covers, arm=True)
        # Автономное демо портрета может работать без модели плеера.
        self.scope = AnalyzerCard(vm, stage=True) if vm is not None else QWidget()
        if isinstance(self.scope, AnalyzerCard):
            self.scope.attach(prefs)
        self.stage.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
        vinyl_layout = QHBoxLayout(self.stage)
        vinyl_layout.setContentsMargins(0, 0, 0, 0)
        vinyl_layout.setSpacing(3)
        deck = QVBoxLayout()
        deck.setSpacing(0)
        deck.addWidget(self.vinyl, 1, Qt.AlignmentFlag.AlignCenter)
        vinyl_layout.addLayout(deck, 1)
        self.upcoming = DeckQueue(vm, guarded, covers)
        self.upcoming.hide()
        vinyl_layout.addWidget(self.upcoming)
        # Название лежит на сцене поверх нижнего края диска.
        self.captions = _Fade(self.stage)
        self.captions.setObjectName("Transparent")
        self.captions.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        words = QVBoxLayout(self.captions)
        words.setContentsMargins(24, 22, 24, 14)
        words.setSpacing(1)
        self.big_title = ElidedLabel("NeuroWave")
        self.big_title.setStyleSheet("font-size: 40px; font-weight: bold;")
        self.big_note = ElidedLabel("")
        self.big_note.setStyleSheet(f"font-size: 19px; color: {DEEP_SPACE.mint};")
        for line in (self.big_title, self.big_note):
            line.setTextFormat(Qt.TextFormat.PlainText)
            line.setAlignment(Qt.AlignmentFlag.AlignCenter)
            words.addWidget(line)
        self.chips = ElidedLabel("")
        self.chips.setObjectName("Muted")
        self.chips.setAlignment(Qt.AlignmentFlag.AlignCenter)
        words.addWidget(self.chips)
        self.stage.captions = self.captions
        self.stage.rail = self.upcoming
        root.addWidget(self.stage, 20)
        root.addWidget(self.scope, 16)

        # --- центр: обложка (Album Focus), название и исполнитель ----------------
        root.addStretch(0)
        self.album_cover = CoverView(ALBUM_SIDE, request_size=COVER_SIZE_LARGE, service=covers, radius=12)
        self.album_cover.setAccessibleName("Обложка текущего трека")
        self.album_cover.setStyleSheet("font-size: 96px;")
        self.album_cover.changed.connect(self._sync_album)
        root.addWidget(self.album_cover, 0, Qt.AlignmentFlag.AlignHCenter)
        self.no_cover_note = QLabel(NO_COVER_TEXT)
        self.no_cover_note.setObjectName("Muted")
        self.no_cover_note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        root.addWidget(self.no_cover_note)
        self.title = ElidedLabel("NeuroWave")
        self.title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.title.setStyleSheet(f"font-size: {DEEP_SPACE.font_title + 12}px; font-weight: 600;")
        self.subtitle = ElidedLabel("")
        self.subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.subtitle.setObjectName("Muted")
        self.subtitle.setStyleSheet(f"font-size: {DEEP_SPACE.font_title}px;")
        root.addWidget(self.title)
        root.addWidget(self.subtitle)
        self.status = ElidedLabel("")
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status.setObjectName("Muted")
        root.addWidget(self.status)
        root.addStretch(0)

        # --- управление: прячется в полном экране -------------------------------------
        self.controls = QWidget()
        self.controls.setObjectName("Transparent")
        controls = QVBoxLayout(self.controls)
        controls.setContentsMargins(0, 0, 0, 0)
        controls.setSpacing(12)
        buttons = QHBoxLayout()
        buttons.setSpacing(12)
        self.like_button = LikeButton(likes, size=40)
        self.transport = TransportRow(vm, guarded, size=44)
        self.prev_button = self.transport.prev_button
        self.play_button = self.transport.play_button
        self.next_button = self.transport.next_button
        buttons.addStretch(1)
        buttons.addWidget(self.like_button)
        buttons.addWidget(self.transport)
        buttons.addStretch(1)
        controls.addLayout(buttons)
        # Большой ползунок: шаг мельче, чем у плеер-бара (0…10000 вместо 0…1000).
        self.progress = ProgressControl(vm, guarded, resolution=10_000)
        controls.addWidget(self.progress)
        root.addWidget(self.controls)

        # --- скрытие управления по бездействию -------------------------------------------
        self._timer = QTimer(self)
        self._timer.setInterval(tick_ms)
        self._timer.timeout.connect(self.tick)
        for widget in (self, *self.findChildren(QWidget)):
            widget.setMouseTracking(True)
            widget.installEventFilter(self)
        self._apply_mode(active)
        self.controls.setVisible(not self._external_transport)

    @property
    def widget(self) -> QWidget:
        return self

    # --- данные -----------------------------------------------------------------------
    def update_state(self, snap: UiState) -> None:
        self._track = snap.track
        if self.vinyl.isVisible():
            self.vinyl.show_track(snap.track)
            if self.upcoming.isVisible():
                self.upcoming.refresh(snap, self._prefs.franky_reduced or getattr(self._vm, "franky_reduced_motion", False))
        self.vinyl.drive(
            snap.is_playing, self._prefs.franky_reduced or getattr(self._vm, "franky_reduced_motion", False)
        )
        if isinstance(self.scope, AnalyzerCard) and self.scope.isVisible():
            self.scope.update_state(snap)
        if self.franky is not None:
            self.franky.snapshot(snap)
        if self._album_on:
            self.album_cover.show_track(snap.track)
        self.like_button.set_track(snap.track)
        self.title.set_full_text(snap.title)
        self.big_title.set_full_text(snap.title)
        self.big_note.set_full_text(snap.subtitle)
        genre = snap.track.genre if snap.track is not None else ""
        self.chips.set_full_text("   •   ".join(part for part in (genre, snap.quality, snap.profile_name) if part))
        self.subtitle.set_full_text(snap.subtitle or ("Источник: " + snap.quality if snap.quality else ""))
        self.transport.update_state(snap)
        self.progress.update_state(snap)

    def show_status(self, text: str, *, error: bool = False) -> None:
        """Строка статуса видна и в полном экране: ошибки не прячутся вместе с управлением."""
        duplicate_track = not error and (text == "Играет" or text.startswith("Играет · "))
        self.status.set_full_text("" if duplicate_track else text)
        self.status.setVisible(not duplicate_track and bool(text))
        self.status.setObjectName("StatusError" if error else "Muted")
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)

    def _on_mode_toggled(self, mode: str, checked: bool) -> None:
        if checked:
            self._prefs.nowplaying_mode = mode
            self._apply_mode(mode)

    def _apply_mode(self, mode: str) -> None:
        """Создать панель Франки только при первом выборе режима."""
        if mode == "franky" and self.franky is None:
            from neurowave.franky.panel import FrankyPanel

            self.franky = FrankyPanel(self._vm, self._likes, self._prefs, self)
            root = self.layout()
            assert isinstance(root, QVBoxLayout)
            root.insertWidget(root.indexOf(self.title), self.franky, 3)
            for target in (self.franky, *self.franky.findChildren(QWidget)):
                target.setMouseTracking(True)
                target.installEventFilter(self)
        if self.franky is not None:
            self.franky.setVisible(mode == "franky")
            layout = self.layout()
            assert layout is not None
            layout.setSpacing(7 if mode == "franky" else 8)
            self.mode_note.hide()
        self.stage.setVisible(mode == "minimal")
        self.scope.setVisible(mode == "spectrum")
        self._mode = mode
        self._show_words()
        self._album_on = mode == "album"
        self.album_cover.setVisible(self._album_on)
        if self._album_on:
            self.album_cover.show_track(self._track)
            self._fit_album()
        self._sync_album()
        self.update()

    def _show_words(self) -> None:
        """Проигрыватель подписан на самой сцене, кабина без подписи, остальным режимам нужны строки снизу."""
        below = self._fullscreen if self._mode == "franky" else self._mode != "minimal"
        self.title.setVisible(below)
        self.subtitle.setVisible(below)

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if self._album_on:
            with QPainter(self) as p:
                p.drawPixmap(0, 0, cached(self, "album", self._album_case))
        if self._album_on and self.album_cover.state == "image":
            with QPainter(self) as p:
                pix = self.album_cover.pixmap().scaled(
                    self.size(),
                    Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                    Qt.TransformationMode.SmoothTransformation,
                )
                p.setOpacity(0.16)
                p.drawPixmap((self.width() - pix.width()) // 2, (self.height() - pix.height()) // 2, pix)

    def _album_case(self, p: QPainter) -> None:
        top = 50 if not self.header.isHidden() else 4
        r = QRectF(5, top, self.width() - 10, self.height() - top - 3)
        skin.metal(p, r)
        p.fillRect(r, QColor(0, 0, 0, 105))
        skin.nine(p, "plate", r)

    def _sync_album(self) -> None:
        """Текст «нет обложки» и приглушённый фон по состоянию обложки."""
        state = self.album_cover.state
        missing = self._album_on and state in ("empty", "failed")
        self.no_cover_note.setVisible(missing)
        color = self.album_cover.average_color() if self._album_on else None
        self._set_backdrop(color)

    def _set_backdrop(self, color: QColor | None) -> None:
        if color is None:
            if self.backdrop_color is not None:
                self.backdrop_color = None
                self.setStyleSheet("")
            return
        base = QColor(DEEP_SPACE.midnight)
        mixed = QColor(
            round(base.red() * (1 - BACKDROP_MIX) + color.red() * BACKDROP_MIX),
            round(base.green() * (1 - BACKDROP_MIX) + color.green() * BACKDROP_MIX),
            round(base.blue() * (1 - BACKDROP_MIX) + color.blue() * BACKDROP_MIX),
        )
        if self.backdrop_color is None or self.backdrop_color.rgb() != mixed.rgb():
            self.backdrop_color = mixed
            self.setStyleSheet(f"#NowPlaying {{ background-color: {mixed.name()}; }}")

    def _fit_album(self) -> None:
        """Обложка до 400×400, но не выше, чем позволяет окно (минимум 160)."""
        side = max(ALBUM_MIN_SIDE, min(ALBUM_SIDE, self.height() - ALBUM_OVERHEAD))
        self.album_cover.set_side(side)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._fit_deck()
        if self._album_on:
            self._fit_album()

    def _fit_deck(self) -> None:
        rail = self.width() >= 830 and self.height() >= 500 and self._external_transport and not self._fullscreen
        self.upcoming.setVisible(rail)
        self.stage.place()
        # Заголовок заходит на нижний край диска, поэтому сцене отдаётся почти вся высота.
        head = 60 + (130 if self._fullscreen or not self._external_transport else 0)
        wide = self.width() - (330 if rail else 24)
        self.vinyl.set_side(max(120, min(self.height() - head, round(wide * 0.714), 900)))

    # --- полный экран ------------------------------------------------------------------
    def _toggle_fullscreen(self) -> None:
        if self._on_fullscreen is not None:
            self._on_fullscreen(not self._fullscreen)

    def set_fullscreen(self, on: bool) -> None:
        """Вызывает окно после входа/выхода; страница лишь прячет и возвращает управление."""
        self._fullscreen = on
        self._fit_deck()
        self._show_words()
        self.fullscreen_button.setText(EXIT_TEXT if on else ENTER_TEXT)
        if on:
            self._hider.poke(self._clock())
            self._timer.start()
        else:
            self._timer.stop()
        self._show_controls(True)

    def _show_controls(self, visible: bool) -> None:
        self.controls.setVisible(visible and (self._fullscreen or not self._external_transport))
        self.header.setVisible(visible)
        showing_franky = self.franky is not None and not self.franky.isHidden()
        self.mode_note.hide()
        if showing_franky:
            self.franky.show_controls(visible)
        if visible:
            self.unsetCursor()
        else:
            self.setCursor(Qt.CursorShape.BlankCursor)

    def tick(self) -> None:
        """Раз в ``tick_ms`` в полном экране: спрятать управление, если давно не трогали."""
        if not self._fullscreen:
            self._show_controls(True)
            return
        self._show_controls(self._hider.visible(self._clock()))

    def poke(self) -> None:
        """Движение мыши или клавиша: вернуть управление и отсчитывать паузу заново."""
        if self._fullscreen:
            self._hider.poke(self._clock())
            self._show_controls(True)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        if event.type() in _ACTIVITY:
            self.poke()
        return False

    def shutdown(self) -> None:
        self._timer.stop()
        if self.franky is not None:
            self.franky.shutdown()


__all__: list[Any] = ["MODES", "NowPlayingPage"]
