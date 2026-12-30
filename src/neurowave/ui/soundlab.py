"""Sound Lab: редактор профиля — преамп, полосы эквалайзера, лимитер.

Редактор (`SoundLabEditor`) ничего не решает про звук сам: он собирает
`AudioProfile` (проверяемый тип из `audio/dsp_profiles.py`) и отправляет его в
плеер через диспетчер. Успех — «Сохранено», «Удалено», «Применено» — пишется
только после `command_done` с id своей команды (UI-03, гейт 1): события
приходят от окна (или от диалога-обёртки) в `handle_event`. Ошибки валидации
показываются рядом с кнопкой, а не всплывающим окном.

Тот же редактор встроен в раздел окна (`pages/soundlab.py`) и в модальный
диалог `open_soundlab`.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any, cast

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHeaderView,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QTabWidget,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from ..audio.dsp_profiles import (
    BAND_KINDS,
    MAX_BANDS,
    MAX_FREQUENCY_HZ,
    MIN_FREQUENCY_HZ,
    AudioProfile,
    DspError,
    DspMode,
    EqBand,
    Limiter,
)
from .components.icons import icon
from .theme import DEEP_SPACE
from .viewmodel import PlayerViewModel

BAND_LABELS = {
    "peaking": "пик",
    "lowshelf": "низкая полка",
    "highshelf": "высокая полка",
}

#: Сколько ждать `command_done`, прежде чем честно сказать «результат неизвестен».
PENDING_TIMEOUT_S = 20.0

_STATUS_COLORS = {
    "muted": DEEP_SPACE.muted,
    "ok": DEEP_SPACE.mint,
    "error": DEEP_SPACE.error,
    "warning": DEEP_SPACE.amber,
}


def _group_style() -> str:
    return (
        f"QGroupBox#SoundLabGroup {{ background-color: {DEEP_SPACE.panel}; border: 1px solid {DEEP_SPACE.border}; "
        "border-radius: 0; margin-top: 26px; padding: 12px 8px 9px; border-left: none; border-right: none; border-bottom: none; }"
        f"QGroupBox#SoundLabGroup::title {{ subcontrol-origin: margin; subcontrol-position: top left; left: 0; top: 4px; padding: 4px 8px; "
        f"color: {DEEP_SPACE.ivory}; font-weight: 600; }}"
    )


def style_status(label: QLabel, kind: str) -> None:
    """Цвет строки статуса: muted / ok / error / warning."""
    color = _STATUS_COLORS.get(kind, DEEP_SPACE.muted)
    label.setStyleSheet(
        f"font-size: 12px; color: {color}; background: {DEEP_SPACE.hover}; "
        f"border-left: 3px solid {color}; border-radius: 2px; padding: 10px 9px;"
    )


def sentence(text: str) -> str:
    """Сообщение команды с заглавной буквы: заголовки ошибок идут со строчной."""
    return text[:1].upper() + text[1:]


@dataclass
class _Pending:
    kind: str
    profile: AudioProfile | None
    deadline: float
    target: str = ""


def _ask_confirm(parent: QWidget | None, text: str) -> bool:
    answer = QMessageBox.question(
        parent,
        "Sound Lab",
        text,
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    )
    return bool(answer == QMessageBox.StandardButton.Yes)


class _EditorTabs(QTabWidget):
    """A short profile form need not reserve a tall equalizer table's height."""

    def sizeHint(self) -> QSize:
        hint = super().sizeHint()
        page = self.currentWidget()
        if page is not None:
            hint.setHeight(self.tabBar().sizeHint().height() + page.sizeHint().height() + 4)
        return hint

    def minimumSizeHint(self) -> QSize:
        hint = super().minimumSizeHint()
        page = self.currentWidget()
        if page is not None:
            hint.setHeight(self.tabBar().sizeHint().height() + page.minimumSizeHint().height() + 4)
        return hint


class SoundLabEditor(QWidget):
    """Список профилей, поля, полосы, лимитер и кнопки действий."""

    #: Черновик изменился (преамп или полосы): график перерисовывается.
    draft_changed = Signal()
    #: Профиль применён и подтверждён командой (`command_done`, без отката).
    profile_applied = Signal(object)

    def __init__(
        self,
        vm: PlayerViewModel,
        confirm: Callable[[str], bool] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._vm = vm
        self._confirm = confirm if confirm is not None else (lambda text: _ask_confirm(self, text))
        self._pending: dict[int, _Pending] = {}
        self._selected = "flat"
        self._loading = False
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        root = QHBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(16)
        self.listing = QListWidget()
        self.listing.setObjectName("SoundLabProfileList")
        self.listing.setMinimumWidth(168)
        self.listing.setMaximumWidth(232)
        self.listing.setStyleSheet(
            f"QListWidget#SoundLabProfileList {{ font-size: 12px; background-color: {DEEP_SPACE.midnight}; "
            f"border: 1px solid {DEEP_SPACE.border}; border-radius: 3px; padding: 4px; }}"
            f"QListWidget#SoundLabProfileList::item {{ color: {DEEP_SPACE.muted}; padding: 11px 7px; "
            "border-radius: 2px; margin: 3px 1px; }"
            f"QListWidget#SoundLabProfileList::item:hover {{ color: {DEEP_SPACE.ivory}; background-color: {DEEP_SPACE.hover}; }}"
            f"QListWidget#SoundLabProfileList::item:selected {{ color: {DEEP_SPACE.mint}; "
            f"background-color: #273022; border-left: 3px solid {DEEP_SPACE.mint}; padding-left: 4px; }}"
        )
        # Длинные имена профилей обрезаются «…» (полное имя — в подсказке),
        # а не растягивают список горизонтальной прокруткой (U-01).
        self.listing.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.listing.setTextElideMode(Qt.TextElideMode.ElideRight)
        presets = QVBoxLayout()
        presets.setSpacing(11)
        preset_title = QLabel("ПРОФИЛИ")
        preset_title.setObjectName("RackLabel")
        presets.addWidget(preset_title)
        presets.addWidget(self.listing, 1)
        root.addLayout(presets)

        form = QVBoxLayout()
        form.setSpacing(11)
        editor_title = QLabel("РЕДАКТОР")
        editor_title.setObjectName("RackLabel")
        form.addWidget(editor_title)
        root.addLayout(form, 1)

        profile_box = QGroupBox("Параметры профиля")
        profile_box.setObjectName("SoundLabGroup")
        profile_box.setStyleSheet(_group_style())
        meta = QFormLayout()
        meta.setHorizontalSpacing(16)
        meta.setVerticalSpacing(10)
        self.name_edit = QLineEdit()
        self.id_edit = QLineEdit()
        self.id_edit.setPlaceholderText("латиница, цифры, - и _")
        self.preamp = QDoubleSpinBox()
        self.preamp.setRange(-24.0, 12.0)
        self.preamp.setSuffix(" дБ")
        self.preamp.setDecimals(1)
        meta.addRow("Название", self.name_edit)
        meta.addRow("id", self.id_edit)
        meta.addRow("Preamp", self.preamp)
        profile_box.setLayout(meta)

        eq_box = QGroupBox("Параметры эквалайзера")
        eq_box.setObjectName("SoundLabGroup")
        eq_box.setStyleSheet(_group_style())
        eq_layout = QVBoxLayout(eq_box)
        eq_layout.setSpacing(10)
        self.bands = QTableWidget(0, 4)
        self.bands.setObjectName("EqBandTable")
        self.bands.setStyleSheet(
            f"QTableWidget {{ background-color: {DEEP_SPACE.midnight}; color: {DEEP_SPACE.ivory}; "
            f"gridline-color: {DEEP_SPACE.border}; border: 1px solid {DEEP_SPACE.border}; "
            f"selection-background-color: {DEEP_SPACE.hover}; selection-color: {DEEP_SPACE.ivory}; }}"
            f"QHeaderView::section {{ background-color: {DEEP_SPACE.panel}; color: {DEEP_SPACE.muted}; "
            f"border: none; border-bottom: 1px solid {DEEP_SPACE.border}; padding: 8px; }}"
        )
        # Короткие заголовки помещаются в узкую колонку; полные — в подсказке.
        self.bands.setHorizontalHeaderLabels(["Тип", "Гц", "дБ", "Q"])
        for column, hint in enumerate(("Тип фильтра", "Частота, Гц", "Усиление, дБ", "Добротность Q")):
            header_item = self.bands.horizontalHeaderItem(column)
            if header_item is not None:
                header_item.setToolTip(hint)
        self.bands.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.bands.verticalHeader().setVisible(False)
        self.bands.setMinimumHeight(140)
        eq_layout.addWidget(self.bands, 1)

        band_buttons = QHBoxLayout()
        self.add_band = QPushButton("Добавить полосу")
        self.add_band.setIcon(icon("plus", DEEP_SPACE.mint, 18))
        self.remove_band = QPushButton("Удалить выбранную")
        self.remove_band.setIcon(icon("trash", DEEP_SPACE.muted, 18))
        band_buttons.addWidget(self.add_band)
        band_buttons.addWidget(self.remove_band)
        band_buttons.addStretch(1)
        eq_layout.addLayout(band_buttons)

        limiter_box = QGroupBox("Защита выхода")
        limiter_box.setObjectName("SoundLabGroup")
        limiter_box.setStyleSheet(_group_style())
        limiter_form = QFormLayout(limiter_box)
        limiter_form.setHorizontalSpacing(16)
        limiter_form.setVerticalSpacing(8)
        self.limiter_on = QCheckBox("включён")
        self.ceiling = QDoubleSpinBox()
        self.ceiling.setRange(-60.0, 0.0)
        self.ceiling.setSuffix(" dBFS")
        self.ceiling.setDecimals(1)
        self.lookahead = QDoubleSpinBox()
        self.lookahead.setRange(1.0, 50.0)
        self.lookahead.setSuffix(" мс")
        self.release = QDoubleSpinBox()
        self.release.setRange(5.0, 500.0)
        self.release.setSuffix(" мс")
        limiter_form.addRow(self.limiter_on)
        limiter_form.addRow("Потолок", self.ceiling)
        limiter_form.addRow("Lookahead", self.lookahead)
        limiter_form.addRow("Release", self.release)
        self.tabs = _EditorTabs()
        self.tabs.currentChanged.connect(self.tabs.updateGeometry)
        self.tabs.setObjectName("SoundLabTabs")
        self.tabs.addTab(profile_box, "Профиль")
        self.tabs.addTab(eq_box, "Эквалайзер")
        self.tabs.addTab(limiter_box, "Лимитер")
        form.addWidget(self.tabs)

        self.status = QLabel("")
        self.status.setWordWrap(True)
        style_status(self.status, "muted")
        form.addWidget(self.status)

        primary_row = QHBoxLayout()
        self.action_row = QHBoxLayout()
        self.apply_button = QPushButton("Применить")
        self.apply_button.setObjectName("PrimaryButton")
        self.apply_button.setIcon(icon("check", DEEP_SPACE.midnight, 18))
        self.bypass_button = QPushButton("Обход (Pure)")
        self.bypass_button.setIcon(icon("wave", DEEP_SPACE.cyan, 18))
        self.save_button = QPushButton("Сохранить свой")
        self.save_button.setIcon(icon("check", DEEP_SPACE.mint, 18))
        self.delete_button = QPushButton("Удалить")
        self.delete_button.setIcon(icon("trash", DEEP_SPACE.muted, 18))
        primary_row.addWidget(self.apply_button)
        primary_row.addWidget(self.bypass_button)
        primary_row.addStretch(1)
        self.action_row.addWidget(self.save_button)
        self.action_row.addWidget(self.delete_button)
        self.action_row.addStretch(1)
        form.addLayout(primary_row)
        form.addLayout(self.action_row)
        # Extra height should stay below the controls, not between the fields
        # and Apply. The band table keeps its own scrolling.
        form.addStretch(1)

        self.add_band.clicked.connect(lambda: self.add_row())
        self.remove_band.clicked.connect(self._remove_row)
        self.apply_button.clicked.connect(self.on_apply)
        self.bypass_button.clicked.connect(self.on_bypass)
        self.save_button.clicked.connect(self.on_save)
        self.delete_button.clicked.connect(self.on_delete)
        self.listing.currentItemChanged.connect(self._on_current_changed)
        self.preamp.valueChanged.connect(self._emit_draft_changed)

        self.fill_list(select=vm.player.settings.dsp_profile)
        self.load_profile(vm.player.settings.dsp_profile)

    # --- состояние ------------------------------------------------------
    @property
    def pending_ids(self) -> frozenset[int]:
        return frozenset(self._pending)

    def show_status(self, text: str, error: bool = False, kind: str | None = None) -> None:
        style_status(self.status, kind or ("error" if error else "muted"))
        self.status.setText(text)

    def _emit_draft_changed(self, *_args: object) -> None:
        if not self._loading:
            self.draft_changed.emit()

    # --- список и поля --------------------------------------------------
    def fill_list(self, select: str | None = None) -> None:
        self.listing.blockSignals(True)
        self.listing.clear()
        for profile_id, name, builtin in self._vm.profiles():
            item = QListWidgetItem(("★ " if builtin else "• ") + name)
            item.setToolTip(name)
            item.setData(Qt.ItemDataRole.UserRole, profile_id)
            item.setData(Qt.ItemDataRole.UserRole + 1, builtin)
            self.listing.addItem(item)
            if select is not None and profile_id == select:
                self.listing.setCurrentItem(item)
        self.listing.blockSignals(False)

    def _on_current_changed(self, item: Any, _prev: Any) -> None:
        if item is not None:
            self.load_profile(item.data(Qt.ItemDataRole.UserRole))

    def load_profile(self, profile_id: str) -> None:
        profile = self._vm.player.profiles.resolve(profile_id)
        self._loading = True
        try:
            self._selected = profile.id
            self.name_edit.setText(profile.name)
            self.id_edit.setText(profile.id)
            self.id_edit.setEnabled(True)
            self.preamp.setValue(profile.preamp_db)
            self.bands.setRowCount(0)
            for band in profile.bands:
                self.add_row(band)
            self.limiter_on.setChecked(profile.limiter.enabled)
            self.ceiling.setValue(profile.limiter.ceiling_dbfs)
            self.lookahead.setValue(profile.limiter.lookahead_ms)
            self.release.setValue(profile.limiter.release_ms)
        finally:
            self._loading = False
        builtin = self._vm.player.profiles.is_builtin(profile.id)
        self.show_status(
            f"{profile.name} · режим {profile.mode.value} · "
            + ("встроенный профиль: можно править копию" if builtin else "свой профиль")
        )
        self.draft_changed.emit()

    def set_graphic_curve(self, frequencies, gains, preset: str="") -> None:
        """Перестроить черновик за одно уведомление. Не применять к выходу."""
        self._loading=True
        try:
            self.bands.setRowCount(0)
            for frequency,gain in zip(frequencies,gains,strict=True):
                self.add_row(EqBand("peaking",frequency,gain,1.4))
            if preset:
                self.name_edit.setText(preset)
                self.id_edit.clear()
                self.preamp.setValue(-4.0)
            self.limiter_on.setChecked(True)
        finally:
            self._loading=False
        self.draft_changed.emit()

    def add_row(self, band: EqBand | None = None) -> None:
        row = self.bands.rowCount()
        self.bands.insertRow(row)
        kind = QComboBox()
        for value in BAND_KINDS:
            kind.addItem(BAND_LABELS.get(value, value), value)
        if band is not None:
            kind.setCurrentIndex(max(0, kind.findData(band.kind)))
        self.bands.setCellWidget(row, 0, kind)
        frequency = QDoubleSpinBox()
        frequency.setRange(MIN_FREQUENCY_HZ, MAX_FREQUENCY_HZ)
        frequency.setValue(band.frequency_hz if band else 1000.0)
        gain = QDoubleSpinBox()
        gain.setRange(-24.0, 24.0)
        gain.setValue(band.gain_db if band else 0.0)
        quality = QDoubleSpinBox()
        quality.setRange(0.1, 10.0)
        quality.setDecimals(2)
        quality.setValue(band.q if band else 1.0)
        self.bands.setCellWidget(row, 1, frequency)
        self.bands.setCellWidget(row, 2, gain)
        self.bands.setCellWidget(row, 3, quality)
        kind.currentIndexChanged.connect(self._emit_draft_changed)
        for spin in (frequency, gain, quality):
            spin.valueChanged.connect(self._emit_draft_changed)
        self._emit_draft_changed()

    def _remove_row(self) -> None:
        if self.bands.currentRow() >= 0:
            self.bands.removeRow(self.bands.currentRow())
            self._emit_draft_changed()

    def set_preamp(self, value: float) -> None:
        self.preamp.setValue(value)

    def _bands(self) -> list[EqBand]:
        collected: list[EqBand] = []
        for row in range(self.bands.rowCount()):
            # cellWidget() возвращает QWidget; add_row() кладёт в ячейки именно эти типы.
            kind = cast(QComboBox, self.bands.cellWidget(row, 0))
            frequency = cast(QDoubleSpinBox, self.bands.cellWidget(row, 1))
            gain = cast(QDoubleSpinBox, self.bands.cellWidget(row, 2))
            quality = cast(QDoubleSpinBox, self.bands.cellWidget(row, 3))
            collected.append(
                EqBand(
                    kind=kind.currentData(),
                    frequency_hz=frequency.value(),
                    gain_db=gain.value(),
                    q=quality.value(),
                )
            )
        return collected

    def collect(self) -> AudioProfile:
        if self.bands.rowCount() > MAX_BANDS:
            raise DspError(f"Полос не больше {MAX_BANDS}")
        return AudioProfile(
            id=self.id_edit.text().strip() or self._selected,
            name=self.name_edit.text().strip(),
            mode=DspMode.ENHANCED,
            preamp_db=self.preamp.value(),
            bands=tuple(self._bands()),
            limiter=Limiter(
                enabled=self.limiter_on.isChecked(),
                ceiling_dbfs=self.ceiling.value(),
                lookahead_ms=self.lookahead.value(),
                release_ms=self.release.value(),
            ),
        )

    def curve_profile(self) -> AudioProfile | None:
        """Черновик для графика: имя и id не важны, но полосы и преамп — те же."""
        try:
            return AudioProfile(
                id="draft",
                name="draft",
                mode=DspMode.ENHANCED,
                preamp_db=self.preamp.value(),
                bands=tuple(self._bands()),
            )
        except DspError:
            return None

    # --- действия -------------------------------------------------------
    def _track(self, command_id: int, kind: str, profile: AudioProfile | None = None, target: str = "") -> None:
        self._pending[command_id] = _Pending(kind, profile, time.monotonic() + PENDING_TIMEOUT_S, target)

    def on_apply(self) -> None:
        try:
            profile = self.collect()
        except DspError as exc:
            self.show_status(f"Проверьте параметры: {exc}", error=True)
            return
        self._track(self._vm.apply_profile(profile), "apply", profile)
        self.show_status("Применяем…")

    def on_bypass(self) -> None:
        self._track(self._vm.set_mode("pure"), "bypass")
        self.show_status("Снимаем наши фильтры…")

    def on_save(self) -> None:
        try:
            profile = self.collect()
        except DspError as exc:
            self.show_status(f"Не сохранено: {exc}", error=True)
            return
        if self._vm.player.profiles.is_builtin(profile.id):
            self.show_status("Это встроенный профиль: задайте свой id, чтобы сохранить копию.", error=True)
            return
        self._track(self._vm.save_profile(profile), "save", profile)
        self.show_status("Сохраняем…")

    def on_delete(self) -> None:
        current = self._selected
        if self._vm.player.profiles.is_builtin(current):
            self.show_status("Встроенные профили не удаляются.", error=True)
            return
        if not self._confirm(f"Удалить профиль «{current}»?"):
            return
        self._track(self._vm.delete_profile(current), "delete", None, current)
        self.show_status("Удаляем…")

    # --- события команд -------------------------------------------------
    def handle_event(self, name: str, payload: dict[str, Any]) -> bool:
        """Принять `command_done` / `command_error`; True, если команда редактора."""
        command_id = payload.get("command_id")
        if not isinstance(command_id, int) or command_id not in self._pending:
            return False
        pending = self._pending.pop(command_id)
        if name == "command_error":
            self._failed(pending, str(payload.get("message") or "не удалось выполнить команду"))
            return True
        if name == "command_done":
            self._done(pending, bool(payload.get("fallback", False)))
            return True
        self._pending[command_id] = pending  # чужое событие с тем же id: не наше
        return False

    def _failed(self, pending: _Pending, message: str) -> None:
        prefix = {"save": "Не сохранено", "delete": "Не удалено", "apply": "Не применено", "bypass": "Не снято"}
        self.show_status(f"{prefix.get(pending.kind, 'Ошибка')}: {message}", error=True)
        if pending.kind in ("save", "delete"):
            self.fill_list(select=self._selected)

    def _done(self, pending: _Pending, fallback: bool) -> None:
        kind = pending.kind
        if kind == "save" and pending.profile is not None:
            self.fill_list(select=pending.profile.id)
            self.show_status(
                f"Сохранено: {pending.profile.id}. Чтобы включить профиль, нажмите «Применить».", kind="ok"
            )
        elif kind == "delete":
            deleted = pending.target
            self.fill_list()
            if self._selected == deleted:
                self.load_profile(self._vm.player.settings.dsp_profile)
            self.show_status(f"Удалено: {deleted}", kind="ok")
        elif kind == "apply" and pending.profile is not None:
            if fallback:
                self.show_status("Не применилось: mpv не принял профиль — состояние цепи указано выше.", kind="warning")
                return
            profile = pending.profile
            if self._vm.is_saved_profile(profile):
                self.show_status(f"Применено: «{profile.name}»", kind="ok")
            else:
                self.show_status(
                    "Применено без сохранения: после перезапуска вернётся "
                    f"«{self._vm.baseline_profile().name}». Сохраните профиль, чтобы оставить.",
                    kind="warning",
                )
            self.profile_applied.emit(profile)
        elif kind == "bypass":
            if fallback:
                self.show_status("Не снялось: mpv не принял команду — состояние цепи указано выше.", kind="warning")
            else:
                self.show_status("Наши фильтры сняты (Pure). Вернуть — кнопкой «Применить».", kind="ok")

    def expire_pending(self, now: float | None = None) -> None:
        """Команда без ответа (например, отменённая диспетчером) — не «вечное ожидание»."""
        moment = time.monotonic() if now is None else now
        expired = [key for key, item in self._pending.items() if item.deadline <= moment]
        for key in expired:
            self._pending.pop(key)
        if expired:
            self.fill_list(select=self._selected)
            self.show_status("Результат неизвестен: проверьте список профилей и состояние цепи.", kind="warning")


def _build_dialog(vm: PlayerViewModel, confirm: Callable[[str], bool] | None = None) -> Any:
    """Модальный диалог вокруг `SoundLabEditor` (гейт 5: тестовые атрибуты прежние)."""
    dialog = QDialog()
    dialog.setWindowTitle("Sound Lab")
    dialog.setObjectName("SoundLabDialog")
    dialog.resize(1040, 760)
    layout = QVBoxLayout(dialog)
    editor = SoundLabEditor(vm, confirm=confirm)
    layout.addWidget(editor, 1)
    close_button = QPushButton("Закрыть")
    close_button.clicked.connect(dialog.accept)
    editor.action_row.addWidget(close_button)

    def handle_events(events: Iterable[Any]) -> None:
        for event in events:
            editor.handle_event(event.name, event.payload)

    dialog._editor = editor  # type: ignore[attr-defined]
    dialog._load_profile = editor.load_profile  # type: ignore[attr-defined]
    dialog._on_apply = editor.on_apply  # type: ignore[attr-defined]
    dialog._on_save = editor.on_save  # type: ignore[attr-defined]
    dialog._on_delete = editor.on_delete  # type: ignore[attr-defined]
    dialog._collect = editor.collect  # type: ignore[attr-defined]
    dialog._bands = editor.bands  # type: ignore[attr-defined]
    dialog._status = editor.status  # type: ignore[attr-defined]
    dialog._add_row = editor.add_row  # type: ignore[attr-defined]
    dialog._handle_events = handle_events  # type: ignore[attr-defined]
    return dialog


def open_soundlab(vm: PlayerViewModel) -> Any:
    """Показать редактор модально. Диалог сам забирает события команд у view-model."""
    dialog = _build_dialog(vm)
    timer = QTimer(dialog)

    def tick() -> None:
        dialog._handle_events(vm.drain())
        dialog._editor.expire_pending()

    timer.timeout.connect(tick)
    timer.start(100)
    try:
        dialog.exec()
    finally:
        timer.stop()
    return dialog
