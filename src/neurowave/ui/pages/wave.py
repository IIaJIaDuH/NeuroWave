"""Моя волна: играет ли волна, источник, «Запустить» и «Пропустить» (UI-02 C2)."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from neurowave.domain import Track

from ..components.elided import ElidedLabel
from ..components.page_status import PageStatusView
from ..components.scope import Scope
from ..components.knob import Knob
from ..components.plate import Plate, counter
from ..components.track_table import TrackTable, COL_SOURCE
from ..data.like_controller import LikeController
from ..data.catalog import CatalogGateway
from ..data.loader import Loader, LoadResult
from ..data.page_state import PageState, PageStatus
from ..viewmodel import PlayerViewModel, UiState
from .common import NO_CATALOG, Guarded
from .scroll import scrollable

WAVE_KEY = "wave"
WAVE_ON = "Волна играет"
WAVE_OFF = "Волна не запущена"
NOTE = "Рекомендации подбирает сервис"
SKIP_HINT_OFF = "Пропуск доступен, пока играет волна"


def _known(title: str) -> list[str]:
    """Пустое название источника — «пусто», а не пустая строка в подписи."""
    return [title] if title else []


class WavePage:
    def __init__(
        self,
        vm: PlayerViewModel,
        guarded: Guarded,
        catalog: CatalogGateway | None = None,
        loader: Loader | None = None,
        likes: LikeController | None = None,
    ) -> None:
        self._catalog = catalog
        self._loader = loader
        self._generation = 0
        self._requested = False
        self._wave_active = False
        self._track: Track | None = None
        self._state: PageState[str] = PageState.loading()
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(18, 12, 18, 12)
        layout.setSpacing(8)
        self._vm = vm
        self.hero = Scope()
        self.hero.setFixedHeight(148)
        self.status = counter()
        self.start_button = QPushButton("Запустить волну")
        self.start_button.clicked.connect(lambda: guarded("Волна", vm.start_wave))
        self.start_button.setObjectName("PrimaryButton")
        self.heading = QLabel()
        self.heading.setObjectName("Legend")
        self.source = QLabel()
        self.source.setObjectName("Muted")
        self.note = QLabel(NOTE)
        self.note.setObjectName("Muted")
        self.current_track = ElidedLabel()
        self.current_track.setTextFormat(Qt.TextFormat.PlainText)
        head = QHBoxLayout()
        head.addWidget(self.status)
        head.addWidget(self.source)
        head.addWidget(self.note)
        head.addWidget(self.current_track, 1)
        head.addWidget(self.start_button)
        layout.addLayout(head)
        layout.addWidget(self.hero)
        rack = Plate()
        row = QHBoxLayout(rack)
        row.setContentsMargins(19, 12, 19, 12)
        self.knobs = []
        for name in ["Настроение", "Энергия", "Новизна", "Знакомое"]:
            column = QVBoxLayout()
            column.setSpacing(2)
            knob = Knob(name, 67, reset=50, wheel_needs_focus=True)
            knob.setValue(50)
            value = counter("50 %")
            label = QLabel(name)
            knob.valueChanged.connect(lambda n, v=value: v.setText(f"{n} %"))
            knob.valueChanged.connect(self._describe)
            self.knobs.append(knob)
            for widget in [label, knob, value]:
                column.addWidget(widget, 0, Qt.AlignmentFlag.AlignCenter)
            row.addLayout(column, 1)
        buttons = QVBoxLayout()
        self.mode = QLabel()
        self.mode.setObjectName("Muted")
        self.mode.setAlignment(Qt.AlignmentFlag.AlignCenter)
        buttons.addWidget(self.mode)
        self.apply_knobs = QPushButton("Применить в сервисе")
        self.apply_knobs.setToolTip("Сохранить режим подбора в аккаунте. На текущий трек не влияет.")
        self.apply_knobs.clicked.connect(self._tune)
        buttons.addWidget(self.apply_knobs)
        self.skip_button = QPushButton("Пропустить    ▶▶")
        self.skip_button.setObjectName("PrimaryButton")
        self.skip_button.setMinimumHeight(42)
        self.skip_button.setAccessibleName("Пропустить трек волны")
        self.skip_button.clicked.connect(lambda: guarded("Пропустить", vm.next))
        buttons.addWidget(self.skip_button)
        row.addLayout(buttons, 2)
        layout.addWidget(rack)
        self.state_view = PageStatusView(on_retry=self.reload)
        layout.addWidget(self.state_view)
        bar = QHBoxLayout()
        bar.addWidget(QLabel("История волны"))
        bar.addWidget(self.heading)
        self.result = ElidedLabel()
        bar.addWidget(self.result, 1)
        self.dislike = QPushButton("Не нравится")
        self.dislike.clicked.connect(lambda: self._dislike(self.history.selected_track()))
        self.dislike.setEnabled(False)
        bar.addWidget(self.dislike)
        layout.addLayout(bar)
        self.history: TrackTable = TrackTable(vm, guarded, likes=likes)
        if getattr(catalog, "can_dislike_wave", lambda: False)():
            self.history.negative_feedback = self._dislike
            self.history.setColumnWidth(COL_SOURCE, 100)
        self.history.setMinimumHeight(135)
        self.history.selectionModel().selectionChanged.connect(self._selection)
        self.history.setToolTip("Выберите трек для отзыва. Сердце добавляет его в избранное.")
        layout.addWidget(self.history, 1)
        self._history: tuple[Track, ...] = ()
        self._pending: set[str] = set()
        self.widget = scrollable(body)
        self._describe()
        if catalog is None or loader is None:
            self._set_state(PageState.unsupported(NO_CATALOG))
        else:
            self._set_state(PageState.loading())

    # --- данные ---------------------------------------------------------
    @property
    def page_state(self) -> PageState[str]:
        return self._state

    def reload(self) -> None:
        catalog = self._catalog
        loader = self._loader
        if catalog is None or loader is None:
            self._set_state(PageState.unsupported(NO_CATALOG))
            return
        self._set_state(PageState.loading())
        self._generation = loader.request(
            WAVE_KEY, lambda: _known(catalog.wave_source()), "определить источник волны", "Источник волны неизвестен"
        )

    def on_show(self) -> None:
        if not self._requested:
            self._requested = True
            self.reload()

    def _selection(self, *args):
        ready = "wave-dislike" not in self._pending and self._wave_active and self.history.negative_feedback is not None
        self.history.feedback_enabled = ready
        self.dislike.setEnabled(ready and self.history.selected_track() is not None)
        self.history.viewport().update()

    def _dislike(self, track: Track | None):
        catalog = self._catalog
        if track and catalog and self._loader and self._wave_active:
            self._pending.add("wave-dislike")
            self._selection()
            self._loader.request(
                "wave-dislike", lambda: catalog.dislike_wave(track), "отправить отзыв", "Сервис не принял отзыв"
            )

    def _describe(self):
        mood, energy, new, familiar = (k.value() for k in self.knobs)
        feeling = "Любое"
        if max(abs(mood - 50), abs(energy - 50)) >= 15:
            if abs(energy - 50) > abs(mood - 50):
                feeling = "Бодрое" if energy > 50 else "Спокойное"
            else:
                feeling = "Весёлое" if mood > 50 else "Грустное"
        selection = "открытия" if new - familiar >= 15 else "любимое" if familiar - new >= 15 else "обычный подбор"
        self.mode.setText(f"{feeling}  ·  {selection}")

    def _tune(self):
        catalog = self._catalog
        if catalog and self._loader:
            values = tuple(k.value() for k in self.knobs)
            self._pending.add("wave-tune")
            self.apply_knobs.setEnabled(False)
            self.result.set_full_text("Применяем…")
            self._loader.request(
                "wave-tune", lambda: catalog.tune_wave(values), "настроить волну", "Настройки отклонены"
            )

    def handles(self, key: str) -> bool:
        return key in (WAVE_KEY, "wave-tune", "wave-dislike")

    def apply(self, result: LoadResult) -> None:
        if result.key in ("wave-tune", "wave-dislike"):
            self._pending.discard(result.key)
            self.result.set_full_text(result.state.items[0] if result.state.items else result.state.message)
            self._render()
            return
        if result.key != WAVE_KEY or result.generation != self._generation:
            return
        self._set_state(result.state)

    def update_state(self, snap: UiState) -> None:
        self.hero.snapshot(snap)
        live_track = snap.track if snap.wave_active else None
        if (self._wave_active, self._track) == (snap.wave_active, live_track):
            return
        self._wave_active = snap.wave_active
        self._track = live_track
        if live_track:
            self._history = (live_track,) + tuple(tr for tr in self._history if tr.key != live_track.key)[:49]
            self.history.set_tracks(self._history)
        self._render()

    # --- вид ------------------------------------------------------------
    def _set_state(self, state: PageState[str]) -> None:
        self._state = state
        self._render()

    def _render(self) -> None:
        state = self._state
        ready = state.status is PageStatus.READY
        self.status.setText(WAVE_ON if self._wave_active else WAVE_OFF)
        self.heading.setText("В эфире" if self._wave_active else "О волне")
        track = self._track
        self.current_track.setVisible(track is not None)
        if track is not None:
            self.current_track.set_full_text(" · ".join(part for part in (track.title, track.artists_line) if part))
        if ready:
            self.source.setText(f"Источник: {state.items[0]}")
        else:
            self.source.setText("")
        self.source.setVisible(ready)
        self.note.setVisible(ready and track is None)
        self.state_view.setVisible(not ready)
        if not ready:
            self.state_view.show_state(state)
        # Кнопки видны всегда: без возможности они выключены, а причина написана рядом.
        can_tune = ready and getattr(self._catalog, "can_tune_wave", lambda: False)()
        for knob in self.knobs:
            knob.setEnabled(can_tune)
        self.apply_knobs.setEnabled(can_tune and "wave-tune" not in self._pending)
        if not can_tune:
            self.mode.setText("Настройки недоступны")
        else:
            self._describe()
        self._selection()
        self.start_button.setEnabled(ready)
        self.start_button.setToolTip("" if ready else state.message)
        can_skip = ready and self._wave_active
        self.skip_button.setEnabled(can_skip)
        self.skip_button.setToolTip("" if can_skip else (state.message if not ready else SKIP_HINT_OFF))
