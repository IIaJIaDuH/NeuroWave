"""Главная: hero «Моя волна» и «Недавно слушали» из локальной истории (UI-02)."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

from neurowave.domain import Track

from ..components.page_status import StatefulArea
from ..components.track_table import TrackTable
from ..data.catalog import CatalogGateway
from ..data.like_controller import LikeController
from ..data.loader import Loader, LoadResult
from ..data.page_state import PageState, PageStatus
from ..theme import DEEP_SPACE
from ..viewmodel import PlayerViewModel, UiState
from .common import NO_CATALOG, Guarded
from .scroll import scrollable

NO_WAVE = "Волна ещё не запущена"
RECENT_KEY = "recent"
RECENT_LIMIT = 20
RECENT_EMPTY = "Здесь появятся треки, которые вы слушали"
TABLE_HEIGHT = 320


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
        body = QWidget()
        outer = QVBoxLayout(body)
        outer.setContentsMargins(24, 24, 24, 24)
        outer.setSpacing(16)

        self.hero = QWidget()
        self.hero.setObjectName("Hero")
        self.hero.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        hero_layout = QVBoxLayout(self.hero)
        hero_layout.setContentsMargins(32, 32, 32, 32)
        hero_layout.setSpacing(8)
        tagline = QLabel("ТВОЯ ВОЛНА. ТВОЙ БИТ.")
        tagline.setStyleSheet(f"color: {DEEP_SPACE.mint}; font-size: {DEEP_SPACE.font_meta}px; letter-spacing: 2px;")
        title = QLabel("Моя волна")
        title.setStyleSheet(f"font-size: {DEEP_SPACE.font_title + 10}px; font-weight: 600;")
        self.source = QLabel(NO_WAVE)
        self.source.setObjectName("Muted")
        self.source.setWordWrap(True)
        self.wave_button = QPushButton("Волна")
        self.wave_button.setObjectName("PrimaryButton")
        self.wave_button.setMinimumHeight(40)
        self.wave_button.setMaximumWidth(200)
        self.wave_button.setAccessibleName("Запустить волну")
        self.wave_button.clicked.connect(lambda: guarded("Волна", vm.start_wave))
        hero_layout.addWidget(tagline)
        hero_layout.addWidget(title)
        hero_layout.addWidget(self.source)
        row = QHBoxLayout()
        row.addWidget(self.wave_button)
        row.addStretch(1)
        hero_layout.addSpacing(8)
        hero_layout.addLayout(row)
        outer.addWidget(self.hero)

        heading = QLabel("Недавно слушали")
        heading.setStyleSheet(f"font-size: {DEEP_SPACE.font_title - 4}px; font-weight: 600;")
        outer.addWidget(heading)
        self.recent = TrackTable(vm, guarded, likes=likes)
        self.recent_area = StatefulArea(self.recent, on_retry=self.reload)
        if catalog is None or loader is None:
            self.recent_area.show_state(PageState.unsupported(NO_CATALOG))
        self.recent_area.setFixedHeight(TABLE_HEIGHT)
        outer.addWidget(self.recent_area)
        outer.addStretch(1)
        self.widget: QScrollArea = scrollable(body)
        self.reload()

    # --- данные ---------------------------------------------------------
    def reload(self, show_loading: bool = True) -> None:
        catalog = self._catalog
        loader = self._loader
        if catalog is None or loader is None:
            self.recent_area.show_state(PageState.unsupported(NO_CATALOG))
            return
        if show_loading:
            self.recent_area.show_state(PageState.loading())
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
        self.recent_area.show_state(state)

    def update_state(self, snap: UiState) -> None:
        self.source.setText("Источник: " + snap.quality if snap.quality else NO_WAVE)
