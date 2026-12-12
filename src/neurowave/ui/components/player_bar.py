"""Постоянный транспорт внизу окна (#PlayerBar).

Состояние берётся только из ``UiState``, команды уходят только через методы
``PlayerViewModel``. Логика перемотки (D-01, D-06) перенесена из прежнего окна.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QPaintEvent, QPainter
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from ...audio.dsp_profiles import BUILTIN_PROFILES
from ..data.like_controller import LikeController
from ..theme import DEEP_SPACE
from ..viewmodel import PlayerViewModel, UiState
from .cover import CoverService, CoverView
from .elided import ElidedLabel
from .icons import icon
from .transport import SLIDER_STYLE, IconButton, LikeButton, ProgressControl, TransportRow, track_subtitle

STATUS_COLOR = DEEP_SPACE.muted
ERROR_COLOR = DEEP_SPACE.error

Guarded = Callable[[str, Callable[[], Any]], None]


class _SoundChoice(QComboBox):
    def __init__(self, name: str, minimum_characters: int) -> None:
        super().__init__()
        self.setAccessibleName(name)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(minimum_characters)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setStyleSheet(f"""
            QComboBox {{ background: {DEEP_SPACE.hover}; border: 1px solid transparent;
                border-radius: 6px; color: {DEEP_SPACE.ivory}; font-size: 11px; padding: 3px 16px 3px 7px; }}
            QComboBox:hover {{ border-color: {DEEP_SPACE.disabled}; }}
            QComboBox:focus {{ border-color: {DEEP_SPACE.mint}; }}
            QComboBox::drop-down {{ border: none; width: 15px; }}
            QComboBox::down-arrow {{ width: 0; height: 0; }}
        """)
        self.currentIndexChanged.connect(self.update_tooltip)
        self._chevron = icon("down", DEEP_SPACE.muted, 12)

    def update_tooltip(self) -> None:
        self.setToolTip(self.currentData(Qt.ItemDataRole.ToolTipRole) or self.currentText() or self.accessibleName())

    def paintEvent(self, event: QPaintEvent) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        try:
            self._chevron.paint(painter, QRect(self.width() - 16, (self.height() - 12) // 2, 12, 12))
        finally:
            painter.end()


class PlayerBar(QWidget):
    HEIGHT = 96
    SIDE_MIN_WIDTH = 250
    SIDE_MAX_WIDTH = 330

    def __init__(
        self,
        vm: PlayerViewModel,
        guarded: Guarded,
        likes: LikeController | None = None,
        on_mini: Callable[[], None] | None = None,
        covers: CoverService | None = None,
    ) -> None:
        super().__init__()
        self.setObjectName("PlayerBar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setMinimumHeight(self.HEIGHT)
        self._vm = vm
        self._guarded = guarded
        self._state: dict[str, Any] = {
            "profile": "",
            "output": "",
        }

        root = QHBoxLayout(self)
        root.setContentsMargins(20, 10, 20, 10)
        root.setSpacing(20)

        # --- слева: обложка (заглушка, пока её нет), название, исполнитель ---
        left = QWidget()
        left.setObjectName("Transparent")
        left.setMinimumWidth(self.SIDE_MIN_WIDTH)
        left.setMaximumWidth(self.SIDE_MAX_WIDTH)
        left_row = QHBoxLayout(left)
        left_row.setContentsMargins(0, 0, 0, 0)
        left_row.setSpacing(12)
        self.cover = CoverView(56, service=covers, radius=10)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        self.title = ElidedLabel("NeuroWave")
        self.title.setStyleSheet("font-size: 15px; font-weight: 700;")
        self.subtitle = ElidedLabel("")
        self.subtitle.setObjectName("Muted")
        self.subtitle.setStyleSheet("font-size: 12px;")
        texts.addStretch(1)
        texts.addWidget(self.title)
        texts.addWidget(self.subtitle)
        texts.addStretch(1)
        self.like_button = LikeButton(likes)
        left_row.addWidget(self.cover)
        left_row.addLayout(texts, 1)
        left_row.addWidget(self.like_button)
        root.addWidget(left, 1)

        # --- центр: транспорт, перемотка, время ---------------------------
        center_panel = QWidget()
        center_panel.setObjectName("Transparent")
        center_panel.setMaximumWidth(600)
        center = QVBoxLayout(center_panel)
        center.setContentsMargins(0, 0, 0, 0)
        center.setSpacing(5)
        buttons = QHBoxLayout()
        buttons.setSpacing(6)
        self.transport = TransportRow(vm, guarded, size=36, play_size=46)
        self.prev_button = self.transport.prev_button
        self.play_button = self.transport.play_button
        self.next_button = self.transport.next_button
        self.stop_button = IconButton("stop", "Стоп", glyph="⏹")
        self.mini_button = IconButton("mini", "Мини-плеер", glyph="⧉")
        buttons.addStretch(1)
        buttons.addWidget(self.stop_button)
        buttons.addWidget(self.transport)
        buttons.addWidget(self.mini_button)
        buttons.addStretch(1)
        center.addLayout(buttons)

        # Прогресс и перемотка общие с мини-плеером и «Сейчас играет» (D-01, D-06).
        self.progress = ProgressControl(vm, guarded)
        self.seek = self.progress.seek
        self.time_label = self.progress.time_label
        center.addWidget(self.progress)
        root.addStretch()
        root.addWidget(center_panel, 2, Qt.AlignmentFlag.AlignVCenter)
        root.addStretch()

        # --- справа: громкость, Pure, профиль, выход, статус --------------
        right = QWidget()
        right.setObjectName("Transparent")
        right.setMinimumWidth(self.SIDE_MIN_WIDTH)
        right.setMaximumWidth(self.SIDE_MAX_WIDTH)
        right_col = QVBoxLayout(right)
        right_col.setContentsMargins(0, 0, 0, 0)
        right_col.setSpacing(4)

        volume_row = QHBoxLayout()
        volume_row.setSpacing(8)
        self.volume = QSlider(Qt.Orientation.Horizontal)
        self.volume.setRange(0, 130)
        self.volume.setValue(80)
        self.volume.setAccessibleName("Громкость")
        self.volume.setMinimumHeight(16)
        self.volume.setStyleSheet(SLIDER_STYLE)
        self.volume_label = QLabel("80 %")
        self.volume_label.setObjectName("Muted")
        self.volume_label.setStyleSheet("font-size: 11px;")
        self.volume_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.limit_note = ElidedLabel("")
        self.limit_note.setObjectName("Warning")
        self.limit_note.setVisible(False)
        self.volume_icon = QLabel()
        self.volume_icon.setToolTip("Громкость")
        self.volume_icon.setPixmap(icon("volume", STATUS_COLOR, 18).pixmap(18, 18))
        volume_row.addWidget(self.volume_icon)
        volume_row.addWidget(self.volume, 1)
        volume_row.addWidget(self.volume_label)
        right_col.addLayout(volume_row)
        right_col.addWidget(self.limit_note)

        sound_row = QHBoxLayout()
        sound_row.setSpacing(6)
        self.pure = QCheckBox("Pure")
        self.pure.setToolTip("Pure — без обработки")
        self.pure.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pure.setStyleSheet(f"""
            QCheckBox {{ font-size: 11px; spacing: 3px; color: {STATUS_COLOR}; }}
            QCheckBox:checked {{ color: {DEEP_SPACE.mint}; }}
            QCheckBox::indicator {{ width: 6px; height: 6px; border-radius: 3px; background: {DEEP_SPACE.border}; }}
            QCheckBox::indicator:checked {{ background: {DEEP_SPACE.mint}; }}
        """)
        self.profile = _SoundChoice("Профиль звука", 6)
        for profile_id, item in BUILTIN_PROFILES.items():
            self.profile.addItem(item.name, profile_id)
        self.output = _SoundChoice("Аудиовыход", 2)
        sound_row.addWidget(self.pure)
        sound_row.addWidget(self.profile, 7)
        sound_row.addWidget(self.output, 5)
        right_col.addLayout(sound_row)

        self.status = ElidedLabel()
        self.status.setFixedHeight(14)
        self.status.setStyleSheet(f"color: {STATUS_COLOR}; font-size: 11px;")
        right_col.addWidget(self.status)
        root.addWidget(right, 1)

        self._connect()
        if on_mini is not None:
            self.mini_button.clicked.connect(lambda: on_mini())

    # --- связки с view-model ----------------------------------------------
    def _connect(self) -> None:
        vm, guarded = self._vm, self._guarded
        self.stop_button.clicked.connect(lambda: guarded("Стоп", vm.stop))
        self.volume.valueChanged.connect(lambda value: guarded("Громкость", lambda: vm.set_volume(value)))
        self.profile.currentIndexChanged.connect(
            lambda index: guarded("Профиль", lambda: vm.set_profile(self.profile.itemData(index)))
        )
        self.pure.toggled.connect(
            lambda checked: guarded("Pure", lambda: vm.set_mode("pure" if checked else "enhanced"))
        )
        self.output.currentIndexChanged.connect(
            lambda index: guarded("Выход", lambda: vm.set_output(self.output.itemData(index)))
        )

    # --- отрисовка ----------------------------------------------------------
    def update_state(self, snap: UiState) -> None:
        state = self._state
        self.like_button.set_track(snap.track)
        self.cover.show_track(snap.track)
        self.progress.update_state(snap)
        self.title.set_full_text(snap.title)
        self.subtitle.set_full_text(track_subtitle(snap))
        self.transport.update_state(snap)
        muted = snap.applied_volume == 0
        if self.volume_icon.property("muted") != muted:
            self.volume_icon.setProperty("muted", muted)
            self.volume_icon.setPixmap(icon("mute" if muted else "volume", STATUS_COLOR, 18).pixmap(18, 18))
        self.volume.blockSignals(True)
        self.volume.setValue(snap.volume)
        self.volume.blockSignals(False)
        self.volume_label.setText(
            f"{snap.volume} %" + ("" if snap.volume == snap.applied_volume else f" → {snap.applied_volume} %")
        )
        note = (
            f"Усиление выше 100 % выключено: играет {snap.applied_volume} %. "
            "Лимитер ещё не подтверждён измерениями."
            if snap.volume_limited
            else ""
        )
        self.limit_note.set_full_text(note)
        self.limit_note.setVisible(bool(note))
        if snap.profile_id != state["profile"]:
            state["profile"] = snap.profile_id
            index = self.profile.findData(snap.profile_id)
            if index >= 0:
                self.profile.blockSignals(True)
                self.profile.setCurrentIndex(index)
                self.profile.blockSignals(False)
                self.profile.update_tooltip()
        self.pure.blockSignals(True)
        self.pure.setChecked(snap.profile_mode == "pure")
        self.pure.blockSignals(False)
        if snap.output_id != state["output"]:
            state["output"] = snap.output_id
            index = self.output.findData(snap.output_id)
            if index >= 0:
                self.output.blockSignals(True)
                self.output.setCurrentIndex(index)
                self.output.blockSignals(False)
                self.output.update_tooltip()

    def show_status(self, text: str, *, error: bool = False) -> None:
        headline, separator, _track = text.partition(" · ")
        short = not error and bool(separator) and headline in {"Играет", "Пауза"}
        self.status.set_full_text(headline if short else text)
        if short:
            self.status.setToolTip(text)
        self.status.setStyleSheet(f"color: {ERROR_COLOR if error else STATUS_COLOR}; font-size: 11px;")

    def set_outputs(self, items: list[tuple[str, str]]) -> None:
        current = self._state["output"] or self.output.currentData()
        self.output.blockSignals(True)
        self.output.clear()
        for output_id, label in items:
            self.output.addItem("Авто" if output_id == "auto" else label, output_id)
            self.output.setItemData(self.output.count() - 1, label, Qt.ItemDataRole.ToolTipRole)
        index = self.output.findData(current)
        if index >= 0:
            self.output.setCurrentIndex(index)
        self.output.blockSignals(False)
        self.output.update_tooltip()
