"""Полоса ошибки над плеер-баром: полный текст, кнопка действия и «закрыть»."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QAccessible, QAccessibleEvent
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QWidget

from ..data.error_notice import LABELS, ErrorNotice
from ..theme import DEEP_SPACE

MIN_HEIGHT = 56  # две строки текста: короткие сообщения не меняют высоту
_LONG_RUN = re.compile(r"(\S{40})(?=\S)")


def _wrappable(text: str) -> str:
    """Разрешить перенос внутри путей и ссылок без пробелов."""
    return _LONG_RUN.sub("\\1\u200b", text)


class ErrorBar(QFrame):
    def __init__(self, actions: Mapping[str, Callable[[], None]], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ErrorBar")
        self.setAccessibleName("Ошибка")
        self.setMinimumHeight(MIN_HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.setStyleSheet(
            f"#ErrorBar {{ background: #2B1D1D; border-top: 1px solid {DEEP_SPACE.error}; }}"
            f"#ErrorText {{ background: transparent; color: {DEEP_SPACE.ivory}; font-size: 13px; }}"
        )
        self._actions = actions
        self._notice = ErrorNotice()
        self._shown_revision = 0
        self._suppressed = False
        self._text = ""

        row = QHBoxLayout(self)
        row.setContentsMargins(23, 8, 12, 8)
        row.setSpacing(12)
        self.message = QLabel()
        self.message.setObjectName("ErrorText")
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setWordWrap(True)
        self.message.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        # Длинный текст переносится, а не расширяет окно.
        policy = QSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        policy.setHeightForWidth(True)
        self.message.setSizePolicy(policy)
        self.action_button = QPushButton()
        self.action_button.clicked.connect(self._act)
        self.close_button = QPushButton("✕")
        self.close_button.setFixedWidth(36)
        self.close_button.setToolTip("Закрыть")
        self.close_button.setAccessibleName("Закрыть сообщение об ошибке")
        self.close_button.clicked.connect(self._dismiss)
        row.addWidget(self.message, 1)
        row.addWidget(self.action_button)
        row.addWidget(self.close_button)
        self.hide()

    def text(self) -> str:
        return self._text

    def feed(self, events: Iterable[Any]) -> None:
        self._notice.feed(events)
        self._render()

    def set_suppressed(self, suppressed: bool) -> None:
        """Спрятать на время полного экрана, не забывая ошибку."""
        self._suppressed = suppressed
        self._render()

    def _render(self) -> None:
        notice = self._notice.current
        if notice is None or self._suppressed:
            self.hide()
            return
        self.action_button.setText(LABELS[notice.action])
        if notice.text != self._text:
            self._text = notice.text
            self.message.setText(_wrappable(notice.text))
            self.message.setAccessibleName(notice.text)
        self.show()
        if self._shown_revision != self._notice.revision:
            self._shown_revision = self._notice.revision
            if QAccessible.isActive():
                QAccessible.updateAccessibility(QAccessibleEvent(self.message, QAccessible.Event.Alert))

    def _act(self) -> None:
        notice = self._notice.current
        if notice is not None:
            self._actions[notice.action]()

    def _dismiss(self) -> None:
        self._notice.dismiss()
        self._render()
