"""Состояния страницы: загрузка, пусто, ошибка, нет сети, не поддерживается, нужен вход (UI-02 C1)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QPushButton, QStackedLayout, QVBoxLayout, QWidget

from ..data.page_state import PageState, PageStatus

TITLES: dict[PageStatus, str] = {
    PageStatus.LOADING: "",
    PageStatus.EMPTY: "Пока пусто",
    PageStatus.ERROR: "Не получилось",
    PageStatus.OFFLINE: "Нет сети",
    PageStatus.UNSUPPORTED: "Недоступно",
    PageStatus.AUTH_REQUIRED: "Нужен вход",
}
RETRY_TEXT = "Повторить"


class PageStatusView(QWidget):
    """Один виджет на все состояния, кроме ready.

    Размер не зависит от состояния (заголовок занимает место и когда пуст),
    поэтому переход «загрузка → результат» не двигает соседние элементы.
    """

    def __init__(self, on_retry: Callable[[], None] | None = None, parent: Any = None) -> None:
        super().__init__(parent)
        self.setObjectName("PageStatus")
        self._on_retry = on_retry
        self._status = PageStatus.LOADING
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 32, 24, 32)
        layout.setSpacing(8)
        layout.addStretch(1)
        self.mark = QLabel("♪")
        self.mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.mark.setFixedSize(56, 56)
        self.mark.setStyleSheet(
            "color: #C1FF52; background: #202522; border: 1px solid #343A35; border-radius: 5px; font-size: 24px;"
        )
        layout.addWidget(self.mark, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addSpacing(8)
        self.title = QLabel("")
        self.title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.title.setStyleSheet("font-size: 20px; font-weight: 600; color: #F5F1E7;")
        self.message = QLabel("")
        self.message.setObjectName("Muted")
        self.message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.message.setWordWrap(True)
        self.message.setMaximumWidth(420)
        self.message.setMinimumHeight(48)
        self.retry_button = QPushButton(RETRY_TEXT)
        self.retry_button.setObjectName("PrimaryButton")
        self.retry_button.setMinimumHeight(36)
        self.retry_button.setMaximumWidth(200)
        self.retry_button.clicked.connect(self._retry)
        self.retry_button.setVisible(False)
        layout.addWidget(self.title)
        layout.addWidget(self.message, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(self.retry_button, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addStretch(1)

    @property
    def status(self) -> PageStatus:
        return self._status

    def show_state(self, state: PageState[Any]) -> None:
        self._status = state.status
        self.title.setText(TITLES.get(state.status, ""))
        self.message.setText(state.message)
        self.retry_button.setVisible(state.retryable and self._on_retry is not None)

    def _retry(self) -> None:
        if self._on_retry is not None:
            self._on_retry()


class StatefulArea(QWidget):
    """Содержимое страницы или её состояние: показывается ровно одно."""

    def __init__(self, content: QWidget, on_retry: Callable[[], None] | None = None, parent: Any = None) -> None:
        super().__init__(parent)
        self.content = content
        self.status_view = PageStatusView(on_retry)
        self._stack = QStackedLayout(self)
        self._stack.setContentsMargins(0, 0, 0, 0)
        self._stack.addWidget(self.status_view)
        self._stack.addWidget(content)
        self._state: PageState[Any] = PageState.loading()
        self.show_state(self._state)

    @property
    def state(self) -> PageState[Any]:
        return self._state

    @property
    def status(self) -> PageStatus:
        return self._state.status

    def show_state(self, state: PageState[Any]) -> None:
        self._state = state
        if state.status is PageStatus.READY:
            self._stack.setCurrentWidget(self.content)
        else:
            self.status_view.show_state(state)
            self._stack.setCurrentWidget(self.status_view)
