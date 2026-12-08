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
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from .navigation import HOME, SECTIONS, section
from .state import UiPreferences, clamp_geometry, load_preferences, save_preferences
from .theme import DEEP_SPACE, build_stylesheet
from .timefmt import mmss as _mmss  # noqa: F401  (реэкспорт для тестов)
from .viewmodel import PlayerViewModel

if TYPE_CHECKING:
    from neurowave.domain import Track

    from .data.catalog import CatalogGateway
    from .data.loader import Loader

log = logging.getLogger(__name__)

TITLE = "NeuroWave"
REFRESH_MS = 200
DRAIN_MS = 50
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
    f"QHeaderView::section {{ background-color: {DEEP_SPACE.panel}; color: {DEEP_SPACE.muted}; border: none; "
    f"border-bottom: 1px solid {DEEP_SPACE.border}; padding: 6px 8px; }}\n"
    f"QTabWidget::pane {{ border: none; }}\n"
    f"QTabBar::tab {{ background: transparent; color: {DEEP_SPACE.muted}; padding: 8px 16px; border: none; }}\n"
    f"QTabBar::tab:selected {{ color: {DEEP_SPACE.mint}; border-bottom: 2px solid {DEEP_SPACE.mint}; }}\n"
    f"QTabBar::tab:disabled {{ color: {DEEP_SPACE.border}; }}\n"
    f"QMenu {{ background-color: {DEEP_SPACE.panel}; border: 1px solid {DEEP_SPACE.border}; }}\n"
    f"QMenu::item {{ padding: 6px 20px; }}\n"
    f"QMenu::item:selected {{ background-color: {DEEP_SPACE.hover}; }}\n"
    f"QMenu::item:disabled {{ color: {DEEP_SPACE.muted}; }}\n"
    # Дорожка ползунков: по умолчанию тёмная линия на тёмном фоне не видна.
    f"QSlider::groove:horizontal {{ height: 4px; background: {DEEP_SPACE.border}; border-radius: 2px; }}\n"
    f"QSlider::sub-page:horizontal {{ background: {DEEP_SPACE.cyan}; border-radius: 2px; }}\n"
    f"QSlider::sub-page:horizontal:disabled {{ background: {DEEP_SPACE.border}; }}\n"
    f"QSlider::handle:horizontal {{ background: {DEEP_SPACE.ivory}; width: 12px; margin: -4px 0; border-radius: 6px; }}\n"
    f"QSlider::handle:horizontal:disabled {{ background: {DEEP_SPACE.muted}; }}\n"
)

#: Подписи событий ядра для строки статуса: служебные имена пользователю не показываем.
EVENT_LABELS = {
    "track": "Играет",
    "paused": "Пауза",
    "resumed": "Продолжено",
    "stopped": "Остановлено",
    "volume": "Громкость",
    "volume_limited": "Громкость ограничена",
    "output": "Аудиовыход",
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
) -> Any:
    """Собрать окно. ``prefs`` — сохранённое состояние окна.

    Без ``prefs`` окно ничего не пишет на диск при закрытии (тесты, встраивание).
    ``catalog`` — шлюз к провайдеру для музыкальных страниц; без него они
    показывают «не поддерживается». ``loader`` — фоновый загрузчик: если он
    не передан, окно создаёт свой и закрывает его вместе с собой, а переданный
    остаётся на совести вызывающего. ``confirm_unlike`` — диалог «Убрать из
    избранного?»; по умолчанию ``QMessageBox.question``, в тестах подменяется.
    """
    from .data.like_controller import LikeController
    from .data.likes import LikeBook
    from .data.loader import Loader as _Loader

    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtGui import QGuiApplication, QKeySequence, QShortcut
    from PySide6.QtWidgets import (
        QAbstractButton,
        QApplication,
        QComboBox,
        QHBoxLayout,
        QLineEdit,
        QMainWindow,
        QMessageBox,
        QStackedWidget,
        QVBoxLayout,
        QWidget,
    )

    from .components.player_bar import PlayerBar
    from .components.sidebar import Sidebar
    from .components.topbar import Topbar
    from .pages.common import MusicPage
    from .pages.favorites import FavoritesPage
    from .pages.home import HomePage
    from .pages.library import LibraryPage
    from .pages.placeholder import placeholder_page
    from .pages.playlists import PlaylistsPage
    from .pages.queue import QueuePage
    from .pages.search import SearchPage
    from .pages.soundlab import soundlab_page
    from .soundlab import _ask_confirm as ask_confirm
    from .pages.wave import WavePage

    owns_loader = loader is None
    page_loader: Loader = loader if loader is not None else _Loader()
    persist = prefs is not None
    prefs = prefs if prefs is not None else UiPreferences()
    screens = [
        (geometry.x(), geometry.y(), geometry.width(), geometry.height())
        for geometry in (screen.availableGeometry() for screen in QGuiApplication.screens())
    ]
    prefs = clamp_geometry(prefs, screens, (MIN_WIDTH, MIN_HEIGHT))
    current: dict[str, str] = {"section": HOME}
    errors: dict[str, Any] = {"error": "", "normal": "Готово"}
    saved = {"done": False}

    class Shell(QMainWindow):
        def resizeEvent(self, event: Any) -> None:
            super().resizeEvent(event)
            apply_sidebar_width(event.size().width())

        def closeEvent(self, event: Any) -> None:
            if persist:
                save_window_state()
            if owns_loader:
                page_loader.close()
            super().closeEvent(event)

    window = Shell()
    window.setWindowTitle(TITLE)
    window.setMinimumSize(MIN_WIDTH, MIN_HEIGHT)
    window.resize(prefs.width, prefs.height)
    if prefs.x is not None and prefs.y is not None:
        window.move(prefs.x, prefs.y)
    if prefs.maximized:
        window.setWindowState(window.windowState() | Qt.WindowState.WindowMaximized)
    window.setStyleSheet(build_stylesheet() + EXTRA_QSS)

    def refresh() -> None:
        # Снимок читается один раз за кадр и раздаётся компонентам.
        snap = vm.snapshot()
        player_bar.update_state(snap)
        topbar.update_state(snap)
        for page in music.values():
            page.update_state(snap)
        soundlab.update_state(snap)
        events = vm.drain()
        normal = ""
        cleared = False
        for event in events:
            if event.name == "command_done":
                # Подтверждение команд Sound Lab: ждёт его страница, а не строка статуса.
                soundlab.handle_event(event.name, event.payload)
                continue
            if event.name == "command_error":
                soundlab.handle_event(event.name, event.payload)
                # Ошибка команды из рабочего потока: показывается до
                # подтверждённого успеха или более новой ошибки и не
                # стирается фоновыми событиями.
                errors["error"] = str(event.payload.get("message") or "не удалось выполнить команду")
                continue
            if event.name == "command_ok":
                # View-model присылает успех только тогда, когда он снимает
                # показанную ошибку и не является запоздавшим.
                errors["error"] = ""
                cleared = True
                continue
            track = event.payload.get("track")
            normal = event_label(event.name) + (f" · {track.label}" if track else "")
        if errors["error"]:
            player_bar.show_status(f"Ошибка: {errors['error']}", error=True)
        elif normal:
            errors["normal"] = normal
            player_bar.show_status(normal)
        elif cleared:
            player_bar.show_status(str(errors["normal"]))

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
    pages = QStackedWidget()
    page_index: dict[str, int] = {}
    home = HomePage(vm, guarded, catalog, page_loader, likes=likes)
    wave = WavePage(vm, guarded, catalog, page_loader)
    playlists = PlaylistsPage(vm, guarded, catalog, page_loader, likes=likes)
    search = SearchPage(vm, guarded, catalog, page_loader, open_playlist=lambda ref: open_playlist(ref), likes=likes)
    library = LibraryPage(vm, guarded, catalog, page_loader, likes=likes)
    favorites = FavoritesPage(vm, guarded, catalog, page_loader, likes=likes)
    queue_page = QueuePage(vm, guarded)
    soundlab = soundlab_page(vm, confirm=lambda text: ask_confirm(window, text))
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
        pages.setCurrentIndex(page_index[item.id])
        queue_page.active = item.id == "queue"
        page = music.get(item.id)
        if page is not None:
            page.on_show()

    def open_playlist(ref: Any) -> None:
        sidebar.select("playlists")
        playlists.open_ref(ref)

    def drain_pages() -> None:
        # Результаты фоновых загрузок приходят сюда из очереди загрузчика, не из потоков.
        for result in page_loader.drain():
            if likes.handles(result.key):
                likes.apply(result)
            for page in music.values():
                if page.handles(result.key):
                    page.apply(result)

    # Порядок создания задаёт Tab-порядок: sidebar → страница → player bar.
    sidebar = Sidebar(go)
    for item in SECTIONS:
        if item.id in music:
            widget = music[item.id].widget
        elif item.id == "soundlab":
            widget = soundlab.widget
        else:
            widget = placeholder_page(item)
        page_index[item.id] = pages.addWidget(widget)
    player_bar = PlayerBar(vm, guarded, likes=likes)
    topbar = Topbar(lambda: sidebar.select("settings"), on_search=lambda text: topbar_search(text))
    search.on_query_changed = lambda text: mirror_to_topbar(text)

    def topbar_search(text: str) -> None:
        # Ввод в верхней панели открывает «Поиск» и передаёт текст странице.
        search.set_query(text)
        if text.strip() and current["section"] != "search":
            sidebar.select("search")

    def mirror_to_topbar(text: str) -> None:
        if topbar.search.text() != text:
            topbar.search.setText(text)

    central = QWidget()
    outer = QVBoxLayout(central)
    outer.setContentsMargins(0, 0, 0, 0)
    outer.setSpacing(0)
    body = QHBoxLayout()
    body.setContentsMargins(0, 0, 0, 0)
    body.setSpacing(0)
    body.addWidget(sidebar)
    body.addWidget(pages, 1)
    outer.addWidget(topbar)
    outer.addLayout(body, 1)
    outer.addWidget(player_bar)
    window.setCentralWidget(central)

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
        maximized = window.isMaximized()
        geometry = window.normalGeometry() if maximized else window.geometry()
        state = UiPreferences(
            width=geometry.width(),
            height=geometry.height(),
            x=geometry.x(),
            y=geometry.y(),
            maximized=maximized,
            section=current["section"],
            sidebar_collapsed=prefs.sidebar_collapsed,
        )
        try:
            save_preferences(state)
        except Exception:
            # Закрытию окна это не мешает.
            log.warning("не удалось сохранить состояние окна", exc_info=True)

    # Явный Tab-порядок: sidebar → страница → player bar → настройки в topbar.
    chain: list[QWidget] = [sidebar.buttons[item.id] for item in SECTIONS]
    chain += [home.wave_button]
    chain += [
        player_bar.like_button,
        player_bar.prev_button,
        player_bar.play_button,
        player_bar.next_button,
        player_bar.stop_button,
        player_bar.seek,
        player_bar.volume,
        player_bar.pure,
        player_bar.profile,
        player_bar.output,
        topbar.settings_button,
    ]
    for first, second in zip(chain, chain[1:], strict=False):
        QWidget.setTabOrder(first, second)

    # Раздел из сохранённого состояния: неизвестный или ещё не готовый — главная.
    restored = section(prefs.section)
    sidebar.select(restored.id if restored.ready else HOME)
    apply_sidebar_width(prefs.width)

    def load_outputs() -> None:
        try:
            items = [(item.id, item.label()) for item in vm.player.outputs()]
        except Exception:
            log.debug("список выходов для окна недоступен", exc_info=True)
            items = []
        if items:
            player_bar.set_outputs(items)

    def toggle_from_keyboard() -> None:
        # Space работает как play/pause, пока пользователь не вводит текст и
        # не нажимает кнопку (для кнопки Space означает её нажатие).
        focus = QApplication.focusWidget()
        if isinstance(focus, QLineEdit):
            return
        if isinstance(focus, QComboBox):
            return
        if isinstance(focus, QAbstractButton):
            focus.click()
            return
        guarded("Пауза", vm.toggle)

    def focus_search() -> None:
        # Ctrl+F открывает «Поиск» и ставит фокус в поле страницы.
        sidebar.select("search")
        search.focus()

    space = QShortcut(QKeySequence(Qt.Key.Key_Space), window)
    space.setContext(Qt.ShortcutContext.WindowShortcut)
    space.activated.connect(toggle_from_keyboard)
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
            player_bar.show_status(text, error=True)
        shown_error["text"] = text

    likes.on_change(show_like_error)
    likes.start()
    refresh()
    # Для тестов: один кадр обновления без запуска таймера.
    window._refresh = refresh  # type: ignore[attr-defined]
    window._status = player_bar.status  # type: ignore[attr-defined]
    window._viewmodel = vm  # type: ignore[attr-defined]
    window._catalog = catalog  # type: ignore[attr-defined]
    window._likes = likes  # type: ignore[attr-defined]
    window._loader = page_loader  # type: ignore[attr-defined]
    window._music_pages = music  # type: ignore[attr-defined]
    window._soundlab = soundlab  # type: ignore[attr-defined]
    window._drain_pages = drain_pages  # type: ignore[attr-defined]
    window._sidebar = sidebar  # type: ignore[attr-defined]
    window._pages = pages  # type: ignore[attr-defined]
    window._nav_buttons = sidebar.buttons  # type: ignore[attr-defined]
    window._topbar = topbar  # type: ignore[attr-defined]
    window._player_bar = player_bar  # type: ignore[attr-defined]
    window._save_state = save_window_state if persist else (lambda: None)  # type: ignore[attr-defined]
    window._toggle_from_keyboard = toggle_from_keyboard  # type: ignore[attr-defined]
    return window


def run_window(player: Any, catalog: CatalogGateway | None = None) -> int:
    """Показать окно и блокироваться до закрытия."""
    import signal

    available, reason = is_available()
    if not available:
        raise UiUnavailable(reason)

    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName(TITLE)
    viewmodel = PlayerViewModel(player)
    viewmodel.start_polling()
    try:
        prefs = load_preferences()
    except Exception:
        log.warning("не удалось прочитать состояние окна", exc_info=True)
        prefs = UiPreferences()
    window = _build_window(viewmodel, prefs, catalog=catalog)
    window.show()
    # app.quit() (SIGTERM, выход из сессии) не закрывает окна и не шлёт
    # closeEvent: состояние окна сохраняется отдельно.
    app.aboutToQuit.connect(window._save_state)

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
        for signum, handler in previous.items():
            try:
                signal.signal(signum, handler)
            except (ValueError, OSError):
                pass
        viewmodel.close()
