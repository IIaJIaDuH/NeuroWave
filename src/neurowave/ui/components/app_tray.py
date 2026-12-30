"""Трей окна (UI-05): тот же ``PlayerViewModel`` и та же сессия, что у окна.

В отличие от ``neurowave tray`` здесь нет своего диспетчера и таймера: окно
само зовёт :meth:`AppTray.update_state` из своего ``refresh()``. Команды идут
только через методы ``PlayerViewModel``. В уведомления попадают лишь готовые
короткие тексты окна, а не исключения (D-05).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtWidgets import QCheckBox, QLabel, QMenu, QSystemTrayIcon, QVBoxLayout, QWidget

from ...integrations.tray import make_icon
from ..data.like_controller import LikeController
from ..data.shell_policy import play_label, tray_tooltip
from ..state import UiPreferences
from ..viewmodel import PlayerViewModel, UiState
from .transport import Guarded, like_presentation

TITLE = "NeuroWave"
HIDDEN_NOTICE = "NeuroWave продолжает играть в трее"
CLOSE_OPTION_TEXT = "Сворачивать в трей при закрытии"
NO_TRAY_REASON = "Недоступно: системный трей не найден, поэтому закрытие окна завершает программу."
TRAY_REASON = "Закрытие окна прячет его в трей; выйти можно пунктом «Выход» в меню значка."
NO_TRACK = "Ничего не играет"
_TITLE_LIMIT = 48


def _menu_text(text: str) -> str:
    """Текст пункта меню: «&» в Qt — признак мнемоники, поэтому удваивается."""
    return text.replace("&", "&&")


def _direct(_action: str, fn: Callable[[], Any]) -> None:
    fn()


class AppTray:
    """Значок и меню трея поверх ``PlayerViewModel`` окна."""

    def __init__(
        self,
        vm: PlayerViewModel,
        likes: LikeController | None,
        on_show: Callable[[], None],
        on_mini: Callable[[], None],
        on_quit: Callable[[], None],
        prefs: UiPreferences,
        *,
        icon: Any = None,
        guarded: Guarded | None = None,
        window_visible: Callable[[], bool] | None = None,
        on_close_to_tray: Callable[[bool], None] | None = None,
        stylesheet: str = "",
    ) -> None:
        self._vm = vm
        self._likes = likes
        self._guarded = guarded if guarded is not None else _direct
        self._window_visible = window_visible if window_visible is not None else (lambda: True)
        self._on_close_to_tray = on_close_to_tray
        self._snap = UiState()
        self._closed = False
        self._hidden_noticed = False

        self.icon = icon if icon is not None else QSystemTrayIcon(make_icon())
        menu = QMenu()
        if stylesheet:
            menu.setStyleSheet(stylesheet)
        self.menu = menu
        self.title_action = menu.addAction(NO_TRACK)
        self.title_action.setEnabled(False)
        menu.addSeparator()
        self.play_action = menu.addAction("Играть")
        self.next_action = menu.addAction("Следующий")
        self.previous_action = menu.addAction("Предыдущий")
        self.like_action = menu.addAction("♡ В избранное")
        menu.addSeparator()
        self.show_action = menu.addAction("Открыть окно")
        self.mini_action = menu.addAction("Мини-плеер")
        self.close_action = menu.addAction(CLOSE_OPTION_TEXT)
        self.close_action.setCheckable(True)
        self.close_action.setChecked(prefs.close_to_tray)
        menu.addSeparator()
        self.quit_action = menu.addAction("Выход")

        vm_ = vm
        self.play_action.triggered.connect(lambda: self._guarded("Пауза", vm_.toggle))
        self.next_action.triggered.connect(lambda: self._guarded("Следующий", vm_.next))
        self.previous_action.triggered.connect(lambda: self._guarded("Предыдущий", vm_.previous))
        self.like_action.triggered.connect(self._on_like)
        self.show_action.triggered.connect(lambda: on_show())
        self.mini_action.triggered.connect(lambda: on_mini())
        self.close_action.toggled.connect(self._close_toggled)
        self.quit_action.triggered.connect(lambda: on_quit())
        self.icon.activated.connect(lambda reason: self._activated(reason, on_show))

        self.icon.setContextMenu(menu)
        self.icon.setToolTip(TITLE)
        self._unsubscribe = likes.on_change(self._render_like) if likes is not None else (lambda: None)
        self._render_like()
        self.icon.show()

    # --- действия -----------------------------------------------------------------
    @staticmethod
    def _activated(reason: Any, on_show: Callable[[], None]) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            on_show()

    def _on_like(self) -> None:
        track = self._snap.track
        if track is not None and self._likes is not None:
            self._likes.toggle(track)

    def _close_toggled(self, checked: bool) -> None:
        if self._on_close_to_tray is not None:
            self._on_close_to_tray(checked)

    def set_close_to_tray(self, value: bool) -> None:
        """Выставить флажок, не вызывая обратный вызов (значение пришло снаружи)."""
        if self.close_action.isChecked() != value:
            self.close_action.blockSignals(True)
            self.close_action.setChecked(value)
            self.close_action.blockSignals(False)

    # --- обновление: зовёт refresh() окна -------------------------------------------------
    def update_state(self, snap: UiState) -> None:
        if self._closed:
            return
        mode = "playing" if snap.is_playing else "paused" if snap.status == "paused" else "stopped"
        if hasattr(self.icon,"setIcon") and getattr(self, "_icon_mode", None) != mode:
            from .badge import face_icon
            self.icon.setIcon(face_icon(mode))
            self._icon_mode = mode
        self._snap = snap
        self.icon.setToolTip(tray_tooltip(snap, TITLE))
        self.play_action.setText(play_label(snap))
        if snap.track is None:
            self.title_action.setText(NO_TRACK)
        else:
            text = " — ".join(part for part in (snap.subtitle, snap.title) if part)
            if len(text) > _TITLE_LIMIT:
                text = text[: _TITLE_LIMIT - 1].rstrip() + "…"
            self.title_action.setText(_menu_text(text))
        self._render_like()

    def _render_like(self) -> None:
        view = like_presentation(self._likes, self._snap.track)
        self.like_action.setText(f"{view.glyph} {view.name}")
        self.like_action.setEnabled(view.enabled)
        self.like_action.setToolTip(view.tooltip)

    # --- уведомления -----------------------------------------------------------------------
    def notify_error(self, text: str) -> None:
        """Новая ошибка команды (D-05): уведомление только при скрытом окне.

        Видимое окно показывает ошибку в строке статуса, дублировать её не нужно.
        Текст — уже безопасная строка окна, а не исключение.
        """
        if text and not self._closed and not self._window_visible():
            self.icon.showMessage(TITLE, text, QSystemTrayIcon.MessageIcon.Warning, 4000)

    def notify_hidden(self) -> None:
        """Первый раз, когда окно спряталось в трей, — напоминание, что музыка играет."""
        if self._hidden_noticed or self._closed:
            return
        self._hidden_noticed = True
        self.icon.showMessage(TITLE, HIDDEN_NOTICE, QSystemTrayIcon.MessageIcon.Information, 3000)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._unsubscribe()
        self.icon.hide()
        self.menu.deleteLater()


class CloseToTrayOption(QWidget):
    """Флажок «Сворачивать в трей при закрытии»; без трея выключен, причина видна."""

    def __init__(
        self, prefs: UiPreferences, tray_available: bool, on_change: Callable[[bool], None]
    ) -> None:
        super().__init__()
        self.setObjectName("Transparent")
        self._on_change = on_change
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.setSpacing(4)
        self.checkbox = QCheckBox(CLOSE_OPTION_TEXT)
        self.note = QLabel(TRAY_REASON if tray_available else NO_TRAY_REASON)
        self.note.setObjectName("Muted")
        self.note.setWordWrap(True)
        layout.addWidget(self.checkbox)
        layout.addWidget(self.note)
        self.checkbox.setEnabled(tray_available)
        # Без трея сохранённый выбор не затираем: просто показываем выключенным.
        self.checkbox.setChecked(prefs.close_to_tray and tray_available)
        if not tray_available:
            self.checkbox.setToolTip(NO_TRAY_REASON)
        self.checkbox.toggled.connect(lambda checked: self._on_change(checked))

    def set_checked(self, value: bool) -> None:
        if self.checkbox.isChecked() != value:
            self.checkbox.blockSignals(True)
            self.checkbox.setChecked(value)
            self.checkbox.blockSignals(False)


__all__ = ["AppTray", "CloseToTrayOption"]
