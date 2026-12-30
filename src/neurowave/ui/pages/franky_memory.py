"""Franky Memory panel, embedded in Settings / Privacy."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFileDialog, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton,
    QTableWidget, QTableWidgetItem, QAbstractItemView, QVBoxLayout, QWidget,
)

from ...franky.memory_control import MemoryControl, MemoryView, validate_profile
from ..data.loader import Loader, LoadResult
from ..data.page_state import PageStatus

MEMORY_KEY = "settings-franky-memory"


class MemoryPanel(QWidget):
    def __init__(self, control: MemoryControl, loader: Loader):
        super().__init__()
        self.control = control
        self.loader = loader
        self._busy = False
        self._view: MemoryView | None = None
        layout = QVBoxLayout(self)
        heading = QLabel("Franky Memory")
        heading.setObjectName("SectionTitle")
        layout.addWidget(heading)
        notice = QLabel("Локальная история для рекомендаций. Сбор выключен при обычном запуске. "
                        "Включается только на текущий сеанс; для разных аккаунтов выбирайте разные профили.")
        notice.setWordWrap(True)
        layout.addWidget(notice)
        if not control.recording_supported:
            layout.addWidget(QLabel("Запись доступна только с аудиовыходом mpv."))
        self.profile = QLineEdit("personal")
        self.profile.setMaxLength(32)
        self.profile.setAccessibleName("Профиль памяти Франки")
        layout.addWidget(QLabel("Имя профиля"))
        layout.addWidget(self.profile)
        buttons = QHBoxLayout()
        self.refresh = QPushButton("Обновить")
        self.enable = QPushButton("Включить")
        self.disable = QPushButton("Выключить")
        for button in (self.refresh, self.enable, self.disable):
            buttons.addWidget(button)
        layout.addLayout(buttons)
        self.status = QLabel("Статус ещё не проверен.")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.stats = QLabel("")
        self.stats.setTextFormat(Qt.TextFormat.PlainText)
        self.stats.setWordWrap(True)
        layout.addWidget(self.stats)
        self.artists = QTableWidget(0, 3)
        self.artists.setHorizontalHeaderLabels(["Исполнитель", "Сигналы", "Оценка"])
        self.artists.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.artists.horizontalHeader().setStretchLastSection(True)
        self.artists.setMinimumHeight(160)
        layout.addWidget(QLabel("Положительные предпочтения"))
        layout.addWidget(self.artists)
        actions = QHBoxLayout()
        self.export = QPushButton("Экспорт JSON")
        self.clear = QPushButton("Очистить память")
        actions.addWidget(self.export)
        actions.addWidget(self.clear)
        layout.addLayout(actions)
        self.refresh.clicked.connect(lambda: self.request("refresh"))
        self.enable.clicked.connect(lambda: self.request("enable"))
        self.disable.clicked.connect(lambda: self.request("disable"))
        self.export.clicked.connect(self._export)
        self.clear.clicked.connect(self._clear)
        self.profile.textChanged.connect(self._sync)
        self._sync()

    def on_show(self) -> None:
        if not self._busy:
            self.request("refresh")

    def _sync(self) -> None:
        view = self._view
        active = bool(view and view.active)
        draining = bool(view and view.draining)
        self.profile.setEnabled(not self._busy and not active and not draining)
        try:
            valid = bool(validate_profile(self.profile.text()))
        except ValueError:
            valid = False
        same = bool(view and view.profile == self.profile.text())
        self.refresh.setEnabled(not self._busy and valid)
        self.enable.setEnabled(self.control.recording_supported and not self._busy and valid and same
                               and not active and not draining)
        self.disable.setEnabled(not self._busy and (active or draining))
        self.export.setEnabled(not self._busy and valid and same and not active and not draining)
        self.clear.setEnabled(not self._busy and valid and same and not active and not draining)

    def request(self, action: str, destination: Path | None = None) -> None:
        if self._busy:
            return
        profile = self.profile.text()
        try:
            validate_profile(profile)
        except ValueError:
            self.status.setText("Имя профиля: 1–32 латинские буквы, цифры, _ или -.")
            return
        self._busy = True
        self.status.setText("Выполняем…")
        self._sync()
        control = self.control
        self.loader.request(MEMORY_KEY, lambda: [control.run(action, profile, destination)],
                            "выполнить операцию с памятью")

    def apply(self, result: LoadResult) -> None:
        self._busy = False
        if result.state.status is PageStatus.READY and result.state.items:
            view = result.state.items[0]
            if isinstance(view, MemoryView):
                self._view = view
                self.profile.setText(view.profile)
                state = "Сбор включён" if view.active else "Сбор выключен"
                if view.draining:
                    state += " · завершение записи"
                if view.message.startswith(state.partition(" · ")[0]):
                    self.status.setText(view.message)  # сообщение уже начинается с состояния
                else:
                    self.status.setText(state + (". " + view.message if view.message else ""))
                minutes = view.listened_ms // 60_000
                if view.read_ok:
                    self.stats.setText(f"Сессий: {view.sessions} · Минут: {minutes} · "
                                       f"Завершений: {view.completed} · Ручных пропусков: {view.skips}")
                else:
                    self.stats.setText("Статистика недоступна.")
                self.artists.setRowCount(len(view.artists))
                for index, (name, count, score) in enumerate(view.artists):
                    for column, text in enumerate((name, str(count), f"{score:+.2f}")):
                        self.artists.setItem(index, column, QTableWidgetItem(text))
                self._sync()
                return
        self.status.setText("Не удалось получить состояние памяти. Обновите данные.")
        self._view = None
        self._sync()

    def _export(self) -> None:
        name, _ = QFileDialog.getSaveFileName(self, "Экспорт личной истории (новый файл)",
                                              "franky-memory.json", "JSON (*.json)")
        if name:
            self.request("export", Path(name))

    def _clear(self) -> None:
        profile = self.profile.text()
        if QMessageBox.question(self, "Очистить память",
                                f"Удалить историю профиля «{profile}»? Это нельзя отменить.",
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
            self.request("clear")
