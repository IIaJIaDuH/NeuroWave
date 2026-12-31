"""Левая колонка: логотип, разделы и табличка состояния."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QLinearGradient, QPainter, QPaintEvent, QPen, QPixmap, QResizeEvent
from PySide6.QtWidgets import QButtonGroup, QLabel, QPushButton, QVBoxLayout, QWidget

from ..navigation import SECTIONS
from ..theme import DEEP_SPACE
from ..viewmodel import UiState
from . import skin
from .badge import face_icon
from .icons import icon
from .keys import lit_frame
from .plate import cached, chassis, lamp, screen

EXPANDED_WIDTH = 224
COLLAPSED_WIDTH = 64
ICON_SIZE = 21
PORTRAIT_SIZE = 24
_PENDING_COLOR = "#858C89"
_LAB_TITLE = "ЛАБОРАТОРИЯ"
_NAV_ICONS = {"favorites": "heart"}
_FRANKY_PORTRAIT = Path(__file__).parents[2] / "franky" / "art" / "Franky_v2.png"


def _portrait() -> QIcon:
    source = QPixmap(str(_FRANKY_PORTRAIT))
    if source.isNull():
        return icon("headphones", DEEP_SPACE.muted, PORTRAIT_SIZE)
    face = source.copy(320, 120, 740, 740)
    result = QIcon()
    for density in (1, 2, 3):
        side = PORTRAIT_SIZE * density
        circle = QPixmap(side, side)
        circle.fill(Qt.GlobalColor.transparent)
        thumbnail = face.scaled(
            side, side, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation
        )
        painter = QPainter(circle)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(Qt.GlobalColor.white)
        painter.drawEllipse(QRectF(0, 0, side, side))
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
        painter.drawPixmap(0, 0, thumbnail)
        painter.end()
        circle.setDevicePixelRatio(density)
        result.addPixmap(circle)
    return result


class _NavigationButton(QPushButton):
    def paintEvent(self, event: QPaintEvent) -> None:
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            w, h = self.width(), self.height()
            title, selected = self.text(), self.isChecked()
            box = QRectF(4, 2, w - 8, h - 4)
            if selected:
                wash = QLinearGradient(0, 0, w, 0)
                for at, color in ((0, "#8fae0c"), (0.10, "#526708"), (0.5, "#2b3608"), (1, "#3a490a")):
                    wash.setColorAt(at, QColor(color))
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(wash)
                p.drawRoundedRect(box, 5, 5)
                p.setOpacity(0.35)
                p.drawTiledPixmap(box.toRect(), skin.sprite("wear"))
                p.setOpacity(1)
                lit_frame(p, box, 5, 0.75)
                p.fillRect(QRectF(0, 5, 3, h - 10), QColor(DEEP_SPACE.mint))
                if title:
                    lamp(p, w - 14, h / 2, 13)
            elif self.underMouse() or self.isDown() or self.hasFocus():
                p.setPen(QPen(QColor("#8aa81f" if self.hasFocus() else "#3f4423"), 1))
                p.setBrush(QColor("#191c10"))
                p.drawRoundedRect(box, 5, 5)
            if selected and self.hasFocus():
                p.setPen(QPen(QColor(DEEP_SPACE.ivory), 1))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(box.adjusted(2, 2, -2, -2), 4, 4)
            size = self.iconSize().width()
            left = 19 + (PORTRAIT_SIZE - size) // 2 if title else (w - size) // 2
            self.icon().paint(p, QRect(left, (h - size) // 2, size, size))
            if title:
                p.setPen(QColor(DEEP_SPACE.mint if selected else DEEP_SPACE.ivory))
                p.setFont(skin.face(16))
                p.drawText(QRect(57, 0, w - 78, h), Qt.AlignmentFlag.AlignVCenter, title)
        finally:
            p.end()


class _Logo(QWidget):
    """Знак плеера и название на отдельной табличке."""

    HEIGHT = 92

    def __init__(self) -> None:
        super().__init__()
        self.setFixedHeight(self.HEIGHT)
        self.setAccessibleName("NeuroWave")

    def paintEvent(self, event: QPaintEvent) -> None:
        with QPainter(self) as p:
            p.drawPixmap(0, 0, cached(self, "logo", self._draw))

    def _draw(self, p: QPainter) -> None:
        w, h = self.width(), self.height()
        chassis(p, QRectF(0, 0, w, h), w > 100)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if w <= 100:
            face_icon().paint(p, (w - 42) // 2, (h - 42) // 2, 42, 42)
            return
        box = QRectF(24, 20, 50, 50)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#0a0d04"))
        p.drawRoundedRect(box, 8, 8)
        lit_frame(p, box, 8, 0.8)
        face_icon().paint(p, 30, 26, 38, 38)
        font = skin.face(31, display=True)
        shift = skin.worn_text(p, 84, 48, "NEURO", font, [("NEURO", "#c9c6bd")])
        skin.worn_text(p, 84 + shift + 1, 48, "WAVE", font, [("WAVE", DEEP_SPACE.mint)])
        p.setFont(skin.face(12, spacing=1.7))
        p.setPen(QColor(DEEP_SPACE.muted))
        p.drawText(QRectF(85, 53, w - 92, 16), Qt.AlignmentFlag.AlignVCenter, "FRANKY SOUND LAB")


class _Status(QWidget):
    """Что играет и в каком качестве. Только данные снимка."""

    HEIGHT = 96

    def __init__(self) -> None:
        super().__init__()
        self.setFixedHeight(self.HEIGHT)
        self.setAccessibleName("Состояние плеера")
        self._lines = ("", "", False)

    def show_state(self, title: str, note: str, live: bool) -> None:
        lines = (title, note, live)
        if lines != self._lines:
            self._lines = lines
            self.setAccessibleDescription(f"{title}. {note}")
            self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        title, note, live = self._lines
        with QPainter(self) as p:
            w = self.width()
            p.drawPixmap(0, 0, cached(self, "status", self._draw))
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            # Осциллограф: статичный знак «играет / тишина», не измерение.
            y, x0 = 32.0, 24.0
            path = [QPointF(x0, y)]
            if live:
                for at in (0.18, 0.46, 0.74):
                    x = x0 + (w - 48) * at
                    path += [QPointF(x, y), QPointF(x + 4, y - 4), QPointF(x + 8, y + 7), QPointF(x + 13, y - 13), QPointF(x + 18, y + 9), QPointF(x + 22, y)]
            path.append(QPointF(w - 24, y))
            for width, alpha in ((5, 40), (1.5, 255 if live else 130)):
                p.setPen(QPen(QColor(196, 247, 53, alpha), width))
                p.drawPolyline(path)
            p.setFont(skin.face(14))
            p.setPen(QColor(DEEP_SPACE.ivory))
            if live:
                lamp(p, 24, 64, 11)
            p.drawText(QRectF(34, 55, w - 52, 18), Qt.AlignmentFlag.AlignVCenter, title)
            p.setFont(skin.face(12))
            p.setPen(QColor(DEEP_SPACE.muted))
            shown = p.fontMetrics().elidedText(note, Qt.TextElideMode.ElideRight, w - 62)
            p.drawText(QRectF(34, 71, w - 52, 17), Qt.AlignmentFlag.AlignVCenter, shown)

    def _draw(self, p: QPainter) -> None:
        chassis(p, QRectF(self.rect()))
        screen(p, QRectF(17, 13, self.width() - 34, 38), 4)


class Sidebar(QWidget):
    def __init__(self, on_select: Callable[[str], None]) -> None:
        super().__init__()
        self.setObjectName("Sidebar")
        self._collapsed = False
        self.buttons: dict[str, QPushButton] = {}
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)

        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(1)
        self.logo = _Logo()
        column.addWidget(self.logo)
        self._rack = _Rack()
        layout = QVBoxLayout(self._rack)
        self._rows = layout
        layout.setContentsMargins(8, 25, 8, 14)
        layout.setSpacing(0)
        column.addWidget(self._rack, 1)
        self._lab = QLabel(_LAB_TITLE)
        self._lab.setObjectName("BankLabel")
        for item in SECTIONS:
            if item.id == "soundlab":
                layout.addWidget(self._lab)
            button = _NavigationButton()
            button.setObjectName("NavButton")
            button.setProperty("pending", not item.ready)
            button.setCheckable(True)
            button.setMinimumHeight(26)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setMaximumHeight(44)
            size = PORTRAIT_SIZE if item.id == "franky" else ICON_SIZE
            button.setIconSize(QSize(size, size))
            button.setAccessibleName(item.title)
            if item.id == "franky":
                regular = selected = _portrait()
            else:
                glyph = _NAV_ICONS.get(item.id, item.id)
                regular = icon(glyph, "#C9C8C0" if item.ready else _PENDING_COLOR)
                selected = icon(glyph, DEEP_SPACE.mint)
            button.setIcon(regular)
            button.toggled.connect(lambda checked, b=button, a=regular, s=selected: b.setIcon(s if checked else a))
            button.toggled.connect(lambda checked, sid=item.id: on_select(sid) if checked else None)
            self._group.addButton(button)
            self.buttons[item.id] = button
            layout.addWidget(button, 1)
            button.setVisible(item.ready)
        layout.addStretch(0)
        self.status = _Status()
        column.addWidget(self.status)
        self.setStyleSheet(
            f"""
            #Sidebar {{ background: #060606; }}
            QLabel#BankLabel {{ color: {DEEP_SPACE.muted}; font-size: 12px; letter-spacing: 1.4px;
                border-top: 1px solid #3a3832; margin: 6px 12px 0 12px; padding: 7px 2px 3px 2px; }}
            """
        )
        self.set_collapsed(False)

    @property
    def collapsed(self) -> bool:
        return self._collapsed

    def select(self, section_id: str) -> None:
        self.buttons[section_id].setChecked(True)

    def set_collapsed(self, collapsed: bool) -> None:
        self._collapsed = collapsed
        self.setFixedWidth(COLLAPSED_WIDTH if collapsed else EXPANDED_WIDTH)
        self.logo.setFixedHeight(64 if collapsed else _Logo.HEIGHT)
        self._rows.setContentsMargins(4 if collapsed else 8, 12 if collapsed else 25, 4 if collapsed else 8, 14)
        self._fit()
        for item in SECTIONS:
            button = self.buttons[item.id]
            button.setText("" if collapsed else item.title)
            button.setToolTip(item.title if collapsed or not item.ready else "")

    def update_state(self, snap: UiState) -> None:
        if self.status.isHidden():
            return
        live = snap.is_playing
        title = "Волна активна" if snap.wave_active and live else "Играет" if live else "Пауза" if snap.status == "paused" else "Готов"
        self.status.show_state(title, " • ".join(part for part in (snap.quality, snap.profile_name) if part), live)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._fit()

    def _fit(self) -> None:
        show = not self._collapsed
        self._lab.setVisible(show and self.height() >= 560)
        self.status.setVisible(show and self.height() >= 640)


class _Rack(QWidget):
    def paintEvent(self, event: QPaintEvent) -> None:
        with QPainter(self) as p:
            wide = self.width() > 100
            p.drawPixmap(0, 0, cached(self, f"rack{wide}", lambda layer: chassis(layer, QRectF(self.rect()), wide)))
