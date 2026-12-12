"""Системный трей (Qt). PySide6 подключается лениво.

Модуль импортируется и без PySide6: :func:`is_available` сообщает причину, а
ядро, CLI и тесты остаются работоспособными без GUI. Трей не трогает
аудиопоток: он лишь ставит команды в `CommandDispatcher`, как окно.
"""

from __future__ import annotations

import logging
import queue
import sys
from dataclasses import dataclass
from typing import Any, Callable, cast

from ..dispatcher import CommandDispatcher
from ..errors import AuthError, CapabilityMissing, SubscriptionRequired

log = logging.getLogger(__name__)

TITLE = "NeuroWave"
UPDATE_INTERVAL_MS = 1000


def _failure_text(exc: BaseException) -> str:
    """Короткий русский текст ошибки команды: без текста самого исключения (D-05).

    Исключение может нести токен или URL с авторизацией, поэтому в уведомление
    попадает только фиксированная фраза по типу ошибки.
    """
    if isinstance(exc, AuthError):
        return "нужно войти в аккаунт"
    if isinstance(exc, SubscriptionRequired):
        return "нужна подписка"
    if isinstance(exc, CapabilityMissing):
        return "не поддерживается сервисом"
    return "не выполнено"


class TrayUnavailable(RuntimeError):
    """Трей нельзя показать: нет PySide6, нет системного лотка."""


def is_available() -> tuple[bool, str]:
    """Можно ли показать трей в этом окружении (без создания окна)."""
    try:
        # Именно QtWidgets: сам пакет PySide6 может импортироваться, а Qt — нет
        # (например, без libxkbcommon или без X/Wayland-библиотек).
        from PySide6.QtWidgets import QApplication  # noqa: F401
    except Exception as exc:
        return False, (
            f"PySide6 недоступен ({type(exc).__name__}: {exc}). "
            "Установите: pip install -e '.[ui]'"
        )
    return True, ""


@dataclass(frozen=True)
class TraySnapshot:
    """Тексты трея: то, что `refresh()` показывает в меню и подсказке."""

    play_label: str
    quality_label: str
    tooltip: str


class TrayController:
    """Команды трея через CommandDispatcher; Qt-поток не ждёт плеер.

    Ошибки команд возникают в потоке диспетчера, а Qt трогать оттуда нельзя:
    они складываются в очередь, и `drain_errors()` забирает их в Qt-потоке.
    """

    def __init__(self, player: Any, dispatcher: CommandDispatcher | None = None) -> None:
        self._player = player
        self._owns_dispatcher = dispatcher is None
        self._dispatcher = dispatcher if dispatcher is not None else CommandDispatcher()
        self._errors: queue.SimpleQueue[str] = queue.SimpleQueue()

    def _guarded(self, name: str, action: Callable[[], Any]) -> Callable[[], Any]:
        def run() -> Any:
            try:
                return action()
            except Exception as exc:  # ошибка действия не должна ронять трей
                # В очередь — только фиксированный текст, в журнал — только тип.
                log.warning("команда трея %s не выполнена: %s", name, type(exc).__name__)
                self._errors.put(f"{name}: {_failure_text(exc)}")
                raise

        return run

    def _cmd(self, name: str, action: Callable[[], Any]) -> None:
        self._dispatcher.submit(name, self._guarded(name, action), generation=self._dispatcher.generation)

    def _nav(self, name: str, action: Callable[[], Any]) -> None:
        """Навигация: новое поколение отменяет ещё не начатые команды."""
        generation = self._dispatcher.bump_generation()
        self._dispatcher.submit(name, self._guarded(name, action), generation=generation)

    def toggle_pause(self) -> None:
        self._cmd("Пауза", self._player.toggle_pause)

    def next_track(self) -> None:
        self._nav("Следующий", self._player.next_track)

    def previous_track(self) -> None:
        self._nav("Предыдущий", self._player.previous_track)

    def drain_errors(self) -> list[str]:
        """Сообщения об ошибках команд, накопленные с прошлого вызова."""
        messages: list[str] = []
        while True:
            try:
                messages.append(self._errors.get_nowait())
            except queue.Empty:
                return messages

    def snapshot(self) -> TraySnapshot:
        player = self._player
        track = player.current_track
        playing = getattr(player.state, "status", None)
        quality = player.current_quality
        return TraySnapshot(
            play_label="Пауза" if getattr(playing, "value", "") == "playing" else "Играть",
            quality_label=f"Источник: {quality.label()}" if quality else "Источник: —",
            tooltip=f"{TITLE} — {track.label}" if track else TITLE,
        )

    def shutdown(self) -> None:
        """Закрыть диспетчер, если он создан здесь; чужой не трогаем."""
        if self._owns_dispatcher:
            self._dispatcher.shutdown()


def _make_icon() -> Any:
    """Иконка рисуется кодом: не зависим от путей внутри репозитория."""
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QBrush, QColor, QIcon, QLinearGradient, QPainter, QPen, QPixmap

    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    gradient = QLinearGradient(0, 0, 64, 64)
    gradient.setColorAt(0.0, QColor("#4fd1ff"))
    gradient.setColorAt(1.0, QColor("#8b5cf6"))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QBrush(gradient))
    painter.drawEllipse(QRectF(3, 3, 58, 58))
    painter.setPen(QPen(QColor("#08111a"), 5))
    for index, height in enumerate((16, 30, 22)):
        x = 21 + index * 8
        painter.drawLine(x, 32 - height // 2, x, 32 + height // 2)
    painter.end()
    return QIcon(pixmap)


#: Публичное имя для окна: значок рисуется кодом и общий для трея окна и отдельного режима.
make_icon = _make_icon


def run_tray(player: Any, on_quit: Any = None, dispatcher: CommandDispatcher | None = None) -> int:
    """Показать трей и блокироваться до «Выхода».

    Сессия ядра уже должна играть: трей только управляет ею.
    """
    available, reason = is_available()
    if not available:
        raise TrayUnavailable(reason)

    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

    # instance() типизирован как QCoreApplication; в проекте нигде не создаётся
    # QCoreApplication/QGuiApplication, поэтому существующий экземпляр — QApplication.
    app = cast(QApplication, QApplication.instance() or QApplication(sys.argv))
    app.setApplicationName(TITLE)
    app.setQuitOnLastWindowClosed(False)

    if not QSystemTrayIcon.isSystemTrayAvailable():
        raise TrayUnavailable("системный лоток недоступен (нет панели/статус-нотификатора)")

    controller = TrayController(player, dispatcher)

    menu = QMenu()
    play_action = menu.addAction("Пауза")
    play_action.triggered.connect(controller.toggle_pause)
    next_action = menu.addAction("Следующий")
    next_action.triggered.connect(controller.next_track)
    previous_action = menu.addAction("Предыдущий")
    previous_action.triggered.connect(controller.previous_track)
    menu.addSeparator()
    quality_action = menu.addAction("Источник: —")
    quality_action.setEnabled(False)
    menu.addSeparator()
    quit_action = menu.addAction("Выход")
    quit_action.triggered.connect(app.quit)

    tray = QSystemTrayIcon(_make_icon(), app)
    tray.setToolTip(TITLE)
    tray.setContextMenu(menu)
    tray.show()
    tray.showMessage(TITLE, "«Моя волна» в трее", QSystemTrayIcon.MessageIcon.Information, 3000)

    def refresh() -> None:
        for message in controller.drain_errors():
            tray.showMessage(TITLE, message, QSystemTrayIcon.MessageIcon.Warning, 4000)
        snap = controller.snapshot()
        play_action.setText(snap.play_label)
        quality_action.setText(snap.quality_label)
        tray.setToolTip(snap.tooltip)

    timer = QTimer()
    timer.timeout.connect(refresh)
    timer.start(UPDATE_INTERVAL_MS)
    refresh()

    code = app.exec()
    timer.stop()
    tray.hide()
    controller.shutdown()
    if on_quit is not None:
        on_quit()
    return int(code)
