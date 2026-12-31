"""Полка поверх модели треков. Qt рисует и запрашивает обложки только видимых карточек."""

from PySide6.QtCore import Qt, QSize, QRect
from PySide6.QtGui import QPainter, QColor, QPen, QPixmap
from PySide6.QtWidgets import QListView, QStyledItemDelegate, QStyle, QAbstractItemView
from ..theme import DEEP_SPACE as t
from ..data.covers import cover_url_for
from .cover import COVER_SIZE_LARGE, placeholder_pixmap, render_cover
from .plate import gradient, mono
from .track_table import TRACK_ROLE
from .vinyl import platter


class _Sleeve(QStyledItemDelegate):
    def __init__(self, view):
        super().__init__(view)
        self.view = view
        self.disc = platter(122, view.devicePixelRatioF())
        self.art: dict[str, tuple[int, QPixmap]] = {}

    def sizeHint(self, option, index):
        return self.view.gridSize()

    def paint(self, p: QPainter, option, index):
        track = index.data(TRACK_ROLE)
        if not track:
            return
        row = index.row()
        group = self.view.groups.get(row, (track,))
        active = option.state & (
            QStyle.StateFlag.State_MouseOver | QStyle.StateFlag.State_Selected | QStyle.StateFlag.State_HasFocus
        )
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = option.rect.adjusted(5, 3, -5, -8)
        p.setPen(QPen(QColor(t.mint if active else t.steel), 1))
        p.setBrush(gradient(r.top(), r.height(), t.black, t.hover if active else "#141416"))
        p.drawRoundedRect(r, 4, 4)
        side = min(r.width()-38, r.height()-54) if self.view.records else r.height()-54
        source = None
        url = cover_url_for(track.cover_url, COVER_SIZE_LARGE)
        if self.view.covers and url:
            source = self.view.covers.peek(url)
            if not source:
                self.view.covers.request(url)
        if self.view.records:
            p.drawPixmap(r.right() - side - 4, r.top() + 3, side, side, self.disc)
            p.setBrush(QColor(t.mint))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(r.right() - side // 2 - 22, r.top() + side // 2 - 16, 36, 36)
            p.fillRect(r.left() - 5, r.bottom() + 2, r.width() + 10, 9, gradient(r.bottom() + 2, 9, "#907f69","#403229","#231c16","#0b0908"))
        width = side if self.view.records else r.width() - 6
        size = max(side, width)
        if source is not None and url:
            key = f"{url}/{size}"
            if key not in self.art or self.art[key][0] != source.cacheKey():
                if len(self.art) >= 80:
                    del self.art[next(iter(self.art))]
                self.art[key] = (source.cacheKey(), render_cover(source, size, 2))
            art = self.art[key][1]
        else:
            art = placeholder_pixmap(size, 2, track.key)
        p.save()
        p.setClipRect(r.left() + 3, r.top() + 3, width, side)
        p.drawPixmap(r.left() + 3, r.top() + 3 - (size - side) // 2, size, size, art)
        if not self.view.records:
            p.setFont(mono(11))
            tag = QRect(r.right() - 57, r.top() + side - 21, 48, 19)
            p.fillRect(tag, QColor(0, 0, 0, 192))
            p.setPen(QColor(t.ivory))
            p.drawText(tag, Qt.AlignmentFlag.AlignCenter, track.duration_text)
        p.restore()
        title, sub = track.title, track.artists_line
        if self.view.records:
            title = track.artists_line if self.view.artist else track.album or track.title
            if self.view.genre:
                title = track.genre or "Без жанра"
            sub = f"Треков: {len(group)}" if self.view.artist or self.view.genre else track.artists_line
        for i, text in enumerate([title, sub]):
            font = option.font
            font.setPixelSize(13 if not i else 12)
            font.setBold(i == 0)
            p.setFont(font)
            p.setPen(QColor(t.mint if active and not i else t.ivory if not i else t.muted))
            p.drawText(
                QRect(r.left() + 9, r.bottom() - 45 + i * 20, r.width() - 16, 21),
                Qt.AlignmentFlag.AlignVCenter,
                p.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, r.width() - 17),
            )
        p.restore()


class Shelf(QListView):
    def __init__(self, table, records=False):
        super().__init__()
        self.records = records
        self.table = table
        self.covers = None
        self.artist = False
        self.genre = False
        self.groups: dict[int, tuple] = {}
        self.setAccessibleName("Полка пластинок" if records else "Недавно слушали")
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setMovement(QListView.Movement.Static)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setWrapping(records)
        self.setUniformItemSizes(True)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setMouseTracking(True)
        self.setStyleSheet("QListView {border:none; background:transparent;}")
        self.setGridSize(QSize(178, 191 if records else 166))
        self.setModel(table.model())
        self.setItemDelegate(_Sleeve(self))
        self.activated.connect(self._play)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Двойной щелчок или Enter — воспроизвести")
        if not records:
            self.setMinimumHeight(189)
            self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            self.customContextMenuRequested.connect(self._menu)

    def _menu(self, pos):
        index = self.indexAt(pos)
        if index.isValid():
            menu = self.table.build_menu(index.row())
            menu.exec(self.viewport().mapToGlobal(pos))
            menu.deleteLater()

    def set_covers(self, service):
        self.covers = service
        if service:
            service.ready.connect(self._ready)

    def _ready(self, url):
        self.viewport().update()

    def regroup(self, artist=False, genre=False):
        self.artist = artist
        self.genre = genre
        groups: dict[tuple, int] = {}
        self.groups.clear()
        for row, track in enumerate(self.table.displayed_tracks()):
            key = track.artists if artist else (track.artists, track.album or track.key)
            if genre:
                key = ((track.genre or "").casefold(),)
            self.setRowHidden(row, key in groups)
            first = groups.setdefault(key, row)
            self.groups[first] = self.groups.get(first, ()) + (track,)
        self.viewport().update()

    def _play(self, index):
        if self.records:
            group = self.groups.get(index.row(), ())
            if group:
                self.table.play_group(group)
        else:
            self.table.play_row(index.row())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        width = self.viewport().width()
        # Qt резервирует ширину под полосу прокрутки при переносе ряда.
        if self.records:
            # Запас с обеих сторон предотвращает прыжки числа обложек при появлении полосы.
            width = self.width() - 2 * (self.verticalScrollBar().sizeHint().width() + 2)
        cols = max(1, width // 177)
        if self.records and cols > 6:
            cols = max(6, width // 203)
        elif not self.records:
            cols = min(cols, 7)
        cell = max(166 if self.records else 146, width // cols)
        self.setGridSize(QSize(cell, min(246, cell+18) if self.records else max(166, min(cell+32, self.viewport().height()-2))))

    def wheelEvent(self, e):
        if self.records or not e.angleDelta().y():
            super().wheelEvent(e)
        else:
            bar = self.horizontalScrollBar()
            bar.setValue(bar.value() - e.angleDelta().y())
