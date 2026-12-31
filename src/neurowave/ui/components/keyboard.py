"""Клавиатура главного окна и мини-плеера.

Space — пауза или продолжение, где бы ни стоял фокус, кроме ввода текста,
открытого списка или меню и диалога. Кнопка и чекбокс в фокусе нажимаются
Enter. Фильтр приложения получает клавишу раньше виджета, поэтому таблицы и
списки не тратят Space на выбор строки и поиск по набору.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QKeyEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractSpinBox,
    QApplication,
    QComboBox,
    QLineEdit,
    QListWidget,
    QPlainTextEdit,
    QTextEdit,
    QWidget,
)

_ENTER = (Qt.Key.Key_Return, Qt.Key.Key_Enter)


def allows_space(focus: QWidget | None) -> bool:
    """Можно ли отдать Space плееру при таком фокусе."""
    if QApplication.activePopupWidget() is not None or QApplication.activeModalWidget() is not None:
        return False
    if isinstance(focus, (QLineEdit, QTextEdit, QPlainTextEdit, QAbstractSpinBox)):
        return bool(focus.isReadOnly())
    return not (isinstance(focus, QComboBox) and focus.isEditable())


def enter_as_double_click(items: QListWidget) -> None:
    """Enter на выбранной строке делает то же, что двойной щелчок."""

    def run() -> None:
        selected = items.selectedItems()
        if selected:
            items.itemDoubleClicked.emit(selected[0])

    for key in _ENTER:
        shortcut = QShortcut(QKeySequence(key), items)
        shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
        shortcut.activated.connect(run)


class PlayerKeys(QObject):
    """Space и Enter в окнах, переданных в :meth:`watch`.

    Фильтр приложения вызывается на каждое событие Qt, поэтому стоит только
    пока хотя бы одно из этих окон показано.
    """

    def __init__(self, toggle: Callable[[], None], parent: QObject) -> None:
        super().__init__(parent)
        self._toggle = toggle
        self._windows: list[QWidget] = []
        self._shown: list[QWidget] = []

    def watch(self, window: QWidget) -> None:
        self._windows.append(window)
        window.installEventFilter(self)
        if window.isVisible():
            self._set_shown(window, True)

    def _set_shown(self, window: QWidget, shown: bool) -> None:
        app = QApplication.instance()
        if app is None:
            return
        if shown and window not in self._shown:
            self._shown.append(window)
        elif not shown and window in self._shown:
            self._shown.remove(window)
        if self._shown:
            app.installEventFilter(self)  # повторная установка не дублирует фильтр
        else:
            app.removeEventFilter(self)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802
        kind = event.type()
        if kind in (QEvent.Type.Show, QEvent.Type.Hide) and isinstance(obj, QWidget) and obj in self._windows:
            self._set_shown(obj, kind == QEvent.Type.Show)
            return False
        if kind not in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease) or not isinstance(event, QKeyEvent):
            return False
        if not isinstance(obj, QWidget) or obj.window() not in self._windows:
            return False
        if event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier:
            return False
        first = kind == QEvent.Type.KeyPress and not event.isAutoRepeat()
        if event.key() == Qt.Key.Key_Space:
            if not allows_space(obj):
                return False
            if first:
                self._toggle()
            return True  # и отпускание тоже: кнопка не должна принять его за нажатие
        if event.key() in _ENTER and isinstance(obj, QAbstractButton) and obj.isEnabled():
            if first:
                obj.click()
            return True
        return False
