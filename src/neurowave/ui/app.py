"""Окно NeuroWave (Qt Widgets). PySide6 подключается лениво.

Правила, ради которых окно такое «тонкое»:

* ни одного обращения к IPC mpv из GUI-потока — состояние берётся из снимков
  `PlayerViewModel`, позиция читается фоновым потоком;
* все команды идут через последовательный диспетчер;
* ошибка любого действия показывается в статусной строке и не роняет окно.
"""

from __future__ import annotations

import logging
import sys
import threading
from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from .data.error_notice import DIAGNOSTICS, LOGIN, RETRY, RETRY_WAVE, SOUND_LAB
from .data.page_state import PageStatus
from .navigation import HOME, SECTIONS, section
from .state import UiPreferences, clamp_geometry, load_preferences, save_preferences
from .theme import DEEP_SPACE, build_stylesheet
from .timefmt import mmss as _mmss  # noqa: F401  (реэкспорт для тестов)
from .viewmodel import PlayerViewModel

if TYPE_CHECKING:
    from neurowave.domain import Track

    from .components.cover import Fetcher
    from .data.catalog import CatalogGateway
    from .data.loader import Loader

log = logging.getLogger(__name__)

TITLE = "NeuroWave"
REFRESH_MS = 200
DRAIN_MS = 50
NOWPLAYING_TICK_MS = 250
MIN_WIDTH = 900
MIN_HEIGHT = 600
COLLAPSE_BELOW = 1100
STATUS_COLOR = DEEP_SPACE.muted
ERROR_COLOR = DEEP_SPACE.error

# Дополнение к теме: обложка-заглушка и разделитель меню (в тему части A не входят).
EXTRA_QSS = (
    f"#Cover {{ background-color: {DEEP_SPACE.hover}; color: {DEEP_SPACE.muted}; "
    f"border-radius: {DEEP_SPACE.radius_button}px; font-size: 22px; }}\n"
    "#Transparent, QCheckBox, QSlider { background: transparent; }\n"
    f"#Separator {{ background-color: {DEEP_SPACE.border}; border: none; }}\n"
    f"QLineEdit {{ background-color: {DEEP_SPACE.panel}; border: 1px solid {DEEP_SPACE.border}; "
    f"border-radius: {DEEP_SPACE.radius_button}px; padding: 6px 10px; }}\n"
    f"QLineEdit:focus {{ border: 2px solid {DEEP_SPACE.cyan}; }}\n"
    f"QTableView#TrackTable, QListWidget#RefList, QListWidget#QueueList {{ background-color: {DEEP_SPACE.midnight}; "
    f"border: none; outline: none; selection-background-color: {DEEP_SPACE.hover}; "
    f"selection-color: {DEEP_SPACE.mint}; }}\n"
    f"QTableView#TrackTable::item, QListWidget#RefList::item, QListWidget#QueueList::item {{ padding: 6px 8px; }}\n"
    f"QHeaderView::section {{ background-color: {DEEP_SPACE.midnight}; color: {DEEP_SPACE.muted}; border: none; "
    f"border-bottom: 1px solid {DEEP_SPACE.border}; padding: 6px 8px; }}\n"
    f"QTabWidget::pane {{ border: none; background: transparent; }}\n"
    f"QTabBar::tab {{ background: {DEEP_SPACE.panel}; color: {DEEP_SPACE.muted}; padding: 7px 18px; font-size: 15px; border: 1px solid #3f3c36; margin-right: 3px; border-radius: 5px; margin-bottom: 7px; }}\n"
    f"QTabBar::tab:selected {{ background: {DEEP_SPACE.hover}; color: {DEEP_SPACE.ivory}; }}\n"
    f"QTabBar::tab:disabled {{ color: {DEEP_SPACE.disabled}; }}\n"
    f"QMenu {{ background-color: {DEEP_SPACE.panel}; border: 1px solid {DEEP_SPACE.border}; }}\n"
    f"QMenu::item {{ padding: 6px 20px; }}\n"
    f"QMenu::item:selected {{ background-color: {DEEP_SPACE.hover}; }}\n"
    f"QMenu::item:disabled {{ color: {DEEP_SPACE.muted}; }}\n"
    # Дорожка ползунков: по умолчанию тёмная линия на тёмном фоне не видна.
    f"QSlider::groove:horizontal {{ height: 4px; background: {DEEP_SPACE.border}; border-radius: 2px; }}\n"
    f"QSlider::sub-page:horizontal {{ background: {DEEP_SPACE.cyan}; border-radius: 2px; }}\n"
    f"QSlider::sub-page:horizontal:disabled {{ background: {DEEP_SPACE.border}; }}\n"
    f"QSlider::handle:horizontal {{ background: {DEEP_SPACE.ivory}; width: 12px; margin: -4px 0; border-radius: 2px; }}\n"
    f"QSlider::handle:horizontal:disabled {{ background: {DEEP_SPACE.muted}; }}\n"
)

EXTRA_QSS += f"""
QLineEdit, QTextEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
    background: #0b0c0b; color: {DEEP_SPACE.ivory}; border: 1px solid #45423b;
    border-radius: 5px; padding: 7px 10px; selection-background-color: {DEEP_SPACE.mint};
    selection-color: {DEEP_SPACE.midnight};
}}
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{
    border: 1px solid {DEEP_SPACE.mint};
}}
QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover {{ border-color: #606865; }}
QComboBox::drop-down {{ border: none; width: 24px; }}
QComboBox QAbstractItemView {{ background: {DEEP_SPACE.panel}; color: {DEEP_SPACE.ivory};
    border: 1px solid {DEEP_SPACE.border}; selection-background-color: {DEEP_SPACE.hover};
    selection-color: {DEEP_SPACE.mint}; outline: none; padding: 4px; }}
QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: none; }}
QScrollBar:vertical {{ background: transparent; width: 8px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #55612a; min-height: 28px; border-radius: 3px; }}
QScrollBar::handle:vertical:hover {{ background: #a6cc2a; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0px; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
QScrollBar:horizontal {{ background: transparent; height: 8px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: #55612a; min-width: 28px; border-radius: 3px; }}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0px; }}
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{ background: transparent; }}
QTabBar::tab:hover {{ color: {DEEP_SPACE.ivory}; background: {DEEP_SPACE.hover}; }}
QMenu {{ border-radius: 3px; padding: 5px; }}
QMenu::item {{ border-radius: 2px; }}
QTableView#TrackTable::item {{ padding: 5px 12px; border-bottom: 1px solid #262620; }}
QTableView#TrackTable::item:hover, QListWidget#QueueList::item:hover, QListWidget#RefList::item:hover {{
    background-color: #191c10;
}}
QCheckBox {{ spacing: 7px; color: {DEEP_SPACE.muted}; }}
QCheckBox#FrankySwitch {{ color: {DEEP_SPACE.ivory}; font-weight: bold; spacing: 10px; }}
QCheckBox#FrankySwitch:disabled {{ color: {DEEP_SPACE.disabled}; }}
QCheckBox:hover {{ color: {DEEP_SPACE.ivory}; }}
QToolTip {{ color: {DEEP_SPACE.ivory}; background: {DEEP_SPACE.hover};
    border: 1px solid {DEEP_SPACE.border}; padding: 6px; }}
QSlider::sub-page:horizontal {{ background: {DEEP_SPACE.mint}; }}
QLabel#RackLabel {{ color: #c9c8bd; font-size: 14px; letter-spacing: 1.6px; }}
#NowPlayingMode {{ background: transparent; border: 1px solid transparent; color: {DEEP_SPACE.ivory};
    border-radius: 6px; padding: 5px 12px; font-size: 15px; }}
#NowPlayingMode:hover {{ background: {DEEP_SPACE.hover}; color: {DEEP_SPACE.mint}; }}
#NowPlayingMode:checked, QTabBar::tab:selected {{ background: qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #cdf53f,stop:1 #a3cc17);
    color: {DEEP_SPACE.black}; border: 1px solid #e2ff8c; font-weight: 700; }}
#NowPlayingMode:focus {{ border: 2px solid {DEEP_SPACE.ivory}; }}
"""

#: Подписи событий ядра для строки статуса: служебные имена пользователю не показываем.
EVENT_LABELS = {
    "track": "Играет",
    "paused": "Пауза",
    "resumed": "Продолжено",
    "stopped": "Остановлено",
    "volume": "Громкость",
    "volume_limited": "Громкость ограничена",
    "output": "Аудиовыход",
    "output_lost": "Выход отключён, музыка на паузе",
    "cache_hit": "Из кеша",
    "prefetched": "Следующий трек загружен",
    "wave_extended": "Волна догружена",
    "wave_refill_failed": "Волна не догрузилась",
    "error": "Сбой воспроизведения",
    "failed": "Воспроизведение остановлено",
    "finished": "Очередь закончилась",
    "dsp_applied": "Профиль звука применён",
    "dsp_failed": "Профиль звука не применён",
}


def event_label(name: str) -> str:
    """Русская подпись события; неизвестное имя показывается как есть."""
    return EVENT_LABELS.get(name, name)


def _run_doctor(provider: str) -> Sequence[Any]:
    """Проверки окружения (блокирующие: сеть, keyring). Зовётся только из загрузчика."""
    from neurowave.cli_commands.doctor import collect_doctor

    return collect_doctor(provider)


class UiUnavailable(RuntimeError):
    """Qt недоступен: нет PySide6 или графической сессии."""


def is_available() -> tuple[bool, str]:
    try:
        from PySide6.QtWidgets import QApplication  # noqa: F401
    except Exception as exc:
        return False, (
            f"PySide6 недоступен ({type(exc).__name__}: {exc}). "
            "Установите: pip install -e '.[ui]'"
        )
    return True, ""


def _build_window(
    vm: PlayerViewModel,
    prefs: UiPreferences | None = None,
    catalog: CatalogGateway | None = None,
    loader: Loader | None = None,
    confirm_unlike: Callable[[Track], bool] | None = None,
    tray_factory: Callable[[], Any] | None = None,
    on_exit: Callable[[], None] | None = None,
    idle_tick_ms: int = NOWPLAYING_TICK_MS,
    clock: Callable[[], int] | None = None,
    save_settings: Callable[[], None] | None = None,
    doctor: Callable[[str], Sequence[Any]] | None = None,
    pick_directory: Callable[[str], str] | None = None,
    cover_dir: Path | None = None,
    cover_fetcher: Fetcher | None = None,
) -> Any:
    """Собрать окно. ``prefs`` — сохранённое состояние окна.

    Без ``prefs`` окно ничего не пишет на диск при закрытии (тесты, встраивание).
    ``catalog`` — шлюз к провайдеру для музыкальных страниц; без него они
    показывают «не поддерживается». ``loader`` — фоновый загрузчик: если он
    не передан, окно создаёт свой и закрывает его вместе с собой, а переданный
    остаётся на совести вызывающего. ``confirm_unlike`` — диалог «Убрать из
    избранного?»; по умолчанию ``QMessageBox.question``, в тестах подменяется.
    ``tray_factory`` возвращает значок трея или ``None`` (трея нет); по
    умолчанию значок создаётся, только если системный трей доступен.
    ``on_exit`` вызывается, когда закрытие окна означает выход из программы.
    ``idle_tick_ms`` и ``clock`` — интервал и часы скрытия управления в
    полноэкранном «Сейчас играет» (в тестах подменяются).
    ``save_settings`` пишет настройки на диск (зовётся в потоке загрузчика после
    подтверждённого изменения); без него страница не обещает запись. ``doctor``
    собирает проверки окружения (по умолчанию ``collect_doctor``, только в
    загрузчике), ``pick_directory`` — диалог выбора папки (по умолчанию
    ``QFileDialog``). ``cover_dir`` — каталог дискового кеша обложек
    (``cache_dir/covers``): по нему и по ``catalog`` (хосты и корень локальной
    библиотеки) создаётся ``CoverFetcher``; без каталога или без ``catalog``
    показываются только заглушки. ``cover_fetcher`` подменяет загрузчик (тесты).
    """
    from .data.covers import CoverFetcher, CoverStore
    from .data.like_controller import LikeController
    from .data.likes import LikeBook
    from .data.loader import Loader as _Loader
    from .data.shell_policy import close_action

    from PySide6.QtCore import QRectF, Qt, QTimer
    from PySide6.QtGui import QColor, QGuiApplication, QKeySequence, QPalette, QPixmapCache, QShortcut
    from PySide6.QtWidgets import (
        QApplication,
        QHBoxLayout,
        QMainWindow,
        QMessageBox,
        QProxyStyle,
        QStyle,
        QStackedWidget,
        QSystemTrayIcon,
        QVBoxLayout,
        QWidget,
    )

    class StudioStyle(QProxyStyle):
        """Draw accessible check marks consistently across the studio theme."""

        def __init__(self) -> None:
            super().__init__("Fusion")

        def pixelMetric(self, metric, option=None, widget=None):
            if metric in (QStyle.PixelMetric.PM_IndicatorWidth, QStyle.PixelMetric.PM_IndicatorHeight):
                if widget is not None and widget.objectName() == "FrankySwitch":
                    return 62 if metric == QStyle.PixelMetric.PM_IndicatorWidth else 34
                return 38 if metric == QStyle.PixelMetric.PM_IndicatorWidth else 20
            return super().pixelMetric(metric, option, widget)

        def drawPrimitive(self, element, option, painter, widget=None):
            if element != QStyle.PrimitiveElement.PE_IndicatorCheckBox:
                return super().drawPrimitive(element, option, painter, widget)
            enabled = bool(option.state & QStyle.StateFlag.State_Enabled)
            checked = bool(option.state & QStyle.StateFlag.State_On)
            from .components.toggle import draw_toggle
            draw_toggle(painter, QRectF(option.rect), checked, enabled, bool(option.state & QStyle.StateFlag.State_HasFocus))

    app_instance = cast(QApplication | None, QApplication.instance())
    if app_instance is not None and not getattr(app_instance, "_neurowave_studio_style", False):
        app_instance.setStyle(StudioStyle())
        # Рамку выпадающих списков стили не красят: она берёт цвет из палитры системы.
        palette = app_instance.palette()
        for role, color in (
            (QPalette.ColorRole.Window, DEEP_SPACE.panel),
            (QPalette.ColorRole.Base, DEEP_SPACE.panel),
            (QPalette.ColorRole.Button, DEEP_SPACE.panel),
            (QPalette.ColorRole.WindowText, DEEP_SPACE.ivory),
            (QPalette.ColorRole.Text, DEEP_SPACE.ivory),
            (QPalette.ColorRole.ButtonText, DEEP_SPACE.ivory),
        ):
            palette.setColor(role, QColor(color))
        app_instance.setPalette(palette)
        app_instance._neurowave_studio_style = True  # type: ignore[attr-defined]

    from .components.skin import install_fonts

    install_fonts()
    # Корпуса приборов рисуются один раз и хранятся готовыми: на весь экран нужно больше 10 МБ по умолчанию.
    QPixmapCache.setCacheLimit(max(QPixmapCache.cacheLimit(), 32 * 1024))
    from ..integrations.tray import make_icon
    from .components.app_tray import AppTray, CloseToTrayOption
    from .components.cover import CoverService
    from .components.error_bar import ErrorBar
    from .components.keyboard import PlayerKeys, allows_space, enter_as_double_click
    from .components.track_table import TrackTable
    from .components.player_bar import PlayerBar
    from .components.sidebar import Sidebar
    from .components.topbar import Topbar
    from .pages.common import MusicPage
    from .pages.favorites import FavoritesPage
    from .pages.home import HomePage
    from .pages.library import LibraryPage
    from .pages.nowplaying import NowPlayingPage
    from .pages.placeholder import placeholder_page
    from .pages.playlists import PlaylistsPage
    from .pages.queue import QueuePage
    from .pages.search import SearchPage
    from .pages.settings import SettingsPage
    from .pages.soundlab import soundlab_page
    from .soundlab import _ask_confirm as ask_confirm
    from .mini import MiniPlayer
    from .pages.wave import WavePage

    owns_loader = loader is None
    page_loader: Loader = loader if loader is not None else _Loader()
    if cover_fetcher is None and catalog is not None and cover_dir is not None:
        cover_fetcher = CoverFetcher(CoverStore(cover_dir), catalog.cover_hosts(), catalog.local_root())
    covers = CoverService(page_loader, cover_fetcher)
    persist = prefs is not None
    prefs = prefs if prefs is not None else UiPreferences()
    screens = [
        (geometry.x(), geometry.y(), geometry.width(), geometry.height())
        for geometry in (screen.availableGeometry() for screen in QGuiApplication.screens())
    ]
    prefs = clamp_geometry(prefs, screens, (MIN_WIDTH, MIN_HEIGHT))
    live_prefs: UiPreferences = prefs  # без Optional: для методов вложенного класса
    current: dict[str, str] = {"section": HOME}
    errors: dict[str, Any] = {"error": "", "normal": "Готово"}
    saved = {"done": False}
    quitting = {"on": False}
    exited = {"done": False}
    fullscreen: dict[str, Any] = {"on": False, "maximized": False}
    window_tray: dict[str, Any] = {"tray": None}
    mini_ref: dict[str, Any] = {"mini": None}

    class Shell(QMainWindow):
        def resizeEvent(self, event: Any) -> None:
            super().resizeEvent(event)
            apply_sidebar_width(event.size().width())

        def keyPressEvent(self, event: Any) -> None:
            key = event.key()
            if key == Qt.Key.Key_Escape and fullscreen["on"]:
                exit_fullscreen()
            elif key == Qt.Key.Key_F11:
                exit_fullscreen() if fullscreen["on"] else enter_fullscreen()
            else:
                nowplaying.poke()
                super().keyPressEvent(event)

        def closeEvent(self, event: Any) -> None:
            tray_here = window_tray["tray"] is not None
            if close_action(live_prefs.close_to_tray, tray_here, quitting["on"]) == "hide":
                # Окно прячется, процесс, плеер и Loader продолжают работать.
                event.ignore()
                if fullscreen["on"]:
                    exit_fullscreen()
                self.hide()
                tray = window_tray["tray"]
                if tray is not None:
                    tray.notify_hidden()
                return
            # Каждый шаг уборки отдельно: при выключенном quitOnLastWindowClosed
            # сбой одного шага не должен оставить процесс без окна и выхода.
            def quietly(step: Callable[[], Any]) -> None:
                try:
                    step()
                except Exception as exc:
                    # Текст исключения не пишем: в нём бывают токены.
                    log.warning("шаг закрытия окна не выполнен: %s", type(exc).__name__)

            try:
                if fullscreen["on"]:
                    quietly(exit_fullscreen)
                mini = mini_ref["mini"]
                if mini is not None:
                    quietly(mini.close_silently)
                quietly(nowplaying.shutdown)
                for ticker in (timer, drain_timer, output_timer):
                    quietly(ticker.stop)
                if persist:
                    quietly(save_window_state)
                if owns_loader:
                    quietly(page_loader.close)
                tray = window_tray["tray"]
                if tray is not None:
                    quietly(tray.close)
                super().closeEvent(event)
            finally:
                if on_exit is not None and not exited["done"]:
                    exited["done"] = True
                    on_exit()

    window = Shell()
    window.setWindowTitle(TITLE)
    window.setMinimumSize(MIN_WIDTH, MIN_HEIGHT)
    window.resize(prefs.width, prefs.height)
    if prefs.x is not None and prefs.y is not None:
        window.move(prefs.x, prefs.y)
    if prefs.maximized:
        window.setWindowState(window.windowState() | Qt.WindowState.WindowMaximized)
    window.setWindowIcon(make_icon())
    window.setStyleSheet(build_stylesheet() + EXTRA_QSS)

    def refresh() -> None:
        # Снимок читается один раз за кадр и раздаётся компонентам.
        snap = vm.snapshot()
        window.setProperty("reduced",prefs.franky_reduced or vm.franky_reduced_motion)
        player_bar.update_state(snap)
        nowplaying.update_state(snap)
        topbar.update_state(snap)
        sidebar.update_state(snap)
        mini = mini_ref["mini"]
        if mini is not None:
            mini.setProperty("reduced",window.property("reduced"))
            mini.update_state(snap)
        tray = window_tray["tray"]
        if tray is not None:
            tray.update_state(snap)
        for page in music.values():
            page.update_state(snap)
        soundlab.update_state(snap)
        settings_page.update_state(snap)
        events = vm.drain()
        error_bar.feed(events)
        normal = ""
        cleared = False
        fresh_errors: list[str] = []
        for event in events:
            if event.name == "command_done":
                # Подтверждение команд Sound Lab и настроек: ждёт его страница, а не строка статуса.
                if not settings_page.handle_event(event.name, event.payload):
                    soundlab.handle_event(event.name, event.payload)
                continue
            if event.name == "command_error":
                if not settings_page.handle_event(event.name, event.payload):
                    soundlab.handle_event(event.name, event.payload)
                # Ошибка команды из рабочего потока: показывается до
                # подтверждённого успеха или более новой ошибки и не
                # стирается фоновыми событиями.
                errors["error"] = str(event.payload.get("message") or "не удалось выполнить команду")
                fresh_errors.append(str(errors["error"]))
                continue
            if event.name == "command_ok":
                # View-model присылает успех только тогда, когда он снимает
                # показанную ошибку и не является запоздавшим.
                errors["error"] = ""
                cleared = True
                continue
            if event.name in ("output", "output_lost"):
                load_outputs()  # подпись выхода обновится после фоновой загрузки
            track = event.payload.get("track")
            normal = event_label(event.name) + (f" · {track.label}" if track else "")
        if errors["error"]:
            set_status(f"Ошибка: {errors['error']}", error=True)
        elif normal:
            errors["normal"] = normal
            set_status(normal)
        elif cleared:
            set_status(str(errors["normal"]))
        sync_error_views(str(errors["error"]), fresh_errors)

    def set_status(text: str, *, error: bool = False) -> None:
        # Строка статуса окна и страница «Сейчас играет» (в полном экране плеер-бара нет).
        player_bar.show_status(text, error=error)
        nowplaying.show_status(text, error=error)

    def sync_error_views(text: str, fresh: list[str]) -> None:
        # Мини-плеер: короткий значок с подсказкой; трей: уведомление, когда окно скрыто (D-05).
        mini = mini_ref["mini"]
        if mini is not None:
            mini.set_error(text)
        tray = window_tray["tray"]
        if tray is not None:
            for message in fresh:
                tray.notify_error(message)

    def guarded(action: str, fn: Any) -> None:
        # Ошибка не снимается при постановке команды: успехом считается
        # только подтверждённое завершение, иначе запоздавшее событие об
        # ошибке прошлой команды снова зажгло бы уже снятый статус.
        try:
            fn()
        except Exception as exc:
            # Синхронная ошибка (например, диспетчер уже закрыт): показываем
            # её через view-model, чтобы `last_error` и статус не расходились.
            vm.report_error(f"не удалось выполнить действие «{action.lower()}»", exc)
            refresh()

    def ask_unlike(track: Track) -> bool:
        answer = QMessageBox.question(
            window,
            "Убрать из избранного",
            f"Убрать «{track.title}» из избранного?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return bool(answer == QMessageBox.StandardButton.Yes)

    likes: LikeController = LikeController(
        LikeBook(), catalog, page_loader, confirm_unlike if confirm_unlike is not None else ask_unlike
    )
    topbar = Topbar(lambda: sidebar.select("settings"))
    from .components.transition import PageTransition

    pages = QStackedWidget()
    transition = PageTransition(pages)
    from PySide6.QtWidgets import QSizePolicy
    pages.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Ignored)
    page_index: dict[str, int] = {}
    home = HomePage(vm, guarded, catalog, page_loader, likes=likes)
    wave = WavePage(vm, guarded, catalog, page_loader,likes=likes)
    for hero in (home.hero, wave.hero):
        hero.attach(vm, prefs)
    playlists = PlaylistsPage(vm, guarded, catalog, page_loader, likes=likes)
    search = SearchPage(
        vm,
        guarded,
        catalog,
        page_loader,
        open_playlist=lambda ref: open_playlist(ref),
        likes=likes,
        field=topbar.search,
    )
    library = LibraryPage(vm, guarded, catalog, page_loader, likes=likes)
    favorites = FavoritesPage(vm, guarded, catalog, page_loader, likes=likes)
    queue_page = QueuePage(vm, guarded)
    nowplaying = NowPlayingPage(
        vm,
        guarded,
        likes,
        prefs,
        on_fullscreen=lambda on: enter_fullscreen() if on else exit_fullscreen(),
        tick_ms=idle_tick_ms,
        clock=clock,
        covers=covers,
        external_transport=True,
    )
    soundlab = soundlab_page(vm, confirm=lambda text: ask_confirm(window, text))
    soundlab.analyzer.attach(prefs)
    # Страницы с данными: им раздаются снимок кадра и результаты загрузчика.
    music: dict[str, MusicPage] = {
        "home": home,
        "wave": wave,
        "search": search,
        "library": library,
        "favorites": favorites,
        "playlists": playlists,
        "queue": queue_page,
    }

    def go(section_id: str) -> None:
        item = section(section_id)
        current["section"] = item.id
        topbar.show_section(item)
        if item.id == "franky":
            nowplaying.mode_buttons["franky"].setChecked(True)
        transition.switch(
            page_index["nowplaying" if item.id == "franky" else item.id],
            prefs.franky_reduced or vm.franky_reduced_motion,
        )
        queue_page.active = item.id == "queue"
        if item.id == "settings":
            settings_page.on_show()
        page = music.get(item.id)
        if page is not None:
            page.on_show()

    def open_playlist(ref: Any) -> None:
        sidebar.select("playlists")
        playlists.open_ref(ref)

    def apply_outputs(result: Any) -> None:
        state = result.state
        items = list(state.items) if state.status is PageStatus.READY else []
        if items:
            player_bar.set_outputs(items)
            vm.set_output_labels(items)

    def drain_pages() -> None:
        # Результаты фоновых загрузок приходят сюда из очереди загрузчика, не из потоков.
        for result in page_loader.drain():
            if result.key == "outputs":
                apply_outputs(result)
                continue
            if covers.handles(result.key):
                covers.apply(result)
                continue
            if likes.handles(result.key):
                likes.apply(result)
            if settings_page.handles(result.key):
                settings_page.apply(result)
            for page in music.values():
                if page.handles(result.key):
                    page.apply(result)

    # Трей окна: есть только если системный трей доступен (или его дал tray_factory).
    tray_icon: Any
    if tray_factory is not None:
        tray_icon = tray_factory()
    elif QSystemTrayIcon.isSystemTrayAvailable():
        tray_icon = QSystemTrayIcon(make_icon())
    else:
        tray_icon = None

    def set_close_to_tray(value: bool) -> None:
        prefs.close_to_tray = value
        close_option.set_checked(value)
        tray = window_tray["tray"]
        if tray is not None:
            tray.set_close_to_tray(value)

    close_option = CloseToTrayOption(prefs, tray_icon is not None, set_close_to_tray)

    save_lock = threading.Lock()

    def save_job() -> None:
        # Загрузчик с несколькими потоками: записи настроек не пересекаются.
        if save_settings is not None:
            with save_lock:
                save_settings()

    def choose_directory(start: str) -> str:
        from pathlib import Path

        from PySide6.QtWidgets import QFileDialog

        return str(
            QFileDialog.getExistingDirectory(window, "Папка локальной музыки", start or str(Path.home()))
        )

    settings_page = SettingsPage(
        vm,
        guarded,
        page_loader,
        catalog,
        close_option=close_option,
        save_settings=save_job if save_settings is not None else None,
        doctor=doctor if doctor is not None else _run_doctor,
        pick_directory=pick_directory if pick_directory is not None else choose_directory,
        on_open_soundlab=lambda: sidebar.select("soundlab"),
    )

    # Порядок создания задаёт Tab-порядок: sidebar → страница → player bar.
    sidebar = Sidebar(go)
    home.navigate = sidebar.select
    nowplaying.upcoming.open_queue = lambda: sidebar.select("queue")
    if hasattr(nowplaying.upcoming.signal, "attach"):
        nowplaying.upcoming.signal.attach(prefs)
    home.next_card.cover.set_service(covers)
    home.shelf.set_covers(covers)
    queue_page.vinyl.set_service(covers)
    home.current_cover.set_service(covers)
    library.shelf.set_covers(covers)
    for refs in (playlists.refs, search.artists, search.albums, search.playlists):
        covers.ready.connect(lambda _, view=refs: view.viewport().update() if view.isVisible() else None)
    for mode in ("minimal", "album", "spectrum"):
        nowplaying.mode_buttons[mode].toggled.connect(
            lambda checked: sidebar.select("nowplaying") if checked and current["section"] == "franky" else None
        )
    for item in SECTIONS:
        if item.id in music:
            widget = music[item.id].widget
        elif item.id == "soundlab":
            widget = soundlab.widget
        elif item.id == "nowplaying":
            widget = nowplaying.widget
        elif item.id == "settings":
            widget = settings_page.widget
        else:
            widget = placeholder_page(item)
        page_index[item.id] = pages.addWidget(widget)
    player_bar = PlayerBar(vm, guarded, likes=likes, on_mini=lambda: open_mini(), covers=covers)

    def open_search_for_query(text: str) -> None:
        if text.strip() and current["section"] != "search":
            sidebar.select("search")

    search.on_query_changed = open_search_for_query

    def open_settings(section_id: str) -> None:
        sidebar.select("settings")
        settings_page.select_section(section_id)

    error_bar = ErrorBar(
        {
            RETRY: lambda: guarded("Повторить", vm.retry),
            RETRY_WAVE: lambda: guarded("Повторить", vm.start_wave),
            LOGIN: lambda: open_settings("sources"),
            SOUND_LAB: lambda: sidebar.select("soundlab"),
            DIAGNOSTICS: lambda: open_settings("diagnostics"),
        }
    )

    central = QWidget()
    # Слева на всю высоту логотип, меню и табличка состояния; справа панель, страница и пульт.
    body = QHBoxLayout(central)
    body.setContentsMargins(0, 0, 0, 0)
    body.setSpacing(0)
    outer = QVBoxLayout()
    outer.setContentsMargins(0, 0, 0, 0)
    outer.setSpacing(0)
    body.addWidget(sidebar)
    body.addLayout(outer, 1)
    outer.addWidget(topbar)
    outer.addWidget(pages, 1)
    outer.addWidget(error_bar)
    outer.addWidget(player_bar)
    topbar.adopt(player_bar.output, player_bar.pure)
    window.setCentralWidget(central)
    for table in window.findChildren(TrackTable):
        table.set_covers(covers)  # обложки только в видимых строках
    enter_as_double_click(queue_page.list)

    def apply_sidebar_width(width: int) -> None:
        if prefs.sidebar_collapsed is not None:
            collapsed = prefs.sidebar_collapsed
        else:
            collapsed = width < COLLAPSE_BELOW
        if collapsed != sidebar.collapsed:
            sidebar.set_collapsed(collapsed)

    def save_window_state() -> None:
        if saved["done"]:
            return
        saved["done"] = True
        if fullscreen["on"]:
            exit_fullscreen()  # иначе в файл попадёт размер полного экрана
        maximized = window.isMaximized()
        geometry = window.normalGeometry() if maximized else window.geometry()
        # move() при запуске ставит рамку, а geometry() без неё: иначе окно сползает на высоту заголовка.
        frame = window.frameGeometry().topLeft() - window.geometry().topLeft()
        # replace(): трей, мини-плеер и режим «Сейчас играет» хранятся в тех же prefs.
        state = replace(
            prefs,
            width=geometry.width(),
            height=geometry.height(),
            x=geometry.x() + frame.x(),
            y=geometry.y() + frame.y(),
            maximized=maximized,
            section=current["section"],
        )
        try:
            save_preferences(state)
        except Exception:
            # Закрытию окна это не мешает.
            log.warning("не удалось сохранить состояние окна", exc_info=True)

    # Явный Tab-порядок: sidebar → страница → player bar → настройки в topbar.
    chain: list[QWidget] = [sidebar.buttons[item.id] for item in SECTIONS]
    chain += [home.wave_button, error_bar.action_button, error_bar.close_button]
    chain += [
        player_bar.like_button,
        player_bar.prev_button,
        player_bar.play_button,
        player_bar.next_button,
        player_bar.stop_button,
        player_bar.mini_button,
        player_bar.seek,
        player_bar.volume,
        player_bar.profile,
        topbar.search,
        player_bar.output,
        player_bar.pure,
        topbar.settings_button,
    ]
    for first, second in zip(chain, chain[1:], strict=False):
        QWidget.setTabOrder(first, second)

    # Раздел из сохранённого состояния: неизвестный или ещё не готовый — главная.
    restored = section(prefs.section)
    sidebar.select(restored.id if restored.ready else HOME)
    apply_sidebar_width(prefs.width)

    def load_outputs() -> None:
        # IPC mpv и pactl — только в потоке загрузчика, не в GUI-потоке.
        page_loader.request(
            "outputs",
            lambda: [(item.id, item.label()) for item in vm.player.outputs()],
            "получить список выходов",
            "Выходов нет",
        )

    def toggle_from_keyboard() -> None:
        # Правило «когда Space не наш» описано в components/keyboard.py.
        if allows_space(QApplication.focusWidget()):
            guarded("Пауза", vm.toggle)

    def focus_search() -> None:
        # Ctrl+F открывает «Поиск», включая поле в верхней панели.
        exit_fullscreen()
        sidebar.select("search")
        search.focus()

    # --- полный экран «Сейчас играет» ---------------------------------------------
    def enter_fullscreen() -> None:
        if fullscreen["on"]:
            return
        sidebar.select("nowplaying")
        fullscreen["on"] = True
        fullscreen["maximized"] = window.isMaximized()
        for part in (sidebar, topbar, player_bar):
            part.hide()
        error_bar.set_suppressed(True)  # в полном экране ошибку показывает его строка статуса
        nowplaying.set_fullscreen(True)
        window.showFullScreen()
        window.setFocus()

    def exit_fullscreen() -> None:
        if not fullscreen["on"]:
            return
        fullscreen["on"] = False
        for part in (sidebar, topbar, player_bar):
            part.show()
        error_bar.set_suppressed(False)
        nowplaying.set_fullscreen(False)
        if fullscreen["maximized"]:
            window.showMaximized()
        else:
            window.showNormal()

    # --- мини-плеер и возврат главного окна ------------------------------------------
    def restore_main(close_mini: bool = True) -> None:
        mini = mini_ref["mini"]
        if close_mini and mini is not None and mini.isVisible():
            mini.close_silently()
        window.setWindowState(window.windowState() & ~Qt.WindowState.WindowMinimized)
        window.show()
        window.raise_()
        window.activateWindow()

    def open_mini() -> None:
        exit_fullscreen()
        mini = mini_ref["mini"]
        if mini is None:
            mini = MiniPlayer(
                vm,
                guarded,
                likes,
                prefs,
                on_restore=lambda: restore_main(close_mini=False),
                stylesheet=window.styleSheet(),
                covers=covers,
            )
            mini_ref["mini"] = mini
            keys.watch(mini)
        mini.update_state(vm.snapshot())
        mini.set_error(str(errors["error"]))
        mini.open()
        if window_tray["tray"] is not None:
            window.hide()  # музыка играет, окно вернётся из трея или кнопкой мини-плеера
        else:
            window.showMinimized()

    def request_quit() -> None:
        # «Выход» идёт обычным закрытием окна: сохранение, Loader, aboutToQuit.
        quitting["on"] = True
        window.close()

    if tray_icon is not None:
        window_tray["tray"] = AppTray(
            vm,
            likes,
            on_show=restore_main,
            on_mini=open_mini,
            on_quit=request_quit,
            prefs=prefs,
            icon=tray_icon,
            guarded=guarded,
            window_visible=window.isVisible,
            on_close_to_tray=set_close_to_tray,
            stylesheet=window.styleSheet(),
        )

    # Не QShortcut: фильтр видит клавишу раньше кнопок, таблиц и списков.
    keys = PlayerKeys(toggle_from_keyboard, window)
    keys.watch(window)
    find = QShortcut(QKeySequence.StandardKey.Find, window)
    find.setContext(Qt.ShortcutContext.WindowShortcut)
    find.activated.connect(focus_search)

    timer = QTimer(window)
    timer.timeout.connect(refresh)
    timer.start(REFRESH_MS)
    drain_timer = QTimer(window)
    drain_timer.timeout.connect(drain_pages)
    drain_timer.start(DRAIN_MS)
    output_timer = QTimer(window)
    output_timer.timeout.connect(load_outputs)
    output_timer.start(5000)
    load_outputs()
    shown_error = {"text": ""}

    def show_like_error() -> None:
        # Ошибка лайка видна в строке статуса; текст уже безопасный (state_from_error).
        text = likes.last_error
        if text and text != shown_error["text"]:
            set_status(text, error=True)
        shown_error["text"] = text

    likes.on_change(show_like_error)
    likes.start()
    refresh()
    window.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    window.setFocus(Qt.FocusReason.OtherFocusReason)
    # Для тестов: один кадр обновления без запуска таймера.
    window._refresh = refresh  # type: ignore[attr-defined]
    window._status = player_bar.status  # type: ignore[attr-defined]
    window._viewmodel = vm  # type: ignore[attr-defined]
    window._catalog = catalog  # type: ignore[attr-defined]
    window._likes = likes  # type: ignore[attr-defined]
    window._loader = page_loader  # type: ignore[attr-defined]
    window._covers = covers  # type: ignore[attr-defined]
    window._music_pages = music  # type: ignore[attr-defined]
    window._soundlab = soundlab  # type: ignore[attr-defined]
    window._settings = settings_page  # type: ignore[attr-defined]
    window._drain_pages = drain_pages  # type: ignore[attr-defined]
    window._sidebar = sidebar  # type: ignore[attr-defined]
    window._pages = pages  # type: ignore[attr-defined]
    window._nav_buttons = sidebar.buttons  # type: ignore[attr-defined]
    window._topbar = topbar  # type: ignore[attr-defined]
    window._player_bar = player_bar  # type: ignore[attr-defined]
    window._error_bar = error_bar  # type: ignore[attr-defined]
    window._save_state = save_window_state if persist else (lambda: None)  # type: ignore[attr-defined]
    window._toggle_from_keyboard = toggle_from_keyboard  # type: ignore[attr-defined]
    window._prefs = prefs  # type: ignore[attr-defined]
    window._tray = window_tray["tray"]  # type: ignore[attr-defined]
    window._nowplaying = nowplaying  # type: ignore[attr-defined]
    window._close_option = close_option  # type: ignore[attr-defined]
    window._open_mini = open_mini  # type: ignore[attr-defined]
    window._mini_player = lambda: mini_ref["mini"]  # type: ignore[attr-defined]
    window._request_quit = request_quit  # type: ignore[attr-defined]
    window._restore_main = restore_main  # type: ignore[attr-defined]
    window._enter_fullscreen = enter_fullscreen  # type: ignore[attr-defined]
    window._exit_fullscreen = exit_fullscreen  # type: ignore[attr-defined]
    window._is_fullscreen = lambda: bool(fullscreen["on"])  # type: ignore[attr-defined]
    return window


def run_window(
    player: Any,
    catalog: CatalogGateway | None = None,
    save_settings: Callable[[], None] | None = None,
    cover_dir: Path | None = None,
    mpris: bool = False,
) -> int:
    """Показать окно и блокироваться до закрытия.

    ``save_settings`` — запись настроек на диск после подтверждённого изменения
    на странице «Настройки» (вызывается в потоке загрузчика). ``cover_dir`` —
    каталог кеша обложек; по умолчанию ``Paths.resolve().cache_dir / "covers"``.
    ``mpris`` публикует окно для медиа-клавиш и системной панели.
    """
    import signal
    from neurowave.config import Paths

    available, reason = is_available()
    if not available:
        raise UiUnavailable(reason)

    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    app = cast(QApplication, QApplication.instance() or QApplication(sys.argv))
    app.setApplicationName(TITLE)
    viewmodel = PlayerViewModel(player)
    viewmodel.start_polling()
    try:
        prefs = load_preferences()
    except Exception:
        log.warning("не удалось прочитать состояние окна", exc_info=True)
        prefs = UiPreferences()
    # Окно с треем прячется, а не закрывается, поэтому «последнее окно закрыто»
    # больше не повод выйти: программу завершает closeEvent через on_exit.
    app.setQuitOnLastWindowClosed(False)
    window = _build_window(
        viewmodel,
        prefs,
        catalog=catalog,
        on_exit=app.quit,
        save_settings=save_settings,
        cover_dir=cover_dir if cover_dir is not None else Paths.resolve().cache_dir / "covers",
    )
    window.show()
    stop_mpris: Callable[[], None] | None = None
    if mpris:
        from .mpris_window import attach_mpris

        stop_mpris = attach_mpris(player, window)  # не ждёт шину
    # app.quit() (SIGTERM, выход из сессии) не закрывает окна и не шлёт
    # closeEvent: состояние окна сохраняется отдельно.
    app.aboutToQuit.connect(window._save_state)
    app.aboutToQuit.connect(window._nowplaying.shutdown)

    # Qt-цикл выполняется в C++ и не даёт Python обработать сигнал: без
    # «сердцебиения» SIGTERM/SIGINT не закрывают окно, и процесс остаётся
    # висеть после выхода из сессии.
    heartbeat = QTimer()
    heartbeat.timeout.connect(lambda: None)
    heartbeat.start(150)

    previous: dict[int, Any] = {}

    def request_quit(*_args: Any) -> None:
        app.quit()

    for name in ("SIGINT", "SIGTERM", "SIGHUP"):
        signum = getattr(signal, name, None)
        if signum is None:
            continue
        try:
            previous[signum] = signal.getsignal(signum)
            signal.signal(signum, request_quit)
        except (ValueError, OSError):
            pass
    try:
        return app.exec()
    finally:
        heartbeat.stop()
        if stop_mpris is not None:
            stop_mpris()
        for signum, handler in previous.items():
            try:
                signal.signal(signum, handler)
            except (ValueError, OSError):
                pass
        viewmodel.close()
