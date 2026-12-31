"""Страница Sound Lab (UI-03): состояние цепи, расчётная АЧХ, A/B, откат, редактор.

Страница не трогает плеер: команды уходят через `PlayerViewModel`, успех
показывается только после `command_done` с id своей команды (гейт 1).
A — подтверждённый профиль на момент открытия (или последнего «Применить»),
B — черновик из редактора. Переключение — предпросмотр: `settings.dsp_profile`
не меняется (гейт 2).
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import (
    QHBoxLayout,
    QGridLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ...audio.dsp_profiles import AudioProfile, DspError
from ..components.dsp_status import DspStatusPanel
from ..components.eq_graph import CAPTION, POINTS, EqGraph
from ..components.icons import icon
from ..components.spectrum import AnalyzerCard
from ..components.fader import Rack
from ..data.eq_curve import level_match_preamp, log_frequencies
from ..soundlab import PENDING_TIMEOUT_S, SoundLabEditor, sentence
from ..theme import DEEP_SPACE
from ..viewmodel import PlayerViewModel, UiState
from .scroll import scrollable

SWITCHING = "Переключаем…"
LEVEL_MATCH_NOTE = "Подобран по расчётному пику A: это оценка по расчёту, а не гарантия отсутствия клиппинга."
DRAFT_CHANGED_NOTE = "Черновик изменён — нажмите «B», чтобы услышать правки."


@dataclass
class _AbPending:
    kind: str  # "a", "b" или "revert"
    profile: AudioProfile
    deadline: float


#: Длиннее — обрезка «…» на кнопках A и «Вернуть» (полное имя в подсказке).
BUTTON_NAME_LIMIT = 24


def _short(name: str, limit: int = BUTTON_NAME_LIMIT) -> str:
    return name if len(name) <= limit else name[: limit - 1].rstrip() + "…"


class _ResponsiveColumns(QWidget):
    """Keep the graph and editor side by side on wide windows and stack them on narrow ones."""

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("SoundLabColumns")
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setHorizontalSpacing(18)
        self._grid.setVerticalSpacing(18)
        self._first: QWidget | None = None
        self._second: QWidget | None = None
        self._stacked: bool | None = None
        self._viewport: QWidget | None = None

    def watch_viewport(self, viewport: QWidget) -> None:
        self._viewport = viewport
        viewport.installEventFilter(self)
        self._arrange(viewport.width() < 1200)

    def eventFilter(self, watched: Any, event: QEvent) -> bool:
        if watched is self._viewport and event.type() == QEvent.Type.Resize:
            self._arrange(self._viewport.width() < 1200)
        return super().eventFilter(watched, event)

    def set_content(self, first: QWidget, second: QWidget) -> None:
        self._first, self._second = first, second
        viewport_width = self._viewport.width() if self._viewport is not None else self.width()
        self._arrange(viewport_width < 1200)

    def _arrange(self, stacked: bool) -> None:
        if self._first is None or self._second is None or stacked == self._stacked:
            return
        self._grid.removeWidget(self._first)
        self._grid.removeWidget(self._second)
        if stacked:
            self._grid.addWidget(self._first, 0, 0)
            self._grid.addWidget(self._second, 1, 0)
            self._grid.setColumnStretch(0, 1)
            self._grid.setColumnStretch(1, 0)
            self._grid.setRowStretch(0, 0)
            self._grid.setRowStretch(1, 1)
        else:
            self._grid.addWidget(self._first, 0, 0)
            self._grid.addWidget(self._second, 0, 1)
            self._grid.setColumnStretch(0, 5)
            self._grid.setColumnStretch(1, 7)
            self._grid.setRowStretch(0, 1)
            self._grid.setRowStretch(1, 0)
        self._stacked = stacked
        self.updateGeometry()
        parent = self.parentWidget()
        if parent is not None:
            parent.updateGeometry()


class SoundLabPage:
    """Раздел окна; `widget` — прокручиваемая обёртка для QStackedWidget."""

    def __init__(self, vm: PlayerViewModel, confirm: Callable[[str], bool] | None = None) -> None:
        self._vm = vm
        self._pending: dict[int, _AbPending] = {}
        self._view = "A"
        self._seen_profile: str | None = None
        self._a: AudioProfile = vm.baseline_profile()
        self._freqs = log_frequencies(POINTS)

        body = QWidget()
        body.setObjectName("SoundLabPage")
        layout = QVBoxLayout(body)
        layout.setContentsMargins(7, 6, 7, 6)
        layout.setSpacing(5)
        title = QLabel("Sound Lab")
        title.setObjectName("PageTitle")
        banner = QHBoxLayout()
        banner.addWidget(title)
        layout.addLayout(banner)
        intro = QLabel("Настройте характер звучания и сравните профили на ходу.")
        intro.setObjectName("Muted")
        intro.hide()

        self.panel = DspStatusPanel()
        banner.addWidget(self.panel, 1)
        self.analyzer = AnalyzerCard(vm)

        columns = _ResponsiveColumns()
        layout.addWidget(columns, 1)

        left = QVBoxLayout()
        left.setSpacing(12)
        left_card = QWidget()
        left_card.setObjectName("SoundLabCard")
        left_card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        left_card.setStyleSheet(
            f"#SoundLabCard {{ background-color: {DEEP_SPACE.panel}; border: 1px solid {DEEP_SPACE.border}; "
            f"border-radius: {DEEP_SPACE.radius_card}px; }}"
        )
        left_card.setLayout(left)
        left.setContentsMargins(16, 12, 16, 16)
        self.caption = QLabel(CAPTION)
        self.caption.setObjectName("Muted")
        self.graph = EqGraph()
        legend = QHBoxLayout()
        meter = QLabel("СРАВНЕНИЕ  A/B")
        meter.setObjectName("RackLabel")
        legend.addWidget(meter)
        legend.addStretch(1)
        legend.addWidget(self.caption)
        left.addLayout(legend)
        left.addWidget(self.graph, 1)

        ab = QHBoxLayout()
        self.a_button = QPushButton()
        self.b_button = QPushButton("B: черновик")
        for button in (self.a_button, self.b_button):
            button.setCheckable(True)
            button.setMinimumHeight(42)
            button.setObjectName("SegmentedTab")
            ab.addWidget(button)
        ab.addStretch(1)
        left.addLayout(ab)
        # «Вернуть» — во втором ряду: длинное имя профиля в одном ряду с A/B
        # распирало колонку графика и выдавливало редактор за край.
        match = QHBoxLayout()
        self.revert_button = QPushButton()
        self.revert_button.setMinimumHeight(40)
        self.revert_button.setIcon(icon("back", DEEP_SPACE.ivory, 18))
        match.addWidget(self.revert_button)
        self.match_button = QPushButton("Выровнять уровень B")
        self.match_button.setIcon(icon("wave", DEEP_SPACE.cyan, 18))
        match.addWidget(self.match_button)
        match.addStretch(1)
        left.addLayout(match)
        self.match_note = QLabel("")
        self.match_note.setObjectName("Muted")
        self.match_note.setWordWrap(True)
        left.addWidget(self.match_note)
        self.ab_status = QLabel("")
        self.ab_status.setWordWrap(True)
        self.ab_status.setObjectName("Muted")
        left.addWidget(self.ab_status)

        self.editor = SoundLabEditor(vm, confirm=confirm)
        self.editor.setMinimumWidth(0)
        self.editor.setObjectName("SoundLabEditorCard")
        self.editor.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.editor.setStyleSheet(
            f"#SoundLabEditorCard {{ background-color: {DEEP_SPACE.panel}; border: 1px solid {DEEP_SPACE.border}; "
            f"border-radius: {DEEP_SPACE.radius_card}px; }}"
        )
        # Пульт, анализатор и колонки получают родителя в порядке экрана: так же идёт Tab.
        self.rack = Rack(self.editor, vm)
        layout.insertWidget(1, self.rack)
        layout.insertWidget(2, self.analyzer)
        columns.set_content(left_card, self.editor)
        self.rack.preview.clicked.connect(lambda: self.switch("B"))

        self.a_button.clicked.connect(lambda: self.switch("A"))
        self.b_button.clicked.connect(lambda: self.switch("B"))
        self.revert_button.clicked.connect(self.revert)
        self.match_button.clicked.connect(self.match_level)
        self.editor.draft_changed.connect(self._on_draft_changed)
        self.editor.profile_applied.connect(self._on_applied)

        self.widget: QScrollArea = scrollable(body)
        self.widget.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body.setMinimumWidth(0)
        columns.watch_viewport(self.widget.viewport())
        self._refresh_labels()
        self._redraw()

    # --- вид ------------------------------------------------------------
    @property
    def view(self) -> str:
        return self._view

    @property
    def reference(self) -> AudioProfile:
        return self._a

    def _show(self, text: str, kind: str = "") -> None:
        self.ab_status.setText(text)
        self.ab_status.setObjectName({"error": "StatusError", "warning": "Warning"}.get(kind, "Muted"))
        style = self.ab_status.style()
        style.unpolish(self.ab_status)
        style.polish(self.ab_status)

    def _refresh_labels(self) -> None:
        busy = bool(self._pending)
        short = _short(self._a.name)
        self.a_button.setText(f"A: {short}")
        self.a_button.setToolTip(f"A: {self._a.name}")
        self.a_button.setChecked(self._view == "A")
        self.b_button.setChecked(self._view == "B")
        self.revert_button.setText(f"Вернуть «{short}»")
        self.revert_button.setToolTip(f"Вернуть «{self._a.name}»")
        self.rack.preview.setEnabled(not busy)
        self.revert_button.setEnabled(not busy)
        self.a_button.setEnabled(not busy)
        self.b_button.setEnabled(not busy)

    def _redraw(self) -> None:
        draft = self.editor.curve_profile()
        self.graph.set_profiles(draft, self._a, "B: черновик", f"A: {self._a.name}")

    def _on_draft_changed(self) -> None:
        self._redraw()
        if self._view == "B" and not self._pending:
            self._show(DRAFT_CHANGED_NOTE)

    def _on_applied(self, profile: AudioProfile) -> None:
        self._a = profile
        self._view = "A"
        self._refresh_labels()
        self._redraw()

    # --- кадр -----------------------------------------------------------
    def update_state(self, snap: UiState) -> None:
        self.panel.update_state(snap)
        self.analyzer.update_state(snap)
        self.rack.pure.setChecked(snap.profile_mode == "pure" and not snap.dsp_unknown)
        self.rack.meter.set_level(snap.applied_volume / 100, self._vm.franky_reduced_motion)
        now = time.monotonic()
        self.editor.expire_pending(now)
        expired = [key for key, item in self._pending.items() if item.deadline <= now]
        for key in expired:
            self._pending.pop(key)
        if expired:
            self._show("Результат неизвестен: проверьте состояние цепи выше.", "warning")
            self._refresh_labels()
        # Профиль сменили снаружи (плеер-бар): A следует за подтверждённым
        # сохранённым. Реагируем только на смену id и только на сохранённый
        # профиль: применённый несохранённый черновик остаётся эталоном A.
        changed = self._seen_profile is not None and snap.profile_id != self._seen_profile
        self._seen_profile = snap.profile_id
        if (
            changed
            and self._view == "A"
            and not self._pending
            and snap.dsp_confirmed
            and not snap.dsp_fallback
            and self._vm.baseline_profile().id == snap.profile_id
            and snap.profile_id != self._a.id
        ):
            self._a = self._vm.baseline_profile()
            self._refresh_labels()
            self._redraw()

    # --- A/B ------------------------------------------------------------
    def switch(self, which: str) -> None:
        if which == "A":
            profile = self._a
            if self._view == "A":
                self._refresh_labels()
                return
        else:
            try:
                profile = self.editor.collect()
            except DspError as exc:
                self._show(f"Проверьте параметры: {exc}", "error")
                self._refresh_labels()
                return
        command_id = self._vm.preview_profile(profile)
        self._pending[command_id] = _AbPending(which.lower(), profile, time.monotonic() + PENDING_TIMEOUT_S)
        self._show(SWITCHING)
        self._refresh_labels()

    def revert(self) -> None:
        profile = self._a
        if self._vm.is_saved_profile(profile):
            command_id = self._vm.set_profile(profile.id)
        else:
            command_id = self._vm.preview_profile(profile)
        self._pending[command_id] = _AbPending("revert", profile, time.monotonic() + PENDING_TIMEOUT_S)
        self._show(SWITCHING)
        self._refresh_labels()

    def match_level(self) -> None:
        try:
            draft = self.editor.collect()
        except DspError as exc:
            self._show(f"Проверьте параметры: {exc}", "error")
            return
        preamp = level_match_preamp(self._a, draft, self._freqs)
        self.editor.set_preamp(preamp)
        self.match_note.setText(f"Преамп B: {self.editor.preamp.value():+.1f} дБ. {LEVEL_MATCH_NOTE}")

    # --- события команд ---------------------------------------------------
    def handle_event(self, name: str, payload: dict[str, Any]) -> None:
        """Раздать `command_done`/`command_error` по id: свои — странице, прочие — редактору."""
        command_id = payload.get("command_id")
        if name not in ("command_done", "command_error") or not isinstance(command_id, int):
            return
        pending = self._pending.pop(command_id, None)
        if pending is None:
            self.editor.handle_event(name, payload)
            return
        if name == "command_error":
            self._show(sentence(str(payload.get("message") or "не удалось выполнить команду")), "error")
        else:
            self._finished(pending, bool(payload.get("fallback", False)))
        self._refresh_labels()

    def _finished(self, pending: _AbPending, fallback: bool) -> None:
        if fallback:
            self._show("Не переключилось: mpv не принял профиль — см. состояние цепи выше.", "warning")
            return
        if pending.kind == "b":
            self._view = "B"
            self._show(
                f"Слушаете B: черновик (не сохранён). После перезапуска вернётся «{self._vm.baseline_profile().name}»."
            )
        elif pending.kind == "a":
            self._view = "A"
            self._show(f"Слушаете A: «{self._a.name}»")
        else:
            self._view = "A"
            self._show(f"Возвращено: «{pending.profile.name}»")


def soundlab_page(vm: PlayerViewModel, confirm: Callable[[str], bool] | None = None) -> SoundLabPage:
    return SoundLabPage(vm, confirm=confirm)
