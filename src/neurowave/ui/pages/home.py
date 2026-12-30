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
from ..components.icons import icon
from ..components.elided import ElidedLabel
from ..components.cover import CoverView
from ..theme import DEEP_SPACE as t
from PySide6.QtWidgets import QPushButton
from PySide6.QtCore import QSize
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
        outer.setContentsMargins(18, 12, 18, 12)
        outer.setSpacing(6)

        self.hero = WaveHero(self._wave_intro, height=222)
        self.source = self.hero.description
        self.wave_button = self.hero.start_button
        self.wave_button.clicked.connect(lambda: guarded("Волна", vm.start_wave))
        outer.addWidget(self.hero)

        row = QHBoxLayout()
        row.setContentsMargins(0, 5, 0, 0)
        row.setSpacing(14)
        heading = QLabel("Недавно слушали")
        heading.setStyleSheet("font-size: 20px; font-weight: 750; letter-spacing: -0.7px;")
        row.addWidget(heading)
        rule = QLabel()
        rule.setFixedHeight(1)
        rule.setStyleSheet(f"background: {t.steel};")
        row.addWidget(rule, 1)
        self._total = QLabel()
        self._total.setObjectName("Legend")
        row.addWidget(self._total)
        outer.addLayout(row)
        self.recent = TrackTable(vm, guarded, likes=likes)
        self.recent.setParent(body)
        self.recent.hide()
        self.shelf = Shelf(self.recent)
        self.recent_area = StatefulArea(self.shelf, on_retry=self.reload)
        for delta, symbol in [(-1, "‹"), (1, "›")]:
            key = QPushButton(symbol)
            key.setAccessibleName("Раньше" if delta > 0 else "Позже")
            key.setFixedSize(30, 27)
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
        recent_status.mark.setStyleSheet(f"color: {t.mint}; font-size: 20px;")
        self.recent_area.setMinimumHeight(TABLE_MIN_HEIGHT)
        self.recent_area.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Ignored)
        self.recent_area.setMinimumHeight(178)
        self.recent_area.setMaximumHeight(205)
        outer.addWidget(self.recent_area, 1)
        controls = QHBoxLayout()
        resume = Plate()
        bank = QHBoxLayout(resume)
        bank.setContentsMargins(19, 12, 18, 12)
        self.current_cover = CoverView(54)
        self.current = ElidedLabel()
        self.current.setTextFormat(Qt.TextFormat.PlainText)
        bank.addWidget(self.current_cover)
        stack = QVBoxLayout()
        label = QLabel("ПРОДОЛЖИТЬ")
        label.setObjectName("Legend")
        stack.addWidget(label)
        stack.addWidget(self.current)
        bank.addLayout(stack, 1)
        self.resume = QPushButton()
        self.resume.setFixedSize(44, 42)
        self.resume.setAccessibleName("Продолжить или приостановить")
        self.resume.clicked.connect(
            lambda: guarded("Продолжить", vm.toggle) if self._track else self.recent.play_row(0)
        )
        self._track: Track | None = None
        self._first: Track | None = None
        bank.addWidget(self.resume)
        controls.addWidget(resume, 2)
        for section, title, glyph in [
            ("wave", "Моя волна", "wave"),
            ("soundlab", "Sound Lab", "soundlab"),
            ("franky", "DJ Franky", "headphones"),
        ]:
            module = Plate()
            strip = QVBoxLayout(module)
            strip.setContentsMargins(15, 14, 15, 14)
            button = QPushButton("  " + title)
            button.setIcon(icon(glyph, t.mint, 26))
            button.setIconSize(QSize(26, 26))
            button.setMinimumHeight(48)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _, sid=section: self.navigate(sid))
            strip.addWidget(button)
            controls.addWidget(module, 1)
        outer.addLayout(controls)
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

    def update_state(self, snap: UiState) -> None:
        self.hero.snapshot(snap)
        track = snap.track or self._first
        self._track = snap.track
        self.current_cover.show_track(track)
        self.current.set_full_text(track.title if track else "Выберите трек")
        self.resume.setEnabled(track is not None)
        if self.resume.property("playing") != snap.is_playing:
            self.resume.setProperty("playing", snap.is_playing)
            self.resume.setIcon(icon("pause" if snap.is_playing else "play", t.mint, 20))
        text = "Волна играет" if snap.wave_active else self._wave_intro
        if self.source.text() != text:
            self.source.setText(text)
