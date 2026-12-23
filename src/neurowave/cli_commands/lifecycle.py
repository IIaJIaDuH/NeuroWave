"""Жизненный цикл процесса: сигналы, необработанные ошибки, окно при сбое.

Запуск из ярлыка не имеет терминала, поэтому traceback в stderr для
пользователя равен тишине. Здесь ошибки слотов Qt и потоков пишутся в
журнал проекта, а фатальная ошибка GUI-команды показывается окном.
"""

from __future__ import annotations

import logging
import os
import signal
import sys
import threading
from pathlib import Path
from types import TracebackType
from typing import Any, Callable

log = logging.getLogger(__name__)


def _raise_interrupt(signum, frame):
    """Завершение по SIGTERM/SIGHUP не должно оставлять mpv-сироту.

    Сигнал превращается в KeyboardInterrupt, чтобы отработали finally
    в сессии и backend.shutdown() закрыл mpv.
    """
    raise KeyboardInterrupt


def install_signal_handlers() -> None:
    for name in ("SIGTERM", "SIGHUP"):
        number = getattr(signal, name, None)
        if number is None:
            continue
        try:
            signal.signal(number, _raise_interrupt)
        except (OSError, ValueError, RuntimeError):
            pass


#: Команды с окном: их запускают из ярлыка, где stderr никто не видит.
GUI_COMMANDS = frozenset({"app", "tray"})


def log_hint(log_file: Path | None) -> str:
    if log_file is not None:
        return f"Подробности записаны в журнал: {log_file}"
    return "Журнал недоступен (выключен или не удалось открыть файл журнала)."


def _stderr_is_tty() -> bool:
    try:
        return bool(sys.stderr.isatty())
    except Exception:
        return False


def show_fatal_dialog(message: str) -> None:
    """Показать ошибку окном, если это вообще возможно.

    Qt подключается лениво: ``--help`` и headless-команды не должны требовать
    PySide6. Без графической сессии или не из главного потока молча выходим —
    сообщение уже ушло в stderr и журнал, а QWidget из чужого потока опаснее
    тишины. Ошибка самого диалога исходную не маскирует.
    """
    if threading.current_thread() is not threading.main_thread():
        return
    try:
        from PySide6.QtWidgets import QApplication, QMessageBox

        if QApplication.instance() is None:
            if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
                return
            QApplication(["neurowave"])
        QMessageBox.critical(None, "NeuroWave", message)
    except Exception:
        log.debug("не удалось показать окно с ошибкой", exc_info=True)


def maybe_show_gui_error(
    command: str, message: str, reporter: dict[str, bool] | None = None
) -> None:
    """Окно с ошибкой — только GUI-команде без терминала и один раз за запуск."""
    if command not in GUI_COMMANDS or _stderr_is_tty():
        return
    if reporter is not None:
        if reporter.get("dialog_shown"):
            return
        reporter["dialog_shown"] = True
    show_fatal_dialog(message)


def install_excepthooks(
    command: str, log_file: Path | None, reporter: dict[str, bool]
) -> Callable[[], None]:
    """Необработанные ошибки слотов Qt и потоков — в журнал, а не в никуда.

    Без хуков ошибка слота уходила traceback'ом в stderr, которого при
    запуске из ярлыка нет. KeyboardInterrupt/SystemExit не перехватываем:
    это штатное завершение, его обрабатывает прежний хук. Возвращает
    функцию восстановления прежних хуков.
    """
    previous_sys = sys.excepthook
    previous_thread = threading.excepthook

    def _report(exc_type: type[BaseException], exc_value: BaseException, tb: TracebackType | None) -> None:
        log.error("необработанная ошибка", exc_info=(exc_type, exc_value, tb))
        try:
            print(f"Ошибка: {exc_value}. {log_hint(log_file)}", file=sys.stderr)
        except Exception:
            pass
        maybe_show_gui_error(
            command,
            f"NeuroWave столкнулся с внутренней ошибкой: {exc_value}\n\n{log_hint(log_file)}",
            reporter,
        )

    def sys_hook(
        exc_type: type[BaseException], exc_value: BaseException, tb: TracebackType | None
    ) -> None:
        if issubclass(exc_type, (KeyboardInterrupt, SystemExit)):
            previous_sys(exc_type, exc_value, tb)
            return
        _report(exc_type, exc_value, tb)

    def thread_hook(args: Any) -> None:
        if issubclass(args.exc_type, (KeyboardInterrupt, SystemExit)):
            previous_thread(args)
            return
        name = getattr(args.thread, "name", "?")
        log.error(
            "необработанная ошибка в потоке %s",
            name,
            exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
        )
        try:
            print(f"Ошибка: {args.exc_value}. {log_hint(log_file)}", file=sys.stderr)
        except Exception:
            pass
        # Окно из рабочего потока не показываем: QWidget живёт в главном.

    sys.excepthook = sys_hook
    threading.excepthook = thread_hook

    def restore() -> None:
        # Не затираем хук, если за время команды его заменил кто-то ещё.
        if sys.excepthook is sys_hook:
            sys.excepthook = previous_sys
        if threading.excepthook is thread_hook:
            threading.excepthook = previous_thread

    return restore


