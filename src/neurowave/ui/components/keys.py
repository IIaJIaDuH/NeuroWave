"""Клавиши пульта с нативными сигналами, клавиатурой и фокусом Qt."""

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QButtonGroup, QCheckBox, QHBoxLayout, QPushButton, QSizePolicy, QWidget

from ..theme import DEEP_SPACE as t
from . import skin
from .icons import icon
from .plate import cached, chassis, gradient, lamp, screen


def lit_frame(p: QPainter, r: QRectF, radius: float = 6, strength: float = 1.0) -> None:
    """Светящаяся лаймовая рамка."""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(Qt.BrushStyle.NoBrush)
    for width, alpha in ((9, 16), (5, 34), (2.6, 80), (1.3, 255)):
        p.setPen(QPen(QColor(196, 247, 53, round(alpha * strength)), width))
        p.drawRoundedRect(r, radius, radius)
    p.restore()


def focus_ring(p: QPainter, rect: QRectF) -> None:
    """Фокус клавиатуры на включённой клавише: подсветка включения его закрывает."""
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor(t.ivory), 1.6))
    p.drawRoundedRect(rect, 4, 4)


class Lever(QPushButton):
    """Большой рычаг «Пропустить» в раме со штриховкой."""

    RATIO = 298 / 152

    def __init__(self, title: str, caption: str = ""):
        super().__init__(title)
        self.caption = caption
        self.setAccessibleName(title)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setFixedSize(298, 152)

    def sizeHint(self):
        return self.size()

    def paintEvent(self, event):
        on = self.isEnabled()
        with QPainter(self) as p:
            p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
            p.scale(self.width() / 298, self.height() / 152)
            skin.put(p, "skip-on" if on else "skip-off", QRectF(0, 0, 298, 152))
            window = QRectF(75, 41, 182, 63)
            if on and (self.underMouse() or self.isDown()):
                p.fillRect(window, QColor(0, 0, 0, 46) if self.isDown() else QColor(240, 255, 170, 46))
            if self.hasFocus():
                p.setPen(QPen(QColor(t.ivory), 1.6))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(QRectF(12, 23, 262, 92), 8, 8)
            p.setPen(QColor("#101305" if on else t.muted))
            shift = 3 if self.isDown() else 0
            p.setFont(skin.face(22, bold=True))
            p.drawText(QRectF(116 + shift, 50, 112, 28), Qt.AlignmentFlag.AlignVCenter, self.text())
            p.setPen(QPen(p.pen().color(), 2.4))
            for x in (234, 241):
                p.drawPolyline([QPointF(x + shift, 59), QPointF(x + 6 + shift, 65), QPointF(x + shift, 71)])
            p.setFont(skin.face(13, spacing=0.6))
            p.drawText(QRectF(116, 78, 130, 18), Qt.AlignmentFlag.AlignVCenter, "СЛЕДУЮЩИЙ ТРЕК")
            p.setFont(skin.face(13, spacing=1))
            p.setPen(QColor(t.muted))
            p.drawText(QRectF(40, 122, 218, 18), Qt.AlignmentFlag.AlignCenter, self.caption)


class PlayAllKey(QPushButton):
    """Лаймовая клавиша со значком запуска."""

    def __init__(self, title: str):
        super().__init__(title)
        self.setObjectName("PrimaryButton")
        self.setAccessibleName(title)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setIcon(icon("play", "#10140a", 15))
        self.setStyleSheet("font-size: 16px; padding: 7px 18px;")


class InstrumentKey(QPushButton):
    """Быстрый переход. Миниатюра обозначает раздел и не имитирует показания."""

    ORDER = ("wave", "soundlab", "franky")
    NOTES = {"wave": "Настроение и подбор", "soundlab": "Эквалайзер и A/B", "franky": "Живая кабина"}

    def __init__(self, title: str, section: str):
        super().__init__(title)
        self.section = section
        self.setMinimumSize(115, 86)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(title)

    def sizeHint(self):
        return QSize(162, 140)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.drawPixmap(0, 0, cached(self, "plate", lambda layer: chassis(layer, QRectF(self.rect()))))
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            lit = self.underMouse() or self.hasFocus()
            w, h = self.width(), self.height()
            if lit:
                lit_frame(p, QRectF(4, 4, w - 8, h - 8), 6, 0.8)
            index = self.ORDER.index(self.section)
            p.translate(0, 1 if self.isDown() else 0)
            top = 8.0
            if h >= 124:
                p.setFont(skin.face(13))
                p.setPen(QColor(t.muted))
                p.drawText(QRectF(0, top, w, 15), Qt.AlignmentFlag.AlignCenter, f"0{index + 1}")
                top += 15
            p.setFont(skin.face(16))
            p.setPen(QColor(t.mint if lit else t.ivory))
            p.drawText(QRectF(0, top, w, 19), Qt.AlignmentFlag.AlignCenter, self.text())
            top += 19
            if h >= 110:
                p.setFont(skin.face(12))
                p.setPen(QColor(t.muted))
                p.drawText(QRectF(0, top, w, 15), Qt.AlignmentFlag.AlignCenter, self.NOTES[self.section])
                top += 15
            p.setPen(QPen(QColor(t.mint if lit else t.muted), 1.6))
            p.drawPolyline([QPointF(w - 22, h / 2 - 1), QPointF(w - 16, h / 2 + 5), QPointF(w - 22, h / 2 + 11)])
            self._dial(p, QRectF(0, top + 3, w, h - top - 14), index, lit)

    def _dial(self, p: QPainter, r: QRectF, index: int, lit: bool) -> None:
        radius = min(62.0, r.height() - 2, r.width() * 0.34)
        if radius < 14:
            return
        p.translate(r.center().x(), r.bottom())
        k = radius / 60
        p.scale(k, k)
        p.setPen(QPen(QColor("#5a554b"), 1.6))
        p.setBrush(gradient(-61, 65, "#0c0d0c", "#101110", "#040404"))
        p.drawChord(QRectF(-63, -63, 126, 126), 0, 180 * 16)
        ring = QLinearGradient(-52, 0, 52, 0)
        stops = {
            0: ((0, "#6d8a1c"), (0.7, t.mint), (1, t.mint)),
            1: ((0, t.cyan), (0.6, "#d8d9d3"), (1, "#d8402e")),
            2: ((0, "#6d8a1c"), (0.6, t.mint), (1, "#d8402e")),
        }[index]
        for at, color in stops:
            ring.setColorAt(at, QColor(color))
        p.setBrush(Qt.BrushStyle.NoBrush)
        for width, alpha in ((9, 0.10), (3, 0.95)):
            p.setOpacity(alpha)
            p.setPen(QPen(ring, width))
            p.drawArc(QRectF(-53, -53, 106, 106), 8 * 16, 164 * 16)
        p.setOpacity(1)
        p.save()
        p.rotate(-81)
        for i in range(31):
            p.setPen(QPen(QColor("#b9b6aa" if i % 5 == 0 else "#6d6a61"), 1.2))
            p.drawLine(QPointF(0, -48), QPointF(0, -41 if i % 5 == 0 else -45))
            p.rotate(5.4)
        p.restore()
        if index == 2:
            from .badge import face_icon

            face_icon().paint(p, -17, -37, 34, 34)
            return
        p.save()
        p.rotate((44, 30)[index] if lit else (32, -18)[index])
        p.setPen(QPen(QColor(t.ivory), 2))
        p.drawLine(QPointF(0, 0), QPointF(0, -44))
        p.restore()
        p.setBrush(gradient(-9, 15, "#8a857a", "#3a3833", "#0d0d0c"))
        p.setPen(QPen(QColor("#050505"), 1.5))
        p.drawEllipse(QRectF(-8, -9, 16, 16))


class PresetKey(QPushButton):
    """Карточка пресета: линия характера и две подписи."""

    COLORS = {"Без обработки": "#c9ccbd", "Тёплый": "#ff7a32", "Яркий": "#36e3a4", "Вокал": "#a05cff"}
    CODES = {"Без обработки": "FLAT", "Тёплый": "WARM", "Яркий": "BRIGHT", "Вокал": "VOCAL"}

    def __init__(self, name: str):
        super().__init__(name)
        self.setCheckable(True)
        self.setAccessibleName(name)
        self.setMinimumSize(74, 104)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def sizeHint(self):
        return QSize(100, 160)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.drawPixmap(0, 0, cached(self, "plate-s", lambda layer: chassis(layer, QRectF(self.rect()), False)))
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            w, h = self.width(), self.height()
            on = self.isChecked()
            if on:
                wash = QLinearGradient(0, 0, 0, h)
                wash.setColorAt(0, QColor(150, 190, 20, 60))
                wash.setColorAt(1, QColor(150, 190, 20, 22))
                p.fillRect(QRectF(4, 4, w - 8, h - 8), wash)
                lit_frame(p, QRectF(3, 3, w - 6, h - 6), 5)
            elif self.underMouse() or self.hasFocus():
                lit_frame(p, QRectF(3, 3, w - 6, h - 6), 5, 0.45)
            if on and self.hasFocus():
                focus_ring(p, QRectF(7, 7, w - 14, h - 14))
            p.translate(0, 1 if self.isDown() else 0)
            name = self.text()
            color = QColor(self.COLORS[name])
            self._glyph(p, name, QPointF(w / 2, h * 0.33), min(w * 0.31, 32), color)
            p.setPen(QColor(t.ivory))
            p.setFont(skin.face(15 if w >= 96 else 13))
            p.drawText(QRectF(2, h * 0.58, w - 4, 20), Qt.AlignmentFlag.AlignCenter, name)
            p.setPen(QColor(t.muted))
            p.setFont(skin.face(12, spacing=0.6))
            p.drawText(QRectF(2, h * 0.58 + 22, w - 4, 16), Qt.AlignmentFlag.AlignCenter, self.CODES[name])
            bar = QColor(t.mint if name != "Вокал" else t.violet)
            bar.setAlpha(255 if on else 150)
            p.fillRect(QRectF(w / 2 - 17, h - 14, 34, 2), bar)

    @staticmethod
    def _glyph(p: QPainter, name: str, at: QPointF, size: float, color: QColor) -> None:
        path = QPainterPath()
        if name == "Без обработки":
            path.moveTo(at.x() - size, at.y())
            path.lineTo(at.x() + size, at.y())
        elif name == "Вокал":
            path.addRoundedRect(QRectF(at.x() - 8, at.y() - 22, 16, 28), 8, 8)
            path.moveTo(at.x() - 13, at.y() - 2)
            path.arcTo(QRectF(at.x() - 13, at.y() - 14, 26, 26), 180, 180)
            path.moveTo(at.x(), at.y() + 12)
            path.lineTo(at.x(), at.y() + 19)
            path.moveTo(at.x() - 7, at.y() + 19)
            path.lineTo(at.x() + 7, at.y() + 19)
        else:
            shape: tuple[float, ...] = (0, 0, 0.12, -0.2, 0.32, -0.55, 0.95, -0.9, 0.62, -0.4, 0.3, -0.18, 0.1, 0, 0)
            if name == "Яркий":
                shape = (0, 0, -0.1, 0.2, -0.22, 0.45, -0.6, 0.95, -0.95, 0.75, -0.6, 0.4, -0.2, 0.1, 0)
            for i, v in enumerate(shape):
                point = QPointF(at.x() - size + 2 * size * i / (len(shape) - 1), at.y() - v * 22)
                path.lineTo(point) if i else path.moveTo(point)
        glow = QColor(color)
        glow.setAlpha(45)
        for tone, width in ((glow, 7), (color, 1.8)):
            p.setPen(QPen(tone, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.drawPath(path)


class PureSwitch(QCheckBox):
    """Тумблер PURE: табличка, рычаг, состояние словами."""

    def __init__(self) -> None:
        super().__init__("Pure")
        self.setToolTip("Pure: звук без обработки")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumSize(108, 118)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)

    def sizeHint(self):
        return QSize(118, 170)

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, event):
        with QPainter(self) as p:
            w, h = self.width(), self.height()
            on = self.isChecked()
            p.drawPixmap(0, 0, cached(self, "plate-s", lambda layer: chassis(layer, QRectF(self.rect()), False)))
            p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
            if on:
                wash = QLinearGradient(0, 0, 0, h * 0.55)
                wash.setColorAt(0, QColor(150, 200, 10, 70))
                wash.setColorAt(1, QColor(150, 200, 10, 0))
                p.fillRect(QRectF(4, 4, w - 8, h * 0.55), wash)
            if on or self.hasFocus() or self.underMouse():
                lit_frame(p, QRectF(3, 3, w - 6, h - 6), 5, 0.8 if on else 0.4)
            if on and self.hasFocus():
                focus_ring(p, QRectF(7, 7, w - 14, h - 14))
            p.setFont(skin.face(20, spacing=1))
            p.setPen(QColor(t.mint if on else t.muted))
            p.drawText(QRectF(0, 10, w, 24), Qt.AlignmentFlag.AlignCenter, "PURE")
            p.fillRect(QRectF(w / 2 - 30, 37, 60, 1), QColor(196, 247, 53, 130 if on else 40))
            room = h - 40 - 42
            size = min(70.0, max(40.0, room))
            p.save()
            p.translate(w / 2, 42 + room / 2)
            if not on:
                p.scale(1, -1)
            skin.put(p, "toggle", QRectF(-size * 3 / 7, -size / 2, size * 6 / 7, size))
            p.restore()
            p.setFont(skin.face(13, spacing=0.6))
            for text, x, active in (("ВКЛ", 8, on), ("ВЫКЛ", w - 40, not on)):
                p.setPen(QColor(t.mint if active and on else t.ivory if active else "#6f6d66"))
                p.drawText(QRectF(x, 46, 34, 16), Qt.AlignmentFlag.AlignCenter, text)
            p.setPen(QColor(t.muted))
            p.setFont(skin.face(12, spacing=0.5))
            p.drawText(QRectF(4, h - 38, w - 8, 15), Qt.AlignmentFlag.AlignCenter, "ЧИСТЫЙ СИГНАЛ" if on else "С ОБРАБОТКОЙ")
            p.drawText(QRectF(4, h - 23, w - 8, 15), Qt.AlignmentFlag.AlignCenter, "БЕЗ ОБРАБОТКИ" if on else "ПРОФИЛЬ АКТИВЕН")


class PureBadge(QCheckBox):
    """Компактный PURE в верхней панели."""

    def __init__(self) -> None:
        super().__init__("Pure")
        self.setToolTip("Pure — без обработки")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(76, 40)

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, event):
        on = self.isChecked()
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            box = QRectF(self.rect()).adjusted(4, 4, -4, -4)
            p.setPen(QPen(QColor("#57554d"), 1.2))
            p.setBrush(QColor("#141b05" if on else "#0b0b0b"))
            p.drawRoundedRect(box, 6, 6)
            if on or self.hasFocus() or self.underMouse():
                lit_frame(p, box, 6, 0.85 if on else 0.4)
            if on and self.hasFocus():
                focus_ring(p, box.adjusted(3, 3, -3, -3))
            p.setPen(QColor(t.mint if on else t.muted))
            p.setFont(skin.face(16, spacing=0.5))
            p.drawText(box.adjusted(0, 2, 0, -12), Qt.AlignmentFlag.AlignCenter, "PURE")
            p.setFont(skin.face(9, spacing=0.4))
            p.drawText(box.adjusted(0, 18, 0, -1), Qt.AlignmentFlag.AlignCenter, "ЧИСТЫЙ ЗВУК" if on else "ВЫКЛЮЧЕН")


class Rocker(QCheckBox):
    """Клавиша кабины: состояние, качелька, название и пояснение."""

    def __init__(self, title: str, note: str = "", glyph: str = ""):
        super().__init__(title)
        self.note = note
        self.glyph = glyph
        self.setAccessibleName(title)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumSize(88, 120)
        self.setMaximumHeight(182)

    def sizeHint(self) -> QSize:
        return QSize(94, 166)

    def hitButton(self, pos) -> bool:
        return self.rect().contains(pos)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.drawPixmap(0, 0, cached(self, "plate-s", lambda layer: chassis(layer, QRectF(self.rect()), False)))
            p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
            if not self.isEnabled():
                p.setOpacity(0.5)
            on = self.isChecked()
            w, h = self.width(), self.height()
            if self.hasFocus() or self.underMouse():
                lit_frame(p, QRectF(3, 3, w - 6, h - 6), 5, 0.4)
            p.setFont(skin.face(14))
            p.setPen(QColor(t.mint if on else "#6f6d66"))
            p.drawText(QRectF(0, 5, w, 18), Qt.AlignmentFlag.AlignCenter, "ВКЛ" if on else "ВЫКЛ")
            tall = h >= 150
            foot = 50 if tall else 24
            side = min(91.0, h - 24 - foot)
            skin.put(p, "rocker-on" if on else "rocker-off", QRectF(w / 2 - side * 33 / 91, 22 + (1 if self.isDown() else 0), side * 66 / 91, side))
            p.setPen(QColor(t.ivory))
            y = h - foot
            size = 14
            while size > 10 and QFontMetrics(skin.face(size)).horizontalAdvance(self.text()) > w - 12:
                size -= 1
            p.setFont(skin.face(size))
            p.drawText(QRectF(1, y, w - 2, 18), Qt.AlignmentFlag.AlignCenter, self.text())
            if tall:
                p.setPen(QColor(t.muted))
                p.setFont(skin.face(11))
                p.drawText(QRectF(1, y + 16, w - 2, 15), Qt.AlignmentFlag.AlignCenter, self.note)
                if self.glyph:
                    icon(self.glyph, t.mint if on else t.muted, 14).paint(p, int(w / 2 - 7), int(y + 31), 14, 14)


class ViewSwitch(QCheckBox):
    """«Сетка | Список»: два положения одного переключателя."""

    TITLES = (("grid", "Сетка"), ("list", "Список"))

    def __init__(self) -> None:
        super().__init__("Список")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(178, 34)

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            w, h = self.width(), self.height()
            screen(p, QRectF(0, 0, w, h), 5, "#0c0c0c")
            current = int(self.isChecked())
            half = w / 2
            chosen = QRectF(current * half + 3, 3, half - 6, h - 6)
            p.setPen(QPen(QColor("#62780f"), 1))
            p.setBrush(QColor("#1b2307"))
            p.drawRoundedRect(chosen, 4, 4)
            if self.hasFocus():
                p.setPen(QPen(QColor(t.mint), 1.4))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(QRectF(1, 1, w - 2, h - 2), 5, 5)
            p.setFont(skin.face(14))
            for i, (glyph, title) in enumerate(self.TITLES):
                color = t.mint if i == current else t.ivory
                icon(glyph, color, 15).paint(p, round(i * half + 12), 9, 15, 15)
                p.setPen(QColor(color))
                p.drawText(QRectF(i * half + 34, 0, half - 36, h), Qt.AlignmentFlag.AlignVCenter, title)


class Segments(QWidget):
    """Ряд кнопок вместо списка. Интерфейс как у ``QComboBox``: индекс и один сигнал."""

    currentIndexChanged = Signal(int)

    def __init__(self, titles: list[str], name: str, *, tabs: bool = False) -> None:
        super().__init__()
        self.setObjectName("Transparent")
        self.setAccessibleName(name)
        self.tabs = tabs
        self._group = QButtonGroup(self)
        self.buttons: list[QPushButton] = []
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        for i, title in enumerate(titles):
            button = QPushButton(title)
            button.setCheckable(True)
            button.setObjectName("Tab" if tabs else "Segment")
            button.setAccessibleName(f"{name}: {title}")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            wide = QFontMetrics(skin.face(15 if tabs else 13, bold=False)).horizontalAdvance(title)
            button.setMinimumWidth(wide + (36 if tabs else 18))
            self._group.addButton(button, i)
            self.buttons.append(button)
            row.addWidget(button)
        self.buttons[0].setChecked(True)
        self._group.idToggled.connect(lambda i, on: self.currentIndexChanged.emit(i) if on else None)

    def currentIndex(self) -> int:
        return self._group.checkedId()

    def currentText(self) -> str:
        return self.buttons[self.currentIndex()].text()

    def setCurrentIndex(self, index: int) -> None:
        self.buttons[index].setChecked(True)

    def setCurrentText(self, text: str) -> None:
        self.setCurrentIndex([b.text() for b in self.buttons].index(text))


def power_plate(p: QPainter, r: QRectF, on: bool) -> None:
    """Рубильник: табличка POWER и клавиша в раме."""
    p.save()
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
    k = r.height() / 89
    p.translate(r.topLeft())
    p.scale(k, k)
    chassis(p, QRectF(0, 14, 46, 66), False)
    p.save()
    p.translate(24, 47)
    p.rotate(-90)
    p.setFont(skin.face(13, spacing=0.8))
    p.setPen(QColor(t.mint if on else t.muted))
    p.drawText(QRectF(-32, -17, 64, 17), Qt.AlignmentFlag.AlignCenter, "ВОЛНА")
    p.drawText(QRectF(-32, 0, 64, 17), Qt.AlignmentFlag.AlignCenter, "ВКЛ" if on else "ВЫКЛ")
    p.restore()
    skin.put(p, "power-on" if on else "power-off", QRectF(42, 0, 60, 89))
    p.restore()


__all__ = [
    "InstrumentKey",
    "Lever",
    "PlayAllKey",
    "PresetKey",
    "PureBadge",
    "PureSwitch",
    "Rocker",
    "Segments",
    "ViewSwitch",
    "lamp",
    "lit_frame",
    "power_plate",
]
