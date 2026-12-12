"""Главная: hero «Моя волна» и «Недавно слушали» из локальной истории (UI-02)."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QScrollArea, QSizePolicy, QVBoxLayout, QWidget

from neurowave.domain import Track

from ..components.page_status import StatefulArea
from ..components.track_table import TrackTable
from ..components.wave_art import WaveHero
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
        self._catalog = catalog
        self._loader = loader
        self._generation = 0
        self._wave_intro = WAVE_INTRO if catalog is not None else NO_WAVE
        body = QWidget()
        outer = QVBoxLayout(body)
        outer.setContentsMargins(26, 20, 26, 12)
        outer.setSpacing(12)

        self.hero = WaveHero(self._wave_intro)
        self.source = self.hero.description
        self.wave_button = self.hero.start_button
        self.wave_button.clicked.connect(lambda: guarded("Волна", vm.start_wave))
        outer.addWidget(self.hero)

        row = QHBoxLayout()
        row.setContentsMargins(0, 5, 0, 0)
        row.setSpacing(14)
        heading = QLabel("Недавно слушали")
        heading.setStyleSheet("font-size: 24px; font-weight: 750; letter-spacing: -0.7px;")
        row.addWidget(heading)
        rule = QLabel()
        rule.setFixedHeight(1)
        rule.setStyleSheet("background: #303534;")
        row.addWidget(rule, 1)
        self._total = QLabel()
        self._total.setStyleSheet("font: bold 11px 'DejaVu Sans Mono'; color: #ABB0AC; letter-spacing: 1px;")
        row.addWidget(self._total)
        outer.addLayout(row)
        self.recent = TrackTable(vm, guarded, likes=likes)
        self.recent_area = StatefulArea(self.recent, on_retry=self.reload)
        recent_status = self.recent_area.status_view
        if status_layout := recent_status.layout():
            status_layout.setContentsMargins(16, 10, 16, 10)
            status_layout.setSpacing(5)
            status_layout.setAlignment(recent_status.message, Qt.AlignmentFlag(0))
        recent_status.message.setMaximumWidth(self.recent_area.maximumWidth())
        recent_status.mark.setFixedSize(42, 42)
        recent_status.mark.setStyleSheet("background: #202522; color: #c1ff52; border-radius: 4px; font-size: 20px;")
        self.recent_area.setMinimumHeight(TABLE_MIN_HEIGHT)
        self.recent_area.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Ignored)
        outer.addWidget(self.recent_area, 1)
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
        self._show_recent_state(state)

    def _show_recent_state(self, state: PageState[Track]) -> None:
        count = len(state.items)
        self._total.setText(f"ТРЕКОВ   {count:02d}" if count else "")
        self._total.setVisible(count > 0)
        self.recent_area.status_view.mark.setVisible(state.status is PageStatus.EMPTY)
        self.recent_area.show_state(state)

    def update_state(self, snap: UiState) -> None:
        self.hero.snapshot(snap)
        text = "Волна играет" if snap.wave_active else self._wave_intro
        if self.source.text() != text:
            self.source.setText(text)
