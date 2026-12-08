"""Постоянный транспорт внизу окна (#PlayerBar).

Состояние берётся только из ``UiState``, команды уходят только через методы
``PlayerViewModel``. Логика перемотки (D-01, D-06) перенесена из прежнего окна.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, cast

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from ...audio.dsp_profiles import BUILTIN_PROFILES
from ...domain import Track
from ..data.like_controller import LIKE_TITLE, PENDING_TEXT, UNLIKE_TITLE, LikeController
from ..data.likes import LikeStatus
from ..theme import DEEP_SPACE
from ..timefmt import mmss
from ..viewmodel import PlayerViewModel, UiState
from .elided import ElidedLabel

STATUS_COLOR = DEEP_SPACE.muted
ERROR_COLOR = DEEP_SPACE.error

Guarded = Callable[[str, Callable[[], Any]], None]


class PlayerBar(QWidget):
    HEIGHT = 96

    def __init__(self, vm: PlayerViewModel, guarded: Guarded, likes: LikeController | None = None) -> None:
        super().__init__()
        self._likes = likes
        self._track: Track | None = None
        self.setObjectName("PlayerBar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setMinimumHeight(self.HEIGHT)
        self._vm = vm
        self._guarded = guarded
        self._state: dict[str, Any] = {
            "profile": "",
            "output": "",
            "dragging": False,
            "length": 0,
            "seekable": False,
        }

        root = QHBoxLayout(self)
        root.setContentsMargins(16, 8, 16, 8)
        root.setSpacing(16)

        # --- слева: обложка-заглушка, название, исполнитель ---------------
        left = QWidget()
        left.setObjectName("Transparent")
        left.setFixedWidth(240)
        left_row = QHBoxLayout(left)
        left_row.setContentsMargins(0, 0, 0, 0)
        left_row.setSpacing(12)
        self.cover = QLabel("♪")
        self.cover.setObjectName("Cover")
        self.cover.setFixedSize(56, 56)
        self.cover.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.cover.setAccessibleName("Обложка (появится в UI-02)")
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
        self.like_button = QPushButton("♡")
        self.like_button.setObjectName("IconButton")
        self.like_button.setFixedSize(32, 32)
        self.like_button.setAccessibleName(LIKE_TITLE)
        self.like_button.setToolTip(LIKE_TITLE)
        self.like_button.setEnabled(False)
        self.like_button.clicked.connect(self._on_like)
        left_row.addWidget(self.cover)
        left_row.addLayout(texts, 1)
        left_row.addWidget(self.like_button)
        root.addWidget(left)

        # --- центр: транспорт, перемотка, время ---------------------------
        center = QVBoxLayout()
        center.setSpacing(4)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self.prev_button = QPushButton("⏮")
        self.play_button = QPushButton("▶")
        self.next_button = QPushButton("⏭")
        self.stop_button = QPushButton("⏹")
        self.play_button.setObjectName("PrimaryButton")
        names = {
            self.prev_button: "Предыдущий трек",
            self.play_button: "Играть/Пауза",
            self.next_button: "Следующий трек",
            self.stop_button: "Стоп",
        }
        buttons.addStretch(1)
        for button, name in names.items():
            button.setAccessibleName(name)
            button.setToolTip(name)
            button.setMinimumHeight(36)
            button.setMinimumWidth(44)
            buttons.addWidget(button)
        buttons.addStretch(1)
        center.addLayout(buttons)

        seek_row = QHBoxLayout()
        seek_row.setSpacing(8)
        self.seek = QSlider(Qt.Orientation.Horizontal)
        self.seek.setRange(0, 1000)
        self.seek.setAccessibleName("Перемотка")
        self.time_label = QLabel("0:00 / 0:00")
        self.time_label.setObjectName("Muted")
        self.time_label.setMinimumWidth(100)
        self.time_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        seek_row.addWidget(self.seek, 1)
        seek_row.addWidget(self.time_label)
        center.addLayout(seek_row)
        root.addLayout(center, 1)

        # --- справа: громкость, Pure, профиль, выход, статус --------------
        right = QWidget()
        right.setObjectName("Transparent")
        right.setMinimumWidth(320)
        right.setMaximumWidth(440)
        right.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        right_col = QVBoxLayout(right)
        right_col.setContentsMargins(0, 0, 0, 0)
        right_col.setSpacing(2)

        volume_row = QHBoxLayout()
        volume_row.setSpacing(8)
        self.volume = QSlider(Qt.Orientation.Horizontal)
        self.volume.setRange(0, 130)
        self.volume.setValue(80)
        self.volume.setAccessibleName("Громкость")
        self.volume_label = QLabel("80 %")
        self.volume_label.setObjectName("Muted")
        self.limit_note = ElidedLabel("")
        self.limit_note.setObjectName("Warning")
        self.limit_note.setVisible(False)
        volume_caption = QLabel("Громкость")
        volume_caption.setObjectName("Muted")
        volume_row.addWidget(volume_caption)
        volume_row.addWidget(self.volume, 1)
        volume_row.addWidget(self.volume_label)
        right_col.addLayout(volume_row)
        right_col.addWidget(self.limit_note)

        sound_row = QHBoxLayout()
        sound_row.setSpacing(8)
        self.pure = QCheckBox("Pure")
        self.pure.setToolTip("Pure — без обработки")
        self.profile = QComboBox()
        self.profile.setAccessibleName("Профиль звука")
        for profile_id, item in BUILTIN_PROFILES.items():
            self.profile.addItem(item.name, profile_id)
        self.output = QComboBox()
        self.output.setAccessibleName("Аудиовыход")
        for combo in (self.profile, self.output):
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(6)
            combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        sound_row.addWidget(self.pure)
        sound_row.addWidget(self.profile, 1)
        sound_row.addWidget(self.output, 1)
        right_col.addLayout(sound_row)

        self.status = ElidedLabel("Готово")
        self.status.setStyleSheet(f"color: {STATUS_COLOR}; font-size: {DEEP_SPACE.font_meta}px;")
        right_col.addWidget(self.status)
        root.addWidget(right)

        self._connect()
        if likes is not None:
            # Подписка снимается при удалении виджета; лямбда сам виджет не держит.
            self.destroyed.connect(likes.on_change(self._render_like))

    # --- связки с view-model ----------------------------------------------
    def _connect(self) -> None:
        vm, guarded = self._vm, self._guarded
        self.prev_button.clicked.connect(lambda: guarded("Предыдущий", vm.previous))
        self.play_button.clicked.connect(lambda: guarded("Пауза", vm.toggle))
        self.next_button.clicked.connect(lambda: guarded("Следующий", vm.next))
        self.stop_button.clicked.connect(lambda: guarded("Стоп", vm.stop))
        self.volume.valueChanged.connect(lambda value: guarded("Громкость", lambda: vm.set_volume(value)))
        self.seek.sliderPressed.connect(lambda: self._state.__setitem__("dragging", True))
        self.seek.sliderReleased.connect(lambda: self._seek_released())
        self.profile.currentIndexChanged.connect(
            lambda index: guarded("Профиль", lambda: vm.set_profile(self.profile.itemData(index)))
        )
        self.pure.toggled.connect(
            lambda checked: guarded("Pure", lambda: vm.set_mode("pure" if checked else "enhanced"))
        )
        self.output.currentIndexChanged.connect(
            lambda index: guarded("Выход", lambda: vm.set_output(self.output.itemData(index)))
        )

    def _on_like(self) -> None:
        track, likes = self._track, self._likes
        if track is not None and likes is not None:
            likes.toggle(track)

    def _render_like(self) -> None:
        """♥ только для подтверждённого сервисом лайка; пока ответа нет, вид прежний."""
        button = self.like_button
        track, likes = self._track, self._likes
        if track is None or likes is None:
            button.setText("♡")
            button.setEnabled(False)
            button.setAccessibleName(LIKE_TITLE)
            button.setToolTip("Нет текущего трека" if likes is not None else LIKE_TITLE)
            return
        view = likes.view(track)
        allowed, reason = likes.can_like(track)
        name = UNLIKE_TITLE if likes.next_op(track) == "unlike" else LIKE_TITLE
        button.setText("♥" if view.liked is True else "♡")
        button.setAccessibleName(name)
        button.setEnabled(allowed)
        if view.status is LikeStatus.PENDING:
            tip = PENDING_TEXT
        elif view.status is LikeStatus.FAILED:
            tip = f"{view.message.rstrip('.')}. Нажмите, чтобы повторить."
        else:
            tip = name if allowed else reason
        button.setToolTip(tip)

    def _seek_released(self) -> None:
        self._state["dragging"] = False
        # Длительность неизвестна или нулевая: перемотка недоступна, и
        # отпускание ползунка не должно отправлять ложный seek(0).
        if not self._state["seekable"] or cast(int, self._state["length"]) <= 0:
            return
        self._guarded(
            "Перемотка",
            lambda: self._vm.seek(int(self.seek.value() * cast(int, self._state["length"]) / 1000)),
        )

    # --- отрисовка ----------------------------------------------------------
    def update_state(self, snap: UiState) -> None:
        state = self._state
        self._track = snap.track
        if snap.track is not None and self._likes is not None:
            self._likes.seed((snap.track,))
        self._render_like()
        seekable = snap.duration_known and snap.duration_ms > 0
        state["seekable"] = seekable
        state["length"] = snap.duration_ms if seekable else 0
        self.title.set_full_text(snap.title)
        self.subtitle.set_full_text(snap.subtitle or ("Источник: " + snap.quality if snap.quality else ""))
        duration_text = mmss(snap.duration_ms if snap.duration_known else None)
        self.time_label.setText(f"{mmss(snap.position_ms)} / {duration_text}")
        self.seek.setEnabled(seekable)
        if not state["dragging"]:
            self.seek.blockSignals(True)
            self.seek.setValue(int(snap.progress * 1000))
            self.seek.blockSignals(False)
        self.play_button.setText("⏸" if snap.is_playing else "▶")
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
        self.pure.blockSignals(True)
        self.pure.setChecked(snap.profile_mode == "pure")
        self.pure.blockSignals(False)
        if snap.output_id != state["output"]:
            state["output"] = snap.output_id

    def show_status(self, text: str, *, error: bool = False) -> None:
        self.status.set_full_text(text)
        self.status.setStyleSheet(f"color: {ERROR_COLOR if error else STATUS_COLOR}; font-size: {DEEP_SPACE.font_meta}px;")

    def set_outputs(self, items: list[tuple[str, str]]) -> None:
        current = self.output.currentData()
        self.output.blockSignals(True)
        self.output.clear()
        for output_id, label in items:
            self.output.addItem(label, output_id)
        index = self.output.findData(current)
        if index >= 0:
            self.output.setCurrentIndex(index)
        self.output.blockSignals(False)
