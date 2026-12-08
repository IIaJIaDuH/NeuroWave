"""Моя волна: играет ли волна, источник, «Запустить» и «Пропустить» (UI-02 C2)."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

from ..components.page_status import PageStatusView
from ..data.catalog import CatalogGateway
from ..data.loader import Loader, LoadResult
from ..data.page_state import PageState, PageStatus
from ..theme import DEEP_SPACE
from ..viewmodel import PlayerViewModel, UiState
from .common import NO_CATALOG, Guarded
from .scroll import scrollable

WAVE_KEY = "wave"
WAVE_ON = "Волна играет"
WAVE_OFF = "Волна не запущена"
NOTE = "Рекомендации подбирает сервис; NeuroWave не выдумывает персонализацию"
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
        self._state: PageState[str] = PageState.loading()
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(12)
        title = QLabel("Моя волна")
        title.setStyleSheet(f"font-size: {DEEP_SPACE.font_title}px; font-weight: 600;")
        self.status = QLabel(WAVE_OFF)
        self.status.setStyleSheet(f"color: {DEEP_SPACE.mint}; font-weight: 600;")
        self.source = QLabel("")
        self.source.setObjectName("Muted")
        self.source.setWordWrap(True)
        self.state_view = PageStatusView(on_retry=self.reload)
        self.state_view.setMinimumHeight(160)
        self.start_button = QPushButton("Запустить волну")
        self.start_button.setObjectName("PrimaryButton")
        self.start_button.setMinimumHeight(40)
        self.start_button.setMaximumWidth(220)
        self.start_button.clicked.connect(lambda: guarded("Волна", vm.start_wave))
        self.skip_button = QPushButton("Пропустить")
        self.skip_button.setMinimumHeight(40)
        self.skip_button.setMaximumWidth(160)
        self.skip_button.clicked.connect(lambda: guarded("Пропустить", vm.next))
        self.note = QLabel(NOTE)
        self.note.setObjectName("Muted")
        self.note.setWordWrap(True)
        layout.addWidget(title)
        layout.addWidget(self.status)
        layout.addWidget(self.source)
        layout.addWidget(self.state_view)
        row = QHBoxLayout()
        row.addWidget(self.start_button)
        row.addWidget(self.skip_button)
        row.addStretch(1)
        layout.addLayout(row)
        layout.addWidget(self.note)
        layout.addStretch(1)
        self.widget: QScrollArea = scrollable(body)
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
        self._wave_active = snap.wave_active
        self._render()

    # --- вид ------------------------------------------------------------
    def _set_state(self, state: PageState[str]) -> None:
        self._state = state
        self._render()

    def _render(self) -> None:
        state = self._state
        ready = state.status is PageStatus.READY
        self.status.setText(WAVE_ON if self._wave_active else WAVE_OFF)
        if ready:
            self.source.setText(f"Источник: {state.items[0]}")
        else:
            self.source.setText("")
        self.state_view.setVisible(not ready)
        if not ready:
            self.state_view.show_state(state)
        # Кнопки видны всегда: без возможности они выключены, а причина написана рядом.
        self.start_button.setEnabled(ready)
        self.start_button.setToolTip("" if ready else state.message)
        can_skip = ready and self._wave_active
        self.skip_button.setEnabled(can_skip)
        self.skip_button.setToolTip("" if can_skip else (state.message if not ready else SKIP_HINT_OFF))
        self.skip_button.setAccessibleName("Пропустить трек волны")
        self.note.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
