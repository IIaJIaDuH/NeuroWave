"""Мини-плеер 420×160 (UI-05).

Отдельное окно ``Qt.Tool``: обложка (заглушка, пока её нет), название и исполнитель (обрезка с
подсказкой), «назад / играть / вперёд», ♥ и прогресс. Прогресс, перемотка и ♥
общие с плеер-баром (``components/transport.py``). Команды идут только через
методы ``PlayerViewModel``; положение и «поверх окон» хранятся в ``UiPreferences``.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QCloseEvent, QGuiApplication, QMoveEvent
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout

from .components.cover import CoverService
from .components.elided import ElidedLabel,TrackLabel
from .components.knob import Knob
from .components.plate import Plate
from .components.vinyl import Vinyl
from .components.transport import Guarded, IconButton, LikeButton, ProgressControl, TransportRow, track_subtitle
from .data.like_controller import LikeController
from .state import UiPreferences, clamp_geometry
from .theme import DEEP_SPACE as colors
from .viewmodel import PlayerViewModel, UiState

WIDTH = 420
HEIGHT = 160
TITLE = "NeuroWave — мини-плеер"
PIN_TIP = "Поверх всех окон"
RESTORE_TIP = "Вернуть главное окно"


class MiniPlayer(Plate):
    """Компактное окно управления воспроизведением."""

    def __init__(
        self,
        vm: PlayerViewModel,
        guarded: Guarded,
        likes: LikeController | None,
        prefs: UiPreferences,
        on_restore: Callable[[], None],
        stylesheet: str = "",
        covers: CoverService | None = None,
    ) -> None:
        super().__init__(None, self._flags(prefs.mini_pinned))
        self._vm = vm
        self._prefs = prefs
        self._on_restore = on_restore
        self._silent = False
        self.setWindowTitle(TITLE)
        self.setObjectName("MiniPlayer")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedSize(WIDTH, HEIGHT)
        self.setStyleSheet(f"""{stylesheet}
            #MiniPlayer {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                stop:0 #262A2A, stop:0.55 {colors.panel}, stop:1 {colors.midnight}); }}
        """)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 11, 20, 11)
        root.setSpacing(7)

        top = QHBoxLayout()
        top.setSpacing(11)
        self.cover = Vinyl(56, service=covers, radius=3)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        self.title = TrackLabel("NeuroWave")
        self.title.setStyleSheet("font-size: 18px; font-weight: 700;")
        self.subtitle = ElidedLabel("")
        self.subtitle.setObjectName("Muted")
        self.subtitle.setStyleSheet("font-size: 12px;")
        texts.addStretch(1)
        texts.addWidget(self.title)
        texts.addWidget(self.subtitle)
        texts.addStretch(1)
        self.error_badge = QLabel("⚠")
        self.error_badge.setObjectName("StatusError")
        self.error_badge.setAccessibleName("Ошибка команды")
        self.error_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.error_badge.setFixedSize(24, 24)
        self.error_badge.setStyleSheet(
            f"color: {colors.error}; background: #361F1F; border-radius: 12px; font-size: 13px;"
        )
        self.error_badge.setVisible(False)
        self.like_button = LikeButton(likes)
        top.addWidget(self.cover)
        top.addLayout(texts, 1)
        top.addWidget(self.error_badge)
        top.addWidget(self.like_button)
        self.volume=Knob("Громкость",40,reset=None)
        self.volume.setRange(0,130)
        self.volume.valueChanged.connect(lambda n: guarded("Громкость",lambda:vm.set_volume(n)))
        self.readout=QLabel()
        self.readout.setObjectName("Muted")
        top.addWidget(self.volume)
        top.addWidget(self.readout)
        root.addLayout(top)

        middle = QHBoxLayout()
        middle.setSpacing(8)
        self.pin_button = IconButton("pin", PIN_TIP, size=32, glyph="⤒")
        self.pin_button.setCheckable(True)
        self.pin_button.setChecked(prefs.mini_pinned)
        self.pin_button.set_symbol("pin", colors.mint if prefs.mini_pinned else None)
        self.pin_button.toggled.connect(self.set_pinned)
        self.transport = TransportRow(vm, guarded, size=32, play_size=42)
        self.prev_button = self.transport.prev_button
        self.play_button = self.transport.play_button
        self.next_button = self.transport.next_button
        self.restore_button = IconButton("expand", RESTORE_TIP, size=32, glyph="⤢")
        self.restore_button.clicked.connect(self.close)
        middle.addWidget(self.pin_button)
        middle.addStretch(1)
        middle.addWidget(self.transport)
        middle.addStretch(1)
        middle.addWidget(self.restore_button)
        root.addLayout(middle)

        self.progress = ProgressControl(vm, guarded)
        root.addWidget(self.progress)

    @staticmethod
    def _flags(pinned: bool) -> Qt.WindowType:
        flags = Qt.WindowType.Tool | Qt.WindowType.WindowCloseButtonHint
        if pinned:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        return flags

    # --- отрисовка -----------------------------------------------------------
    def update_state(self, snap: UiState) -> None:
        self.like_button.set_track(snap.track)
        self.cover.show_track(snap.track)
        self.cover.drive(snap.is_playing,self._prefs.franky_reduced or self._vm.franky_reduced_motion)
        if not self.volume.isSliderDown():
            self.volume.blockSignals(True)
            self.volume.setValue(snap.volume)
            self.volume.blockSignals(False)
        self.readout.setText(f"{snap.applied_volume}%")
        self.title.set_full_text(snap.title)
        self.subtitle.set_full_text(track_subtitle(snap))
        self.transport.update_state(snap)
        self.progress.update_state(snap)

    def set_error(self, text: str) -> None:
        """Короткий значок ошибки с подсказкой (D-05); пустой текст его скрывает."""
        self.error_badge.setToolTip(text)
        self.error_badge.setVisible(bool(text))

    # --- закрепление поверх окон -------------------------------------------------
    def set_pinned(self, pinned: bool) -> None:
        self._prefs.mini_pinned = pinned
        self.pin_button.set_symbol("pin", colors.mint if pinned else None)
        if self.pin_button.isChecked() != pinned:
            self.pin_button.setChecked(pinned)
            return
        was_visible = self.isVisible()
        position = self.pos()
        self.setWindowFlags(self._flags(pinned))
        if was_visible:
            self.move(position)
            self.show()  # смена флагов скрывает окно: возвращаем его

    # --- положение и жизненный цикл ---------------------------------------------------
    def open(self) -> None:
        """Показать мини-плеер на сохранённом месте (если оно ещё на экране)."""
        self._silent = False
        screens = [
            (g.x(), g.y(), g.width(), g.height())
            for g in (screen.availableGeometry() for screen in QGuiApplication.screens())
        ]
        wanted = UiPreferences(width=WIDTH, height=HEIGHT, x=self._prefs.mini_x, y=self._prefs.mini_y)
        fitted = clamp_geometry(wanted, screens, (WIDTH, HEIGHT))
        self._prefs.mini_x, self._prefs.mini_y = fitted.x, fitted.y
        if fitted.x is not None and fitted.y is not None:
            self.move(fitted.x, fitted.y)
        self.show()
        self.raise_()

    def _remember_position(self) -> None:
        if self.isVisible():
            self._prefs.mini_x, self._prefs.mini_y = self.x(), self.y()

    def moveEvent(self, event: QMoveEvent) -> None:  # noqa: N802
        super().moveEvent(event)
        self._remember_position()

    def close_silently(self) -> None:
        """Закрыть, не возвращая главное окно (выход, повторный показ главного)."""
        self._silent = True
        self.close()

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        self._remember_position()
        super().closeEvent(event)
        if not self._silent:
            self._on_restore()
