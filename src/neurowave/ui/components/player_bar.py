"""Постоянный транспорт внизу окна (#PlayerBar).

Состояние берётся только из ``UiState``, команды уходят только через методы
``PlayerViewModel``. Логика перемотки (D-01, D-06) перенесена из прежнего окна.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QRect, QRectF, Qt
from PySide6.QtGui import QPainter, QPaintEvent
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QStyle,
    QStyleOptionComboBox,
    QStylePainter,
    QVBoxLayout,
    QWidget,
)

from ...audio.dsp_profiles import BUILTIN_PROFILES
from ..data.like_controller import LikeController
from ..theme import DEEP_SPACE
from ..viewmodel import PlayerViewModel, UiState
from .cover import CoverService, CoverView
from .elided import ElidedLabel,TrackLabel
from .icons import icon
from .keys import PureBadge, lit_frame
from .knob import Knob
from .plate import Plate
from .topbar import draw_chevron
from .transport import IconButton, LikeButton, ProgressControl, TransportRow, track_subtitle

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
            QComboBox {{ background: #0b0c0b; border: 1px solid #45423b;
                border-radius: 5px; color: {DEEP_SPACE.ivory}; font-size: 14px; padding: 3px 18px 3px 9px; }}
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
        opt = QStyleOptionComboBox()
        self.initStyleOption(opt)
        opt.currentText = self.fontMetrics().elidedText(
            opt.currentText, Qt.TextElideMode.ElideRight, max(0, self.width() - 29)
        )
        painter = QStylePainter(self)
        try:
            painter.drawComplexControl(QStyle.ComplexControl.CC_ComboBox, opt)
            painter.drawControl(QStyle.ControlElement.CE_ComboBoxLabel, opt)
            self._chevron.paint(painter, QRect(self.width() - 16, (self.height() - 12) // 2, 12, 12))
        finally:
            painter.end()



class _OutputChoice(_SoundChoice):
    """Прозрачный список поверх таблички выхода: табличка пишет имя, список рисует стрелку."""

    def __init__(self) -> None:
        super().__init__("Аудиовыход", 2)
        self.setStyleSheet(f"""
            QComboBox {{ background: transparent; border: none; color: transparent; }}
            QComboBox QAbstractItemView {{ color: {DEEP_SPACE.ivory}; min-width: 220px; }}
        """)

    def paintEvent(self, event: QPaintEvent) -> None:
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            if self.hasFocus() or self.underMouse():
                lit_frame(p, QRectF(self.rect()).adjusted(3, 3, -3, -3), 4, 0.9 if self.hasFocus() else 0.4)
            draw_chevron(p, self.width() - 21, self.height() / 2, DEEP_SPACE.mint)


class PlayerBar(QWidget):
    HEIGHT = 106
    SIDE_MIN_WIDTH = 200
    SIDE_MAX_WIDTH = 355
    #: Уже этой ширины название профиля над списком не помещается.
    COMPACT_BELOW = 980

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
        self.setStyleSheet("""
            #PlayerBar {
                background: #050506;
                border: none;
            }
            #DeckTrack { background: transparent; border: none; }
            #DeckOutput { background: transparent; border: none; }
        """)
        self._vm = vm
        self._guarded = guarded
        self._state: dict[str, Any] = {
            "profile": "",
            "output": "",
        }

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # --- слева: обложка (заглушка, пока её нет), название, исполнитель ---
        left = Plate()
        left.setObjectName("DeckTrack")
        left.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        left.setMinimumWidth(self.SIDE_MIN_WIDTH)
        left.setMaximumWidth(self.SIDE_MAX_WIDTH)
        left_row = QHBoxLayout(left)
        self._left_row = left_row
        left_row.setContentsMargins(24, 10, 20, 10)
        left_row.setSpacing(13)
        self.cover = CoverView(72, service=covers, radius=3)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        self.title = TrackLabel("NeuroWave")
        self.title.setStyleSheet("font-size: 18px;")
        self.subtitle = ElidedLabel("")
        self.subtitle.setObjectName("Lime")
        self.subtitle.setStyleSheet(f"font-size: 14px; color: {DEEP_SPACE.mint};")
        texts.addStretch(1)
        nameplate = QLabel("СЕЙЧАС ИГРАЕТ")
        nameplate.setStyleSheet(f"color: {DEEP_SPACE.muted}; font-size: 12px; letter-spacing: 0.9px;")
        self.nameplate = nameplate
        texts.addWidget(nameplate)
        texts.addWidget(self.title)
        texts.addWidget(self.subtitle)
        texts.addStretch(1)
        self.like_button = LikeButton(likes)
        left_row.addWidget(self.cover)
        left_row.addLayout(texts, 1)
        left_row.addWidget(self.like_button)
        root.addWidget(left, 5)

        # --- центр: транспорт, перемотка, время ---------------------------
        center_panel = Plate()
        center_panel.setObjectName("Transparent")
        center_panel.setMaximumWidth(900)
        center = QVBoxLayout(center_panel)
        center.setContentsMargins(20, 12, 20, 9)
        center.setSpacing(0)
        buttons = QHBoxLayout()
        buttons.setSpacing(9)
        self.transport = TransportRow(vm, guarded, size=38, play_size=66)
        self.prev_button = self.transport.prev_button
        self.play_button = self.transport.play_button
        self.next_button = self.transport.next_button
        self.stop_button = IconButton("stop", "Стоп", 36, glyph="⏹")
        self.mini_button = IconButton("mini", "Мини-плеер", 36, glyph="⧉")
        buttons.addStretch(1)
        buttons.addWidget(self.stop_button)
        buttons.addWidget(self.transport)
        buttons.addWidget(self.mini_button)
        buttons.addStretch(1)


        # Прогресс и перемотка общие с мини-плеером и «Сейчас играет» (D-01, D-06).
        self.progress = ProgressControl(vm, guarded, split=True)
        self.seek = self.progress.seek
        self.time_label = self.progress.time_label
        center.addWidget(self.progress)
        center.addLayout(buttons)
        root.addSpacing(1)
        root.addWidget(center_panel, 8)
        root.addSpacing(1)

        # --- справа: громкость, Pure, профиль, выход, статус --------------
        right = QWidget()
        right.setObjectName("DeckOutput")
        right.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        right.setMinimumWidth(150)
        right.setMaximumWidth(self.SIDE_MAX_WIDTH)
        right_col = QVBoxLayout(right)
        right_col.setContentsMargins(20, 0, 0, 0)
        right_col.setSpacing(4)

        volume_row = QHBoxLayout()
        volume_row.setSpacing(8)
        self.volume = Knob("Громкость", 86, reset=None, arc=True)
        self.volume.setRange(0, 130)
        self.volume.setValue(80)
        self.volume.setAccessibleName("Громкость")
        self.volume_label = QLabel("80 %")
        self.volume_label.setObjectName("Muted")
        self.volume_label.setStyleSheet(f"font-size: 17px; color: {DEEP_SPACE.mint}; background: #070807; border: 1px solid #4b473f; border-radius: 5px; padding: 2px 9px;")
        self.volume_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.limit_note = ElidedLabel("")
        self.limit_note.setObjectName("Warning")
        self.limit_note.setVisible(False)
        self.volume_icon = QLabel()
        self.volume_icon.setToolTip("Громкость")
        self.output_name = ElidedLabel("Громкость")
        self.output_name.setObjectName("Muted")
        self.volume_icon.setPixmap(icon("volume", STATUS_COLOR, 18).pixmap(18, 18))
        volume_row.addWidget(self.volume_icon)
        volume_row.addWidget(self.output_name,1)
        volume_row.addWidget(self.volume_label)
        right_col.addLayout(volume_row)
        right_col.addWidget(self.limit_note)

        sound_row = QHBoxLayout()
        sound_row.setSpacing(6)
        # Pure и выбор выхода окно переносит в верхнюю панель (Topbar.adopt).
        self.pure = PureBadge()
        self.profile = _SoundChoice("Профиль звука", 6)
        for profile_id, item in BUILTIN_PROFILES.items():
            self.profile.addItem(item.name, profile_id)
        self.output = _OutputChoice()
        self.output.addItem("Авто", "auto")  # пока список выходов загружается
        for moved in (self.pure, self.output):
            moved.setParent(self)
            moved.hide()
        sound_row.addWidget(self.profile, 1)
        right_col.addLayout(sound_row)
        self._compact = False

        self.status = ElidedLabel()
        self.status.setFixedHeight(16)
        self.status.setStyleSheet(f"color: {STATUS_COLOR}; font-size: 13px;")
        right_col.addWidget(self.status)
        rack = Plate()
        output_layout=QHBoxLayout(rack)
        output_layout.setContentsMargins(8, 9, 18, 9)
        output_layout.setSpacing(6)
        output_layout.addWidget(right,1)
        output_layout.addWidget(self.volume)
        root.addWidget(rack, 5)

        self._connect()
        if on_mini is not None:
            self.mini_button.clicked.connect(lambda: on_mini())

    def resizeEvent(self, event: Any) -> None:
        super().resizeEvent(event)
        compact = event.size().width() < self.COMPACT_BELOW
        if compact == self._compact:
            return
        self._compact = compact
        self.output_name.setVisible(not compact)
        self.cover.set_side(54 if compact else 72)
        self.nameplate.setHidden(compact)
        self._left_row.setContentsMargins(*((21, 10, 12, 10) if compact else (24, 10, 20, 10)))
        self._left_row.setSpacing(9 if compact else 13)
        self.volume.setFixedSize(*((74, 74) if compact else (86, 86)))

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
        if not self.volume.isSliderDown():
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
        self.status.setStyleSheet(f"color: {ERROR_COLOR if error else STATUS_COLOR}; font-size: 13px;")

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
