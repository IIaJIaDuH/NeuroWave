"""Очередь: прошлые, текущий и следующие; играть, удалить, выше, ниже, очистить (UI-02 C2).

Страница читает только снимок ``vm.queue_view()`` (память, без IO). Каждая
операция над позицией уходит с ключом трека (``expected_key``): если очередь
успела измениться, ядро отклонит операцию, а ошибка появится в статусной строке.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QRect, QSize, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QContextMenuEvent, QKeySequence, QPainter, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QMenu,
    QMessageBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QVBoxLayout,
    QWidget,
)

from neurowave.domain import Track

from ..components.cover import COVER_SIZE_SMALL, placeholder_pixmap, render_cover
from ..components.page_status import StatefulArea
from ..components.plate import Plate, counter
from ..components.vinyl import Vinyl
from ..components.elided import ElidedLabel
from ..timefmt import mmss
from ..data.covers import cover_url_for
from ..data.loader import LoadResult
from ..data.page_state import PageState, PageStatus
from ..theme import DEEP_SPACE
from ..viewmodel import PlayerViewModel, UiState
from .common import Guarded

EMPTY_MESSAGE = "Очередь пуста. Включите трек из поиска, медиатеки или плейлиста"
ERROR_MESSAGE = "Не удалось получить очередь"
UNSUPPORTED_MESSAGE = "Очередь недоступна в этом режиме"
WAVE_NOTE = "Играет волна: следующие треки добавляет сервис"
CURRENT_HINT = "Текущий трек удалить нельзя"
NOTHING_SELECTED = "Выберите трек в очереди"
NO_UPCOMING = "После текущего трека ничего нет"
POSITION_ROLE = Qt.ItemDataRole.UserRole
TRACK_ROLE = Qt.ItemDataRole.UserRole + 1
CURRENT_ROLE = Qt.ItemDataRole.UserRole + 2


class _QueueDelegate(QStyledItemDelegate):
    def sizeHint(self, option, index):  # noqa: N802
        return QSize(super().sizeHint(option, index).width(), 58)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:
        track = index.data(TRACK_ROLE)
        if not isinstance(track, Track):
            super().paint(painter, option, index)
            return
        current = bool(index.data(CURRENT_ROLE))
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        opt.text = ""
        if current:
            opt.backgroundBrush = QBrush(QColor(DEEP_SPACE.hover))
        opt.widget.style().drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, opt.widget)
        painter.save()
        r = option.rect
        covers = getattr(opt.widget.window(), "_covers", None)
        url = cover_url_for(track.cover_url, COVER_SIZE_SMALL)
        source = covers.peek(url) if covers is not None and url else None
        art = render_cover(source, 40, 2) if source is not None else placeholder_pixmap(40, 2, track.key)
        painter.drawPixmap(r.left() + 8, r.center().y() - 20, art)
        x = r.left() + 60
        width = max(0, r.width() - 140)
        font = painter.font()
        font.setPixelSize(16)
        painter.setFont(font)
        foreground = index.data(Qt.ItemDataRole.ForegroundRole)
        color = foreground.color() if isinstance(foreground, QBrush) else QColor(DEEP_SPACE.ivory)
        painter.setPen(QColor(DEEP_SPACE.mint) if current else color)
        painter.drawText(
            QRect(x, r.top() + 9, width, 21),
            Qt.AlignmentFlag.AlignVCenter,
            painter.fontMetrics().elidedText(track.title, Qt.TextElideMode.ElideRight, width),
        )
        font.setPixelSize(13)
        painter.setFont(font)
        painter.setPen(QColor(DEEP_SPACE.muted))
        painter.drawText(
            QRect(x, r.top() + 30, width, 18),
            Qt.AlignmentFlag.AlignVCenter,
            painter.fontMetrics().elidedText(track.artists_line, Qt.TextElideMode.ElideRight, width),
        )
        painter.drawText(
            QRect(r.right() - 70, r.top(), 55, r.height()),
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            track.duration_text,
        )
        painter.restore()


class QueueList(QListWidget):
    """Вид не переставляет данные сам, порядок подтверждает плеер."""

    moved = Signal(int, int, str)

    def event(self, event: QEvent) -> bool:
        # Клавиша меню: открыть у выбранной строки, а не у середины списка.
        if isinstance(event, QContextMenuEvent) and event.reason() == QContextMenuEvent.Reason.Keyboard:
            item = self.currentItem()
            if item is not None and not item.isHidden():
                self.scrollToItem(item)
                self.customContextMenuRequested.emit(self.visualItemRect(item).center())
                return True
        return super().event(event)

    def startDrag(self, actions):
        item = self.currentItem()
        if item:
            self._drag = (self.row(item), item.data(TRACK_ROLE).key)
            super().startDrag(actions)

    def dropEvent(self, event):
        if event.source() is self and hasattr(self, "_drag"):
            row, key = self._drag
            target = self.indexAt(event.position().toPoint()).row()
            if target < 0:
                target = self.count() - 1
            if row != target:
                self.moved.emit(row, target, key)
        event.ignore()


class QueuePage:
    def __init__(self, vm: PlayerViewModel, guarded: Guarded) -> None:
        self._vm = vm
        self._guarded = guarded
        self.active = False
        self._items: tuple[Track, ...] = ()
        self._position = -1
        self._signature: tuple[tuple[str, ...], int] | None = None
        self._wave_active = False

        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(5, 4, 5, 3)
        layout.setSpacing(2)
        # Управление очередью стоит рядом с играющим треком: место уходит списку.
        frame = QWidget()
        frame.setObjectName("Transparent")
        top = QHBoxLayout(frame)
        top.setContentsMargins(14, 6, 14, 6)
        top.setSpacing(8)
        self.count = counter()
        top.addWidget(self.count)
        top.addStretch()
        layout.addWidget(frame)
        self.deck = Plate()
        current = QHBoxLayout(self.deck)
        current.setContentsMargins(30, 11, 26, 11)
        current.setSpacing(18)
        self.vinyl = Vinyl(88)
        current.addWidget(self.vinyl)
        info = QVBoxLayout()
        legend = QLabel("СЕЙЧАС ИГРАЕТ")
        legend.setObjectName("Legend")
        info.addWidget(legend)
        self.current = ElidedLabel()
        self.current.setTextFormat(Qt.TextFormat.PlainText)
        self.current.setStyleSheet("font-size: 22px; font-weight: bold;")
        info.addWidget(self.current)
        current.addLayout(info, 1)
        layout.addWidget(self.deck)
        self.deck.hide()
        self.next_only = QPushButton("Далее")
        self.next_only.setCheckable(True)
        self.next_only.setChecked(True)
        self.next_only.clicked.connect(self._filter)
        top.addWidget(self.next_only)
        self.wave_note = QLabel(WAVE_NOTE)
        self.wave_note.setObjectName("Muted")
        self.wave_note.setVisible(False)
        case = Plate()
        shelf = QVBoxLayout(case)
        shelf.setContentsMargins(17, 13, 17, 15)
        shelf.addWidget(self.wave_note, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(case, 1)

        self.list = QueueList()
        self.list.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.list.moved.connect(lambda row, target, key: guarded("Переставить", lambda: vm.move(row, target, key)))
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._menu)
        self.list.setObjectName("QueueList")
        self.list.setAccessibleName("Очередь воспроизведения")
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.list.setUniformItemSizes(True)
        self.list.setItemDelegate(_QueueDelegate(self.list))
        self.list.itemSelectionChanged.connect(self._sync_buttons)
        self.list.itemDoubleClicked.connect(lambda item: self._play(self._slot(self.list.row(item))))
        # Enter играет трек через components/keyboard.py (подключается в app.py).
        for keys, run in (
            ("Delete", self._remove_selected),
            ("Alt+Up", lambda: self._shift(self._slot(self._selected_row()), -1)),
            ("Alt+Down", lambda: self._shift(self._slot(self._selected_row()), 1)),
        ):
            shortcut = QShortcut(QKeySequence(keys), self.list)
            shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
            shortcut.setAutoRepeat(False)
            shortcut.activated.connect(run)
        from PySide6.QtWidgets import QSizePolicy

        self.area = StatefulArea(self.list)
        self.area.setMinimumHeight(116)
        self.area.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
        shelf.addWidget(self.area, 1)

        self.play_button = QPushButton("Играть")
        self.play_button.setObjectName("PrimaryButton")
        self.remove_button = QPushButton("Удалить")
        self.up_button = QPushButton("Выше")
        self.down_button = QPushButton("Ниже")
        self.clear_button = QPushButton("Очистить следующие")
        self.play_button.clicked.connect(lambda: self._play(self._slot(self._selected_row())))
        self.remove_button.clicked.connect(self._remove_selected)
        self.up_button.clicked.connect(lambda: self._shift(self._slot(self._selected_row()), -1))
        self.down_button.clicked.connect(lambda: self._shift(self._slot(self._selected_row()), 1))
        self.clear_button.clicked.connect(self._clear_upcoming)
        for button in (self.play_button, self.remove_button, self.up_button, self.down_button):
            button.setParent(body)
            button.hide()
        top.addWidget(self.clear_button)
        self.widget = body
        self.area.show_state(PageState(status=PageStatus.EMPTY, message=EMPTY_MESSAGE))
        self._sync_buttons()

    # --- окно -----------------------------------------------------------
    def _menu(self, pos):
        row = self.list.indexAt(pos).row()
        if row < 0:
            return
        self.list.setCurrentRow(row)
        # Пока меню открыто, трек и выделение могут смениться: действуем по строке, на которой его открыли.
        slot = self._slot(row)
        menu = QMenu(self.list)
        for button, run in (
            (self.play_button, lambda: self._play(slot)),
            (self.up_button, lambda: self._shift(slot, -1)),
            (self.down_button, lambda: self._shift(slot, 1)),
            (self.remove_button, lambda: self._remove(slot)),
        ):
            action = menu.addAction(button.text())
            action.setEnabled(button.isEnabled())
            action.triggered.connect(lambda _checked=False, run=run: run())
        menu.exec(self.list.viewport().mapToGlobal(pos))
        menu.deleteLater()

    def _filter(self):
        only = self.next_only.isChecked()
        for i in range(self.list.count()):
            self.list.setRowHidden(i, only and i <= self._position)
        self.next_only.setText("Показать всю очередь" if only else "Только следующие")
        if only and self.list.currentRow() <= self._position:
            self.list.setCurrentRow(self._position + 1 if self._position + 1 < self.list.count() else -1)

    def on_show(self) -> None:
        self.render()

    def handles(self, key: str) -> bool:
        return False

    def apply(self, result: LoadResult) -> None:
        return None

    def update_state(self, snap: UiState) -> None:
        # Страница не открыта — снимок очереди не запрашивается.
        if self.active:
            prefs = getattr(self.widget.window(), "_prefs", None)
            self.vinyl.drive(
                snap.is_playing,
                getattr(prefs, "franky_reduced", False) or getattr(self._vm, "franky_reduced_motion", False),
            )
            self.render()

    # --- снимок ---------------------------------------------------------
    def render(self) -> None:
        try:
            view = self._vm.queue_view()
        except (AttributeError, NotImplementedError):
            self._fail(PageState.unsupported(UNSUPPORTED_MESSAGE))
            return
        except Exception:
            self._fail(PageState(status=PageStatus.ERROR, message=ERROR_MESSAGE, retryable=False))
            return
        self._wave_active = bool(view.wave_active)
        self.wave_note.setVisible(self._wave_active)
        signature = (tuple(track.key for track in view.items), view.position)
        if signature == self._signature:
            return  # очередь не менялась: выделение и прокрутка не сбиваются
        self._signature = signature
        selected = self._selected_row()
        selected_key = self._items[selected].key if 0 <= selected < len(self._items) else None
        self._items = view.items
        self._position = view.position
        self._fill(selected, selected_key)

    def _fail(self, state: PageState[Track]) -> None:
        self._signature = None
        self._items = ()
        self._position = -1
        self.list.clear()
        self.deck.hide()
        self.count.clear()
        self.area.show_state(state)
        self._sync_buttons()

    def _fill(self, selected: int, selected_key: str | None) -> None:
        self.list.blockSignals(True)
        self.list.clear()
        muted = QBrush(QColor(DEEP_SPACE.muted))
        mint = QBrush(QColor(DEEP_SPACE.mint))
        for index, track in enumerate(self._items):
            marker = "▶" if index == self._position else " "
            text = f"{marker} {index + 1}.  {track.artists_line} — {track.title}   {track.duration_text}"
            item = QListWidgetItem(text)
            item.setData(POSITION_ROLE, index)
            item.setData(TRACK_ROLE, track)
            item.setData(CURRENT_ROLE, index == self._position)
            tip = text if track.available else f"{text}\nТрек недоступен у сервиса"
            item.setToolTip(tip)
            if index == self._position:
                font = item.font()
                font.setBold(True)
                item.setFont(font)
                item.setForeground(mint)
            elif index < self._position:
                item.setForeground(muted)
            self.list.addItem(item)
        restored = self._restore_row(selected, selected_key)
        if restored is not None:
            self.list.setCurrentRow(restored)
        self._filter()
        self.list.blockSignals(False)
        now = self._items[self._position] if 0 <= self._position < len(self._items) else None
        self.deck.setVisible(now is not None)
        self.vinyl.show_track(now)
        self.current.set_full_text(f"{now.title}  ·  {now.artists_line}" if now else "")
        total = (
            mmss(sum(item.duration_ms or 0 for item in self._items))
            if all(item.duration_ms for item in self._items)
            else "—"
        )
        self.count.setText(f"ТРЕКОВ  {len(self._items)}   /   {total}")
        if not self._items:
            self.area.show_state(PageState(status=PageStatus.EMPTY, message=EMPTY_MESSAGE))
        else:
            self.area.show_state(PageState.ready(self._items))
        self._sync_buttons()

    def _restore_row(self, old_row: int, key: str | None) -> int | None:
        """Выделение следует за треком по ключу; при дубликатах берётся ближайший."""
        if key is None:
            return None
        rows = [index for index, track in enumerate(self._items) if track.key == key]
        if not rows:
            return None
        return min(rows, key=lambda index: abs(index - old_row))

    # --- кнопки ---------------------------------------------------------
    def _selected_row(self) -> int:
        selected = self.list.selectedItems()
        return self.list.row(selected[0]) if selected else -1

    def _sync_buttons(self) -> None:
        row = self._selected_row()
        has = 0 <= row < len(self._items)
        is_current = has and row == self._position
        has_upcoming = self._position + 1 < len(self._items)
        self._enable(self.play_button, has, NOTHING_SELECTED)
        self._enable(self.remove_button, has and not is_current, CURRENT_HINT if is_current else NOTHING_SELECTED)
        self._enable(self.up_button, has and row > 0, NOTHING_SELECTED if not has else "Это первый трек")
        self._enable(
            self.down_button, has and row < len(self._items) - 1, NOTHING_SELECTED if not has else "Это последний трек"
        )
        self._enable(self.clear_button, has_upcoming, NO_UPCOMING)

    @staticmethod
    def _enable(button: QPushButton, enabled: bool, reason: str) -> None:
        button.setEnabled(enabled)
        button.setToolTip("" if enabled else reason)

    def _slot(self, row: int) -> tuple[int, str] | None:
        if not 0 <= row < len(self._items):
            return None
        return row, self._items[row].key

    def _play(self, slot: tuple[int, str] | None) -> None:
        if slot is not None:
            position, key = slot
            self._guarded("Играть", lambda: self._vm.play_at(position, key))

    def _remove_selected(self) -> None:
        if self.remove_button.isEnabled():  # текущий трек и пустой выбор не удаляются
            self._remove(self._slot(self._selected_row()))

    def _remove(self, slot: tuple[int, str] | None) -> None:
        if slot is not None:
            position, key = slot
            self._guarded("Удалить", lambda: self._vm.remove_at(position, key))

    def _shift(self, slot: tuple[int, str] | None, delta: int) -> None:
        if slot is None:
            return
        position, key = slot
        target = position + delta
        if not 0 <= target < len(self._items):
            return
        self._guarded("Переставить", lambda: self._vm.move(position, target, key))

    def _clear_upcoming(self) -> None:
        if (
            QMessageBox.question(
                self.widget,
                "Очередь",
                "Убрать все треки после текущего?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            == QMessageBox.StandardButton.Yes
        ):
            self._guarded("Очистить следующие", self._vm.clear_upcoming)
