"""Главная: hero «Моя волна» и «Недавно слушали» из локальной истории (UI-02)."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QScrollArea, QSizePolicy, QVBoxLayout, QWidget

from neurowave.domain import Track

from ..components.page_status import StatefulArea
from ..components.track_table import TrackTable
from ..components.wave_art import WaveHero
from ..components.shelf import Shelf
from ..components.plate import Plate
from ..components.track_card import TrackCard
from ..theme import DEEP_SPACE as t
from PySide6.QtWidgets import QPushButton
from ..components.keys import InstrumentKey
from collections.abc import Callable
from ..data.catalog import CatalogGateway
from ..data.like_controller import LikeController
from ..data.loader import Loader, LoadResult
from ..data.page_state import PageState, PageStatus
from ..viewmodel import PlayerViewModel, UiState
from .common import NO_CATALOG, Guarded
from .scroll import scrollable

NO_WAVE = "Волна ещё не запущена"
WAVE_INTRO = "Музыка по вашему вкусу"
RECENT_KEY = "recent"
RECENT_LIMIT = 20
RECENT_EMPTY = "Здесь появятся треки, которые вы слушали"
TABLE_MIN_HEIGHT = 148


class HomePage:
    def __init__(
        self,
        vm: PlayerViewModel,
        guarded: Guarded,
        catalog: CatalogGateway | None = None,
        loader: Loader | None = None,
        likes: LikeController | None = None,
    ) -> None:
        self.navigate: Callable[[str], None] = lambda section: None
        self._catalog = catalog
        self._loader = loader
        self._generation = 0
        self._wave_intro = WAVE_INTRO if catalog is not None else NO_WAVE
        body = QWidget()
        outer = QVBoxLayout(body)
        outer.setContentsMargins(5, 4, 5, 3)
        outer.setSpacing(2)

        self.hero = WaveHero(self._wave_intro, height=246)
        self.source = self.hero.description
        self.wave_button = self.hero.start_button
        self._wave_active = False
        self.wave_button.clicked.connect(lambda: self.navigate("wave") if self._wave_active else guarded("Волна", vm.start_wave))
        outer.addWidget(self.hero)

        row = QHBoxLayout()
        history = Plate()
        history_layout = QVBoxLayout(history)
        history_layout.setContentsMargins(16, 7, 16, 8)
        history_layout.setSpacing(2)
        row.setContentsMargins(10, 0, 8, 0)
        led = QLabel()
        led.setFixedSize(8, 8)
        led.setStyleSheet(f"background:{t.mint};")
        row.addWidget(led)
        row.setSpacing(14)
        heading = QLabel("Недавно слушали")
        heading.setStyleSheet("font-size: 18px;")
        row.addWidget(heading)
        row.addStretch(1)
        self._total = QLabel()
        self._total.setObjectName("Legend")
        row.addWidget(self._total)
        history_layout.addLayout(row)
        self.recent = TrackTable(vm, guarded, likes=likes)
        self.recent.setParent(body)
        self.recent.hide()
        self.shelf = Shelf(self.recent)
        self.recent_area = StatefulArea(self.shelf, on_retry=self.reload)
        for delta, symbol in [(-1, "‹"), (1, "›")]:
            key = QPushButton(symbol)
            key.setAccessibleName("Раньше" if delta > 0 else "Позже")
            key.setFixedSize(28, 24)
            key.setStyleSheet("padding:0;font-size:19px;")
            key.clicked.connect(
                lambda _, d=delta: self.shelf.horizontalScrollBar().setValue(
                    self.shelf.horizontalScrollBar().value() + d * self.shelf.gridSize().width()
                )
            )
            row.addWidget(key)
        recent_status = self.recent_area.status_view
        if status_layout := recent_status.layout():
            status_layout.setContentsMargins(16, 10, 16, 10)
            status_layout.setSpacing(5)
            status_layout.setAlignment(recent_status.message, Qt.AlignmentFlag(0))
        recent_status.message.setMaximumWidth(self.recent_area.maximumWidth())
        recent_status.mark.setFixedSize(42, 42)
        recent_status.mark.setStyleSheet(f"color: {t.mint}; font-size: 17px;")
        self.recent_area.setMinimumHeight(TABLE_MIN_HEIGHT)
        self.recent_area.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Ignored)
        self.recent_area.setMinimumHeight(150)
        self.recent_area.setMaximumHeight(270)
        history_layout.addWidget(self.recent_area)
        outer.addWidget(history, 2)
        controls = QHBoxLayout()
        controls.setSpacing(2)
        shelf = Plate()
        bank = QVBoxLayout(shelf)
        bank.setContentsMargins(16, 7, 16, 9)
        bank.setSpacing(5)
        head = QHBoxLayout()
        head.setContentsMargins(10, 0, 0, 0)
        head.setSpacing(14)
        led = QLabel()
        led.setFixedSize(8, 8)
        led.setStyleSheet(f"background:{t.mint};")
        head.addWidget(led)
        label = QLabel("Продолжить")
        label.setStyleSheet("font-size: 18px;")
        head.addWidget(label)
        head.addStretch(1)
        bank.addLayout(head)
        cards = QHBoxLayout()
        cards.setSpacing(8)
        self._track: Track | None = None
        self._first: Track | None = None
        self.now_card = TrackCard("Продолжить или приостановить")
        self.current_cover, self.current, self.artist = self.now_card.cover, self.now_card.title, self.now_card.artist
        self.position, self.resume = self.now_card.time, self.now_card.key
        self.resume.clicked.connect(
            lambda: guarded("Продолжить", vm.toggle) if self._track else self.recent.play_row(0)
        )
        cards.addWidget(self.now_card, 1)
        self.next_card = TrackCard("Включить следующий трек")
        self.next_card.key.clicked.connect(self._play_next)
        cards.addWidget(self.next_card, 1)
        bank.addLayout(cards, 1)
        self._vm, self._guarded = vm, guarded
        self._next: tuple[int, str] | None = None
        controls.addWidget(shelf, 7)
        for section, title in [
            ("wave", "Моя волна"),
            ("soundlab", "Sound Lab"),
            ("franky", "DJ Franky"),
        ]:
            button = InstrumentKey(title, section)
            button.clicked.connect(lambda _, sid=section: self.navigate(sid))
            controls.addWidget(button, 2)
        outer.addLayout(controls, 1)
        self.widget: QScrollArea = scrollable(body)
        self.hero.follow_viewport(self.widget.viewport())
        self.reload()

    # --- данные ---------------------------------------------------------
    def reload(self, show_loading: bool = True) -> None:
        catalog = self._catalog
        loader = self._loader
        if catalog is None or loader is None:
            self._show_recent_state(PageState.unsupported(NO_CATALOG))
            return
        if show_loading:
            self._show_recent_state(PageState.loading())
        self._generation = loader.request(
            RECENT_KEY, lambda: catalog.recent(RECENT_LIMIT), "загрузить историю", RECENT_EMPTY
        )

    def on_show(self) -> None:
        # История локальная и дешёвая: обновляется при каждом возврате на главную
        # (без мигания «Загрузка…», если список уже показан), но не на каждый кадр.
        self.reload(show_loading=self.recent_area.status is not PageStatus.READY)

    def handles(self, key: str) -> bool:
        return key == RECENT_KEY

    def apply(self, result: LoadResult) -> None:
        if result.key != RECENT_KEY or result.generation != self._generation:
            return
        state: PageState[Track] = result.state
        self.recent.set_tracks(state.items)
        self._first = state.items[0] if state.items else None
        self._show_recent_state(state)

    def _show_recent_state(self, state: PageState[Track]) -> None:
        count = len(state.items)
        self._total.setText(f"ТРЕКОВ   {count:02d}" if count else "")
        self._total.setVisible(count > 0)
        self.recent_area.status_view.mark.setVisible(state.status is PageStatus.EMPTY)
        self.recent_area.show_state(state)

    def _play_next(self) -> None:
        if self._next is not None:
            position, key = self._next
            self._guarded("Играть", lambda: self._vm.play_at(position, key))

    def _show_next(self, snap: UiState) -> None:
        """Вторая карточка: что ждёт в очереди."""
        try:
            view = self._vm.queue_view()
        except (AttributeError, NotImplementedError):
            self.next_card.hide()
            return
        index = view.position + 1
        track = view.items[index] if 0 <= index < len(view.items) else None
        self._next = (index, track.key) if track is not None else None
        self.next_card.show_track(track, "Очередь пуста", None, 0.0, "ДАЛЕЕ")
        self.next_card.set_playing(False)

    def update_state(self, snap: UiState) -> None:
        self.hero.snapshot(snap)
        track = snap.track or self._first
        self._track = snap.track
        self.now_card.show_track(track, "Выберите трек", snap.position_ms if snap.track else None, snap.progress)
        self.now_card.set_playing(snap.is_playing)
        if self.widget.isVisible():  # очередь читается, только пока главная на экране
            self._show_next(snap)
        note = " • ".join(part for part in (snap.quality, snap.profile_name, "PURE" if snap.profile_mode == "pure" else "") if part)
        if self.hero.note.text() != note:
            self.hero.note.setText(note)
        if self.wave_button.property("live") != snap.wave_active:
            self.wave_button.setProperty("live", snap.wave_active)
            self.wave_button.update()
        if self._wave_active != snap.wave_active:
            self._wave_active = snap.wave_active
            self.wave_button.setText("Настроить волну" if snap.wave_active else "Запустить волну")
            self.wave_button.setAccessibleName(self.wave_button.text())
        text = "Волна играет" if snap.wave_active else self._wave_intro
        if self.source.text() != text:
            self.source.setText(text)
