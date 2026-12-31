"""Моя волна: играет ли волна, источник, «Запустить» и «Пропустить» (UI-02 C2)."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QResizeEvent
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from neurowave.domain import Track

from ..components.elided import ElidedLabel
from ..components.page_status import PageStatusView
from ..components.scope import Scope
from ..theme import DEEP_SPACE
from ..components.knob import Knob
from ..components.icons import icon
from ..components.plate import Plate, Tag, counter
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


class _Fit(QObject):
    """Сообщает ширину видимой области страницы."""

    def __init__(self, apply: Callable[[int], None]) -> None:
        super().__init__()
        self._apply = apply

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        if isinstance(event, QResizeEvent):
            self._apply(event.size().width())
        return False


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
        layout.setContentsMargins(5, 4, 5, 3)
        layout.setSpacing(2)
        self._vm = vm
        self._guarded = guarded
        self._likes = likes
        self._disliking: Track | None = None
        self._changed: set[int] = set()  # ручки, тронутые после последней отправки
        self._sent: tuple[int | None, ...] = ()
        self.hero = Scope()
        self.hero.setMinimumHeight(176)
        self.hero.setMaximumHeight(320)
        self.status = QLabel()
        self.status.setStyleSheet(f"color: {DEEP_SPACE.mint}; font-size: 15px; letter-spacing: 0.8px;")
        self.start_button = QPushButton("Запустить волну")
        self.start_button.clicked.connect(lambda: guarded("Волна", vm.start_wave))
        self.start_button.setObjectName("PrimaryButton")
        self.heading = QLabel()
        self.heading.setObjectName("Legend")
        self.source = QLabel()
        self.source.setObjectName("Muted")
        self.note = QLabel(NOTE)
        self.note.setObjectName("Muted")
        # Подписи лежат прямо на экране осциллографа.
        glass = QVBoxLayout(self.hero)
        glass.setContentsMargins(34, 24, 34, 26)
        head = QHBoxLayout()
        head.setSpacing(12)
        led = QLabel("●")
        led.setStyleSheet(f"color: {DEEP_SPACE.mint}; font-size: 13px;")
        head.addWidget(led)
        head.addWidget(self.status)
        head.addStretch(1)
        self.on_air = Tag("")
        self.on_air.setMaximumWidth(460)
        head.addWidget(self.on_air)
        glass.addLayout(head)
        glass.addStretch(1)
        foot = QHBoxLayout()
        foot.addStretch(1)
        foot.addWidget(self.note)
        foot.addWidget(self.source)
        glass.addLayout(foot)
        layout.addWidget(self.hero, 5)
        bank = QHBoxLayout()
        bank.setSpacing(2)
        rack = Plate()
        rack.setFixedHeight(152)
        row = QHBoxLayout(rack)
        row.setContentsMargins(22, 9, 22, 11)
        row.setSpacing(4)
        self.knobs = []
        self.values: list[QLabel] = []
        ends = ("тёмное → светлое", "покой → драйв", "привычное → новое", "редкое → любимое")
        for index, name in enumerate(["Настроение", "Энергия", "Новизна", "Знакомое"]):
            column = QVBoxLayout()
            column.setSpacing(0)
            knob = Knob(name, 74, reset=50, wheel_needs_focus=True)
            knob.setValue(50)
            value = QLabel(KEEP)  # режим, который получит сервис
            value.setObjectName("Lime")
            label = QLabel(name)
            label.setStyleSheet("font-size: 15px;")
            number = counter(str(knob.value()))
            number.setFixedSize(66, 27)
            number.setStyleSheet("padding: 0; font-size: 17px;")
            knob.valueChanged.connect(lambda n, text=number: text.setText(str(n)))
            label.setToolTip(f"{ends[index].capitalize()}. Ниже положение ручки и режим, который получит сервис.")
            knob.valueChanged.connect(lambda _, i=index: self._touch(i))
            self.knobs.append(knob)
            self.values.append(value)
            for widget in [knob, label, value, number]:
                column.addWidget(widget, 0, Qt.AlignmentFlag.AlignCenter)
            row.addLayout(column, 1)
        bank.addWidget(rack, 1)
        box = Plate()
        box.setFixedHeight(152)
        box.setFixedWidth(214)
        self._box = box
        buttons = QVBoxLayout(box)
        buttons.setContentsMargins(20, 12, 20, 12)
        buttons.setSpacing(5)
        caption = QLabel("ПАРАМЕТРЫ ВОЛНЫ")
        caption.setObjectName("RackLabel")
        buttons.addWidget(caption)
        self.mode = ElidedLabel()
        self.mode.setObjectName("Muted")
        buttons.addWidget(self.mode)
        self.apply_knobs = QPushButton("Применить в сервисе")
        self.apply_knobs.setToolTip("Сохранить режим подбора в аккаунте. На текущий трек не влияет.\n" + TUNE_NOTE)
        self.apply_knobs.clicked.connect(self._tune)
        buttons.addWidget(self.apply_knobs)
        buttons.addWidget(self.start_button)
        bank.addWidget(box)
        self.skip_button = Lever("Пропустить", "МОЯ ВОЛНА")
        self.skip_button.setAccessibleName("Пропустить трек волны")
        self.skip_button.clicked.connect(lambda: guarded("Пропустить", vm.next))
        bank.addWidget(self.skip_button)
        layout.addLayout(bank)
        self.tune_note = ElidedLabel(TUNE_NOTE)  # перенос строк растягивал бы страницу за нижний край
        self.tune_note.setObjectName("Muted")
        history = Plate()
        history_column = QVBoxLayout(history)
        history_column.setContentsMargins(17, 10, 17, 14)
        history_column.setSpacing(5)
        layout.addWidget(history, 6)
        self.state_view = PageStatusView(on_retry=self.reload)
        history_column.addWidget(self.state_view)
        bar = QHBoxLayout()
        bar.setSpacing(10)
        glyph = QLabel()
        glyph.setPixmap(icon("wave", DEEP_SPACE.mint, 24).pixmap(24, 24))
        bar.addSpacing(8)
        bar.addWidget(glyph)
        caption = QLabel("История волны")
        caption.setStyleSheet("font-size: 18px;")
        bar.addWidget(caption)
        bar.addWidget(self.heading)
        self.result = ElidedLabel()
        bar.addWidget(self.result, 1)
        self.dislike = QPushButton("Не нравится")
        self.dislike.clicked.connect(lambda: self._dislike(self.history.selected_track()))
        self.dislike.setEnabled(False)
        self.dislike.setToolTip(DISLIKE_HINT)
        bar.addWidget(self.dislike)
        history_column.addLayout(bar)
        history_column.addWidget(self.tune_note)
        self.history: TrackTable = TrackTable(vm, guarded, likes=likes)
        if getattr(catalog, "can_dislike_wave", lambda: False)():
            self.history.negative_feedback = self._dislike
            self.history.setColumnWidth(COL_SOURCE, 100)
        self.history.setMinimumHeight(135)
        self.history.selectionModel().selectionChanged.connect(self._selection)
        self.history.setToolTip("Сердце добавляет трек в избранное, минус отмечает «Не нравится».")
        history_column.addWidget(self.history, 1)
        self._fit = _Fit(self.fit)
        self._history: tuple[Track, ...] = ()
        self._pending: set[str] = set()
        self.widget = scrollable(body)
        self._rack, self._narrow = rack, False
        self.widget.viewport().installEventFilter(self._fit)
        self._describe()
        if catalog is None or loader is None:
            self._set_state(PageState.unsupported(NO_CATALOG))
        else:
            self._set_state(PageState.loading())

    def fit(self, width: int) -> None:
        """В узком окне рычаг и параметры ужимаются, чтобы ряд не уходил за край."""
        narrow = width < 930
        if narrow == self._narrow:
            return
        self._narrow = narrow
        self.skip_button.setFixedSize(*((222, 113) if narrow else (298, 152)))
        self._box.setFixedWidth(196 if narrow else 214)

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
            self.mode.set_full_text("Настройки недоступны")
            words = [KEEP] * 4
        else:
            choice = describe(self._tune_values())
            feeling = FEELINGS.get(choice.feeling or "", KEEP)
            selection = SELECTIONS.get(choice.selection or "", KEEP)
            words = [feeling, feeling, selection, selection]
            if choice.feeling_from:
                words[0 if choice.feeling_from == "energy" else 1] = DROPPED
            self.mode.set_full_text(f"{feeling.capitalize()}  ·  {selection}" if self._changed else "Ничего не изменено")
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
        self.on_air.setVisible(track is not None)
        if track is not None:
            self.on_air.setText(" • ".join(part for part in (track.title, track.artists_line) if part))
            self.on_air.setToolTip(self.on_air.text())
            self.on_air.updateGeometry()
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
