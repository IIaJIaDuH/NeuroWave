"""Моя волна: играет ли волна, источник, «Запустить» и «Пропустить» (UI-02 C2)."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

from neurowave.domain import Track

from ..components.elided import ElidedLabel
from ..components.page_status import PageStatusView
from ..components.wave_art import WaveHero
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
        layout.setContentsMargins(28, 24, 28, 22)
        layout.setSpacing(20)

        self.hero = hero = WaveHero(WAVE_OFF, height=310)
        self.status = hero.description
        self.start_button = hero.start_button
        self.start_button.clicked.connect(lambda: guarded("Волна", vm.start_wave))
        layout.addWidget(hero)

        details = QWidget()
        details.setObjectName("WaveDetails")
        details.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        details.setStyleSheet("#WaveDetails { background: #191c1d; border: 1px solid #303534; border-radius: 4px; }")
        details_layout = QVBoxLayout(details)
        details_layout.setContentsMargins(24, 20, 24, 20)
        details_layout.setSpacing(9)

        info = QHBoxLayout()
        self.heading = QLabel("О волне")
        self.heading.setStyleSheet("color: #f5f1e7; font-size: 23px; font-weight: 750;")
        info.addWidget(self.heading)
        info.addStretch(1)
        self.skip_button = QPushButton("Пропустить")
        self.skip_button.setAccessibleName("Пропустить трек волны")
        self.skip_button.setMinimumHeight(38)
        self.skip_button.clicked.connect(lambda: guarded("Пропустить", vm.next))
        info.addWidget(self.skip_button)
        details_layout.addLayout(info)

        self.current_track = ElidedLabel()
        self.current_track.setStyleSheet("color: #f5f1e7; font-size: 18px; font-weight: 650;")
        self.source = QLabel("")
        self.source.setTextFormat(Qt.TextFormat.PlainText)
        self.source.setStyleSheet("color: #abb0ac; font-size: 14px;")
        self.source.setWordWrap(True)
        self.note = QLabel(NOTE)
        self.note.setStyleSheet("color: #abb0ac; font-size: 15px;")
        self.note.setWordWrap(True)
        self.state_view = PageStatusView(on_retry=self.reload)
        self.state_view.setMinimumHeight(116)
        self.state_view.setStyleSheet("#PageStatus { background: transparent; }")
        details_layout.addWidget(self.current_track)
        details_layout.addWidget(self.source)
        details_layout.addWidget(self.note)
        details_layout.addWidget(self.state_view)
        layout.addWidget(details)
        layout.addStretch(1)
        self.widget: QScrollArea = scrollable(body)
        hero.follow_viewport(self.widget.viewport())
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

    def handles(self, key: str) -> bool:
        return key == WAVE_KEY

    def apply(self, result: LoadResult) -> None:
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
        self.start_button.setEnabled(ready)
        self.start_button.setToolTip("" if ready else state.message)
        can_skip = ready and self._wave_active
        self.skip_button.setEnabled(can_skip)
        self.skip_button.setToolTip("" if can_skip else (state.message if not ready else SKIP_HINT_OFF))
