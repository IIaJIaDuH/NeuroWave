"""Полка поверх модели треков. Qt рисует и запрашивает обложки только видимых карточек."""

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QAbstractItemView, QListView, QStyle, QStyledItemDelegate

from ..data.covers import cover_url_for
from ..theme import DEEP_SPACE as t
from ..timefmt import mmss
from . import skin
from .cover import COVER_SIZE_LARGE, placeholder_pixmap, render_cover
from .icons import icon
from .keys import lit_frame
from .plate import chassis
from .track_table import TRACK_ROLE


class _Sleeve(QStyledItemDelegate):
    def __init__(self, view):
        super().__init__(view)
        self.view = view
        self.art: dict[str, tuple[int, QPixmap]] = {}

    def sizeHint(self, option, index):
        return self.view.gridSize()

    def _art(self, track, size: int):
        """Готовая обложка нужного размера; размеры не копятся сверх восьмидесяти."""
        url = cover_url_for(track.cover_url, COVER_SIZE_LARGE)
        source = None
        if self.view.covers and url:
            source = self.view.covers.peek(url)
            if not source:
                self.view.covers.request(url)
        if source is None or not url:
            return placeholder_pixmap(size, 2, track.key)
        key = f"{url}/{size}"
        if key not in self.art or self.art[key][0] != source.cacheKey():
            if len(self.art) >= 80:
                del self.art[next(iter(self.art))]
            self.art[key] = (source.cacheKey(), render_cover(source, size, 2))
        return self.art[key][1]

    def paint(self, p: QPainter, option, index):
        track = index.data(TRACK_ROLE)
        if not track:
            return
        active = bool(
            option.state
            & (QStyle.StateFlag.State_MouseOver | QStyle.StateFlag.State_Selected | QStyle.StateFlag.State_HasFocus)
        )
        p.save()
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        if self.view.records:
            self._record(p, QRectF(option.rect), index.row(), track, active)
        else:
            self._card(p, QRectF(option.rect).adjusted(5, 2, -5, -3), track, active)
        p.restore()

    def _line(self, p: QPainter, box: QRectF, text: str, px: int, color: str) -> None:
        p.setFont(skin.face(px))
        p.setPen(QColor(color))
        p.drawText(box, Qt.AlignmentFlag.AlignVCenter, p.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, int(box.width())))

    def _card(self, p: QPainter, r: QRectF, track, active: bool) -> None:
        """Недавний трек: широкая обложка, две строки, время и сердце."""
        p.setPen(QPen(QColor("#46433b"), 1))
        p.setBrush(QColor(13, 14, 13, 235))
        p.drawRoundedRect(r, 6, 6)
        foot = 57.0
        art = QRectF(r.left() + 2, r.top() + 2, r.width() - 4, r.height() - foot)
        side = int(max(art.width(), art.height()))
        p.save()
        p.setClipRect(art)
        p.drawPixmap(QRectF(art.left(), art.center().y() - side / 2, side, side), self._art(track, side), QRectF())
        shade = QLinearGradient(art.topLeft(), art.bottomLeft())
        shade.setColorAt(0.6, QColor(0, 0, 0, 0))
        shade.setColorAt(1, QColor(0, 0, 0, 120))
        p.fillRect(art, shade)
        p.restore()
        x, w, y = r.left() + 9, r.width() - 18, art.bottom()
        self._line(p, QRectF(x, y + 3, w, 19), track.title, 15, t.mint if active else t.ivory)
        self._line(p, QRectF(x, y + 20, w, 17), track.artists_line, 13, t.muted)
        self._line(p, QRectF(x, y + 36, w - 24, 17), track.duration_text, 13, t.muted)
        liked = self.view.table.is_liked(track)
        if liked is not None:
            icon("heart-fill" if liked else "heart", t.mint if liked else "#6f6d66", 14).paint(
                p, round(r.right() - 24), round(y + 38), 14, 14
            )
        if active:
            lit_frame(p, r, 6, 0.8)

    def _record(self, p: QPainter, cell: QRectF, row: int, track, active: bool) -> None:
        """Конверт с выглядывающей пластинкой стоит на деревянной полке, под ним табличка."""
        group = self.view.groups.get(row, (track,))
        board, plate_h = 13.0, 56.0
        r = cell.adjusted(7, 5, -5, -board)
        side = min(r.width() - 48, r.height() - plate_h + 2)
        sleeve = QRectF(r.left(), r.bottom() - plate_h - side + 2, side, side)
        # пластинка
        disc = QRectF(0, 0, side * 0.94, side * 0.94)
        disc.moveCenter(QPointF(min(sleeve.right() + side * 0.02, r.right() - side * 0.47), sleeve.center().y()))
        p.save()
        p.setClipRect(QRectF(sleeve.right() - 1, r.top() - 4, cell.right() - sleeve.right(), r.height()))
        vinyl = skin.sprite("platter")
        # Из спрайта стола берётся сам диск: без опорного круга и сияния.
        k = 243 / 319
        cx, cy = vinyl.width() / 2, vinyl.height() / 2
        source = QRectF(cx - cx * k, cy - cy * k, 2 * cx * k, 2 * cy * k)
        clip = QPainterPath()
        clip.addEllipse(disc)
        p.setClipPath(clip, Qt.ClipOperation.IntersectClip)
        p.drawPixmap(disc, vinyl, source)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(t.mint if active else ("#a8c62a", "#8d8a7e", "#7a5cc0", "#b9862f")[sum(map(ord, track.key)) % 4]))
        p.drawEllipse(disc.center(), side * 0.17, side * 0.17)
        p.setBrush(QColor("#0a0a0a"))
        p.drawEllipse(disc.center(), 2.4, 2.4)
        p.restore()
        # конверт
        shadow = QLinearGradient(sleeve.right(), 0, sleeve.right() + 9, 0)
        shadow.setColorAt(0, QColor(0, 0, 0, 190))
        shadow.setColorAt(1, QColor(0, 0, 0, 0))
        p.fillRect(QRectF(sleeve.right(), sleeve.top(), 9, side), shadow)
        px = max(1, int(side))
        p.drawPixmap(sleeve, self._art(track, px), QRectF())
        strip = QRectF(sleeve.left(), sleeve.bottom() - 17, side, 17)
        p.fillRect(strip, QColor(8, 9, 8, 214))
        genre = (track.genre or "").strip().upper()
        tag = genre or "ПЛАСТИНКА"
        if self.view.genre:
            tag = "ПОДБОРКА"
        elif self.view.artist:
            tag = "ИСПОЛНИТЕЛЬ"
        self._line(p, strip.adjusted(6, 0, -6, 0), tag, 12, "#d8d6cb")
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(255, 255, 255, 34), 1))
        p.drawRect(sleeve.adjusted(0.5, 0.5, -0.5, -0.5))
        # табличка
        plate = QRectF(r.left() - 3, r.bottom() - plate_h + 2, r.width() + 2, plate_h - 2)
        chassis(p, plate, False)
        first, second = track.artists_line, track.album or track.title
        if self.view.artist:
            second = f"Альбомов: {len({item.album for item in group})}"
        elif self.view.genre:
            first, second = track.genre or "Без жанра", track.artists_line
        self._line(p, plate.adjusted(13, 3, -13, -34), first, 14, t.mint if active else t.ivory)
        self._line(p, plate.adjusted(13, 19, -13, -18), second, 14, t.mint if active else t.ivory)
        minutes = sum(item.duration_ms or 0 for item in group)
        length = f"  •  {mmss(minutes)}" if minutes else ""
        self._line(p, plate.adjusted(13, 35, -13, -3), f"ТРЕКОВ {len(group)}{length}", 12, t.muted)
        if active:
            lit_frame(p, QRectF(sleeve.left() - 1, sleeve.top() - 1, side + 2, side + 2), 3, 0.9)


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
            self.setMinimumHeight(150)
            self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            # Листают стрелки в заголовке и колесо: полоса спорила бы с карточками.
            self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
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

    def paintEvent(self, event):
        """Доски идут на всю ширину шкафа, в том числе под пустыми местами и рядами."""
        if self.records:
            step = self.gridSize().height()
            with QPainter(self.viewport()) as p:
                wood = skin.sprite("wood")
                y = step - self.verticalOffset() % step - 13
                while y < self.viewport().height():
                    p.drawTiledPixmap(QRectF(0, y, self.viewport().width(), 18), wood)
                    y += step
        super().paintEvent(event)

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
        self.setGridSize(QSize(cell, min(262, cell + 44) if self.records else max(148, min(cell + 30, self.viewport().height() - 2))))

    def wheelEvent(self, e):
        if self.records or not e.angleDelta().y():
            super().wheelEvent(e)
        else:
            bar = self.horizontalScrollBar()
            bar.setValue(bar.value() - e.angleDelta().y())
