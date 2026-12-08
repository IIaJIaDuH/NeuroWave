"""Мини-плеер 420×160 (UI-05).

Отдельное окно ``Qt.Tool``: обложка-заглушка, название и исполнитель (обрезка с
подсказкой), «назад / играть / вперёд», ♥ и прогресс. Прогресс, перемотка и ♥
общие с плеер-баром (``components/transport.py``). Команды идут только через
методы ``PlayerViewModel``; положение и «поверх окон» хранятся в ``UiPreferences``.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QCloseEvent, QGuiApplication, QMoveEvent
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from .components.elided import ElidedLabel
from .components.transport import Guarded, LikeButton, ProgressControl, TransportRow
from .data.like_controller import LikeController
from .state import UiPreferences, clamp_geometry
from .viewmodel import PlayerViewModel, UiState

WIDTH = 420
HEIGHT = 160
TITLE = "NeuroWave — мини-плеер"
PIN_TIP = "Поверх всех окон"
RESTORE_TIP = "Вернуть главное окно"


class MiniPlayer(QWidget):
    """Компактное окно управления воспроизведением."""

    def __init__(
        self,
        vm: PlayerViewModel,
        guarded: Guarded,
        likes: LikeController | None,
        prefs: UiPreferences,
        on_restore: Callable[[], None],
        stylesheet: str = "",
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
        if stylesheet:
            self.setStyleSheet(stylesheet)

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(6)

        top = QHBoxLayout()
        top.setSpacing(10)
        self.cover = QLabel("♪")
        self.cover.setObjectName("Cover")
        self.cover.setFixedSize(56, 56)
        self.cover.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.cover.setAccessibleName("Обложка (появится позже)")
        texts = QVBoxLayout()
        texts.setSpacing(2)
        self.title = ElidedLabel("NeuroWave")
        self.title.setStyleSheet("font-weight: 600;")
        self.subtitle = ElidedLabel("")
        self.subtitle.setObjectName("Muted")
        texts.addStretch(1)
        texts.addWidget(self.title)
        texts.addWidget(self.subtitle)
        texts.addStretch(1)
        self.error_badge = QLabel("⚠")
        self.error_badge.setObjectName("StatusError")
        self.error_badge.setAccessibleName("Ошибка команды")
        self.error_badge.setVisible(False)
        self.like_button = LikeButton(likes)
        top.addWidget(self.cover)
        top.addLayout(texts, 1)
        top.addWidget(self.error_badge)
        top.addWidget(self.like_button)
        root.addLayout(top)

        middle = QHBoxLayout()
        middle.setSpacing(8)
        self.pin_button = QPushButton("⤒")
        self.pin_button.setObjectName("IconButton")
        self.pin_button.setFixedSize(32, 32)
        self.pin_button.setCheckable(True)
        self.pin_button.setChecked(prefs.mini_pinned)
        self.pin_button.setAccessibleName(PIN_TIP)
        self.pin_button.setToolTip(PIN_TIP)
        self.pin_button.toggled.connect(self.set_pinned)
        self.transport = TransportRow(vm, guarded, size=32)
        self.prev_button = self.transport.prev_button
        self.play_button = self.transport.play_button
        self.next_button = self.transport.next_button
        self.restore_button = QPushButton("⤢")
        self.restore_button.setObjectName("IconButton")
        self.restore_button.setFixedSize(32, 32)
        self.restore_button.setAccessibleName(RESTORE_TIP)
        self.restore_button.setToolTip(RESTORE_TIP)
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
        self.title.set_full_text(snap.title)
        self.subtitle.set_full_text(snap.subtitle or ("Источник: " + snap.quality if snap.quality else ""))
        self.transport.update_state(snap)
        self.progress.update_state(snap)

    def set_error(self, text: str) -> None:
        """Короткий значок ошибки с подсказкой (D-05); пустой текст его скрывает."""
        self.error_badge.setToolTip(text)
        self.error_badge.setVisible(bool(text))

    # --- закрепление поверх окон -------------------------------------------------
    def set_pinned(self, pinned: bool) -> None:
        self._prefs.mini_pinned = pinned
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
