"""Моя волна: играет ли волна, источник, «Запустить» и «Пропустить» (UI-02 C2)."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from neurowave.domain import Track

from ..components.elided import ElidedLabel
from ..components.page_status import PageStatusView
from ..components.scope import Scope
from ..theme import DEEP_SPACE
from ..components.knob import Knob
from ..components.plate import Plate, counter
from ..components.keys import Lever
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
TUNE_NOTE = "Текущие настройки аккаунта здесь не видны. Из «Настроения» и «Энергии» уходит что-то одно."
KEEP, DROPPED = "не менять", "не уйдёт"
FEELINGS = {"all": "любое", "fun": "весёлое", "sad": "грустное", "active": "бодрое", "calm": "спокойное"}
SELECTIONS = {"default": "обычное", "discover": "открытия", "favorite": "любимое"}
DISLIKE_HINT = "Не рекомендовать выбранный трек. Сервис заодно убирает его из избранного."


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
        layout.setContentsMargins(6, 5, 6, 5)
        layout.setSpacing(4)
        self._vm = vm
        self._guarded = guarded
        self._likes = likes
        self._disliking: Track | None = None
        self._changed: set[int] = set()  # ручки, тронутые после последней отправки
        self._sent: tuple[int | None, ...] = ()
        self.hero = Scope()
        self.hero.setFixedHeight(174)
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
        rack_column = QVBoxLayout(rack)
        rack_column.setContentsMargins(19, 12, 19, 10)
        rack_column.setSpacing(4)
        row = QHBoxLayout()
        rack_column.addLayout(row)
        self.knobs = []
        self.values: list[QLabel] = []
        for index, name in enumerate(["Настроение", "Энергия", "Новизна", "Знакомое"]):
            column = QVBoxLayout()
            column.setSpacing(2)
            knob = Knob(name, 76, reset=50, wheel_needs_focus=True)
            knob.setValue(50)
            value = counter(KEEP)
            label = QLabel(name)
            knob.valueChanged.connect(lambda n, text=label, title=name: text.setText(f"{title}  {n}"))
            label.setText(f"{name}  {knob.value()}")
            label.setToolTip("Положение ручки от 0 до 100. Под ней показан режим, который получит сервис.")
            knob.valueChanged.connect(lambda _, i=index: self._touch(i))
            self.knobs.append(knob)
            self.values.append(value)
            for widget in [knob, label, value]:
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
        self.skip_button = Lever("Пропустить    ▶▶")
        self.skip_button.setObjectName("PrimaryButton")
        self.skip_button.setMinimumHeight(60)
        self.skip_button.setAccessibleName("Пропустить трек волны")
        self.skip_button.clicked.connect(lambda: guarded("Пропустить", vm.next))
        buttons.addWidget(self.skip_button)
        row.addLayout(buttons, 2)
        self.tune_note = QLabel(TUNE_NOTE)
        self.tune_note.setObjectName("Muted")
        self.tune_note.setWordWrap(True)
        self.tune_note.setStyleSheet("font-size: 11px;")
        rack_column.addWidget(self.tune_note)
        layout.addWidget(rack)
        self.state_view = PageStatusView(on_retry=self.reload)
        layout.addWidget(self.state_view)
        bar = QHBoxLayout()
        caption = QLabel("  История волны")
        caption.setStyleSheet(f"font-size: 16px; font-weight: bold; border-left: 4px solid {DEEP_SPACE.mint};")
        bar.addWidget(caption)
        bar.addWidget(self.heading)
        self.result = ElidedLabel()
        bar.addWidget(self.result, 1)
        self.dislike = QPushButton("Не нравится")
        self.dislike.clicked.connect(lambda: self._dislike(self.history.selected_track()))
        self.dislike.setEnabled(False)
        self.dislike.setToolTip(DISLIKE_HINT)
        bar.addWidget(self.dislike)
        layout.addLayout(bar)
        self.history: TrackTable = TrackTable(vm, guarded, likes=likes)
        if getattr(catalog, "can_dislike_wave", lambda: False)():
            self.history.negative_feedback = self._dislike
            self.history.setColumnWidth(COL_SOURCE, 100)
        self.history.setMinimumHeight(135)
        self.history.selectionModel().selectionChanged.connect(self._selection)
        self.history.setToolTip("Сердце добавляет трек в избранное, минус отмечает «Не нравится».")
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
        if track and catalog and self._loader and self._wave_active and "wave-dislike" not in self._pending:
            self._pending.add("wave-dislike")
            self._disliking = track
            self._selection()
            self._loader.request(
                "wave-dislike",
                lambda: catalog.dislike_wave(track),
                "отметить «Не нравится»",
                "Сервис не принял отметку",
            )

    def _disliked(self) -> None:
        """Сервис подтвердил: снять сердце и уйти с трека, если он всё ещё играет."""
        track = self._disliking
        if track is None:
            return
        if self._likes is not None:
            self._likes.revoke(track)
        current = self._vm.snapshot().track
        if current is not None and current.key == track.key:
            self._guarded("Пропустить", self._vm.next)

    # --- настройки подбора ------------------------------------------------
    def _touch(self, index: int) -> None:
        self._changed.add(index)
        self._describe()
        self._sync_apply()

    def _tune_values(self) -> tuple[int | None, ...]:
        return tuple(knob.value() if i in self._changed else None for i, knob in enumerate(self.knobs))

    def _can_tune(self) -> bool:
        ready = self._state.status is PageStatus.READY
        return ready and bool(getattr(self._catalog, "can_tune_wave", lambda: False)())

    def _sync_apply(self) -> None:
        self.apply_knobs.setEnabled(self._can_tune() and bool(self._changed) and "wave-tune" not in self._pending)

    def _describe(self) -> None:
        describe = getattr(self._catalog, "describe_wave", None)
        if not self._can_tune() or describe is None:
            self.mode.setText("Настройки недоступны")
            words = [KEEP] * 4
        else:
            choice = describe(self._tune_values())
            feeling = FEELINGS.get(choice.feeling or "", KEEP)
            selection = SELECTIONS.get(choice.selection or "", KEEP)
            words = [feeling, feeling, selection, selection]
            if choice.feeling_from:
                words[0 if choice.feeling_from == "energy" else 1] = DROPPED
            self.mode.setText(f"{feeling.capitalize()}  ·  {selection}" if self._changed else "Ничего не изменено")
        for label, word in zip(self.values, words, strict=True):
            label.setText(word)

    def _tune(self):
        catalog = self._catalog
        if catalog and self._loader and self._changed:
            values = self._sent = self._tune_values()
            self._pending.add("wave-tune")
            self._sync_apply()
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
            if result.state.items and result.key == "wave-tune":
                # Ручку, повёрнутую во время отправки, оставляем изменённой.
                self._changed -= {i for i, sent in enumerate(self._sent) if sent == self.knobs[i].value()}
            elif result.state.items:
                self._disliked()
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
        self.start_button.setText("Новая волна" if self._wave_active else "Запустить волну")
        self.heading.setText("В эфире" if self._wave_active else "Не в эфире")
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
        can_tune = self._can_tune()
        for knob in self.knobs:
            knob.setEnabled(can_tune)
        self.tune_note.setVisible(can_tune)
        self._describe()
        self._sync_apply()
        self._selection()
        self.start_button.setEnabled(ready)
        self.start_button.setToolTip("" if ready else state.message)
        can_skip = ready and self._wave_active
        self.skip_button.setEnabled(can_skip)
        self.skip_button.setToolTip("" if can_skip else (state.message if not ready else SKIP_HINT_OFF))
