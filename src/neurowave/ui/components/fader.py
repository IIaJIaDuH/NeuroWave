"""Рейка эквалайзера. Единый источник значений — черновик редактора."""

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QSlider,
    QStyle,
    QStyleOptionSlider,
    QVBoxLayout,
    QWidget,
)

from ..theme import DEEP_SPACE as t
from . import skin
from .keys import PresetKey, PureSwitch
from .knob import Knob
from .meter import Meter
from .plate import Plate, counter

FREQUENCIES = (31, 63, 125, 250, 500, 1000, 2000, 4000, 8000, 16000)
CURVES = {
    "Тёплый": (1, 2, 2, 1, 0, 0, -1, -1, -1, -2),
    "Яркий": (-1, -1, -1, 0, 0, 1, 1, 2, 2, 1),
    "Вокал": (-3, -2, -1, 0, 1, 2, 3, 2, 0, -1),
}


def band_name(hz: float) -> str:
    """Как называют область частоты звукорежиссёры."""
    for top, name in (
        (45, "САБ-БАС"), (90, "БАС"), (180, "НИЗ"), (350, "НИЗ-СРЕД"), (750, "СРЕДНИЕ"),
        (1500, "СЕРЕДИНА"), (3000, "ВЕРХ-СРЕД"), (6000, "ПРИСУТСТВИЕ"), (12000, "ЯРКОСТЬ"),
    ):  # fmt: skip
        if hz < top:
            return name
    return "ВОЗДУХ"


class Fader(QSlider):
    """Фейдер макета: паз, шкала ±24 дБ и металлический движок с лаймовой риской."""

    CAP = 48

    def __init__(self, name):
        super().__init__(Qt.Orientation.Vertical)
        self.setRange(-240, 240)
        self.setPageStep(10)
        self.setAccessibleName(name)
        self.setMinimumSize(44, 118)
        self.setMaximumWidth(90)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setStyleSheet(
            f"QSlider::groove:vertical {{width:8px;}} QSlider::handle:vertical {{height:{self.CAP}px;margin:0 -14px;}}"
        )

    def sizeHint(self):
        return QSize(78, 200)

    def wheelEvent(self, event):
        if not self.hasFocus():
            event.ignore()  # без фокуса колесо прокручивает страницу
            return
        super().wheelEvent(event)  # Qt сам копит мелкие доли тачпада

    def mouseDoubleClickEvent(self, event):
        self.setValue(0)

    def paintEvent(self, e):
        opt = QStyleOptionSlider()
        self.initStyleOption(opt)
        handle = self.style().subControlRect(
            QStyle.ComplexControl.CC_Slider, opt, QStyle.SubControl.SC_SliderHandle, self
        )
        y = handle.center().y() + 0.5
        w, h, x = self.width(), self.height(), self.width() / 2
        top, bottom = self.CAP / 2, h - self.CAP / 2
        with QPainter(self) as p:
            p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
            roomy = w >= 72
            p.setFont(skin.face(11))
            for i in range(17):
                at = top + (bottom - top) * i / 16
                major = i % 4 == 0
                p.setPen(QPen(QColor("#a09d92" if major else "#55534b"), 1))
                p.drawLine(QPointF(x - 16, at), QPointF(x - (20 if major else 18), at))
                p.setPen(QPen(QColor("#a9d327" if at >= y else "#55534b"), 1))
                p.drawLine(QPointF(x + 16, at), QPointF(x + (20 if major else 18), at))
                if major and roomy:
                    p.setPen(QColor(t.muted))
                    label = f"{24 - 12 * i // 4:+d}".replace("-", "−") if i != 8 else "0"
                    p.drawText(QRectF(0, at - 8, x - 21, 16), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, label)
            slot = QRectF(x - 4.5, 4, 9, h - 8)
            p.setPen(QPen(QColor("#45423b"), 1))
            p.setBrush(QColor("#030303"))
            p.drawRoundedRect(slot, 4.5, 4.5)
            if h - 9 > y:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(196, 247, 53, 46))
                p.drawRoundedRect(QRectF(x - 4, y, 8, h - 9 - y), 4, 4)
                p.setBrush(QColor("#a9d81c" if self.isEnabled() else "#4b4b45"))
                p.drawRoundedRect(QRectF(x - 1.5, y, 3, h - 11 - y), 1.5, 1.5)
            shadow = QRectF(x - 16, y - 20, 34, 54)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, 110))
            p.drawRoundedRect(shadow, 6, 6)
            # Лаймовая риска движка стоит ровно на значении: в спрайте она на 27,8 из 52.
            skin.put(p, "fader", QRectF(x - 15, y - 27.8, 30, 52))
            if self.hasFocus():
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(QPen(QColor(t.mint), 1.4))
                p.drawRoundedRect(QRectF(x - 14.5, y - 26, 29, 48), 4, 4)


class Rack(QWidget):
    """Первый экран Sound Lab: эквалайзер, приборы выхода, пресеты, PURE и сравнение."""

    def __init__(self, editor, vm):
        super().__init__()
        self.setObjectName("Transparent")
        self.editor = editor
        self.setMinimumWidth(0)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(2)
        upper = QHBoxLayout()
        upper.setSpacing(2)
        root.addLayout(upper, 1)
        desk = Plate()
        desk.setMinimumHeight(346)
        upper.addWidget(desk, 1)
        column = QVBoxLayout(desk)
        column.setContentsMargins(20, 12, 20, 12)
        column.setSpacing(4)
        head = QHBoxLayout()
        head.setContentsMargins(24, 0, 20, 0)
        title = QLabel("ЭКВАЛАЙЗЕР")
        title.setStyleSheet(f"font-size: 15px; letter-spacing: 3px; border-bottom: 2px solid #8aa81f; padding-bottom: 3px; color: {t.ivory};")
        head.addWidget(title)
        head.addStretch(1)
        self.info = QLabel()
        self.info.setObjectName("Legend")
        head.addWidget(self.info)
        column.addLayout(head)
        row = QHBoxLayout()
        row.setSpacing(0)
        column.addLayout(row, 1)
        self.channels = []
        self.names = []
        self.row = row
        for i in range(16):
            line = QVBoxLayout()
            line.setSpacing(1)
            heading = QLabel()
            heading.setStyleSheet("font-size: 16px;")
            fader = Fader("Усиление")
            knob = Knob("Точно", 54, wheel_needs_focus=True)
            knob.setRange(-240, 240)
            value = QLabel()
            value.setStyleSheet(f"color: {t.mint}; font-size: 13px;")
            name = QLabel()
            name.setStyleSheet(f"color: {t.muted}; font-size: 12px;")
            name.setMinimumWidth(0)
            line.addWidget(heading, 0, Qt.AlignmentFlag.AlignHCenter)
            line.addWidget(fader, 1, Qt.AlignmentFlag.AlignHCenter)
            for widget in (knob, name, value):
                line.addWidget(widget, 0, Qt.AlignmentFlag.AlignHCenter)
            for control in [knob, fader]:
                control.valueChanged.connect(lambda n, index=i: self.edit(index, n))
            self.channels.append((heading, fader, knob, value))
            self.names.append(name)
            row.addLayout(line, 1)
        # Последняя колонка: предусиление всей кривой.
        gain = QVBoxLayout()
        gain.setSpacing(1)
        gain.setContentsMargins(6, 0, 0, 0)
        caption = QLabel("ПРЕАМП")
        caption.setStyleSheet("font-size: 14px;")
        self.preamp = Knob("Предусиление", 64, wheel_needs_focus=True)
        self.preamp.setRange(-240, 120)
        self.preamp.valueChanged.connect(lambda v: editor.set_preamp(v / 10))
        self.readout = counter()
        gain.addWidget(caption, 0, Qt.AlignmentFlag.AlignCenter)
        gain.addStretch(1)
        gain.addWidget(self.preamp, 0, Qt.AlignmentFlag.AlignCenter)
        gain.addWidget(self.readout, 0, Qt.AlignmentFlag.AlignCenter)
        gain.addStretch(1)
        preview = QPushButton("Слушать B")
        preview.setObjectName("PrimaryButton")
        preview.setToolTip("Включить настроенную кривую для проверки. Профиль не сохраняется.")
        self.preview = preview
        gain.addWidget(preview, 0, Qt.AlignmentFlag.AlignCenter)
        row.addLayout(gain)
        self.outputs = Plate()
        self.outputs.setFixedWidth(222)
        upper.addWidget(self.outputs)

        lower = QHBoxLayout()
        lower.setSpacing(2)
        root.addLayout(lower)
        bank = Plate()
        bank.setFixedHeight(196)
        cards = QHBoxLayout(bank)
        cards.setContentsMargins(13, 14, 13, 14)
        cards.setSpacing(6)
        self.presets: dict[str, PresetKey] = {}
        for preset in ["Без обработки", *CURVES]:
            b = PresetKey(preset)
            b.setToolTip("Загрузить в черновик B")
            b.clicked.connect(lambda _, n=preset: self.preset(n))
            self.presets[preset] = b
            cards.addWidget(b, 1)
        lower.addWidget(bank, 5)
        self.pure = PureSwitch()
        self.pure.setFixedHeight(196)
        self.pure.clicked.connect(lambda checked: vm.set_mode("pure" if checked else "enhanced"))
        lower.addWidget(self.pure)
        self.compare = Plate()
        self.compare.setFixedHeight(196)
        lower.addWidget(self.compare, 6)
        self._bank, self._desk = bank, column
        self._narrow = False
        editor.draft_changed.connect(self.sync)
        self.sync()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit(event.size().width())

    def fit(self, width: int) -> None:
        """Узкое окно: ручки меньше, без названий полос, приборы компактнее."""
        narrow = width < 960
        if narrow == self._narrow:
            return
        self._narrow = narrow
        side = 42 if narrow else 54
        for _, fader, knob, _ in self.channels:
            knob.setFixedSize(side, side)
            fader.setMinimumWidth(40 if narrow else 44)
        self.preamp.setFixedSize(50 if narrow else 64, 50 if narrow else 64)
        self._desk.setContentsMargins(*((12, 12, 10, 12) if narrow else (20, 12, 20, 12)))
        self.outputs.setFixedWidth(178 if narrow else 222)
        for dial in self.outputs.findChildren(Meter):
            dial.setFixedSize(*((152, 112) if narrow else (188, 134)))
        for label in self.compare.findChildren(QLabel, "CompareTitle"):
            label.setHidden(narrow)
        self.sync()

    def edit(self, index: int, gain: int):
        if not self.editor.bands.rowCount():
            self.editor.set_graphic_curve(FREQUENCIES, (0,) * 10)
        cell = self.editor.bands.cellWidget(index, 2)
        if cell:
            cell.setValue(gain / 10)

    def preset(self, name: str):
        if name in CURVES:
            self.editor.set_graphic_curve(FREQUENCIES, CURVES[name], preset=name)
        else:
            self.editor.load_profile("flat")

    def sync(self):
        count = self.editor.bands.rowCount()
        for i, (title, slider, knob, value) in enumerate(self.channels):
            visible = i < (count or 10)
            self.row.setStretch(i, 1 if visible else 0)
            for w in (title, slider, knob, value, self.names[i]):
                w.setVisible(visible)
            if not visible:
                continue
            freq = self.editor.bands.cellWidget(i, 1).value() if count else FREQUENCIES[i]
            gain = self.editor.bands.cellWidget(i, 2).value() if count else 0
            self.names[i].setText(band_name(freq))
            self.names[i].setVisible((count or 10) <= 10 and not self._narrow)
            title.setText(f"{freq / 1000:.2g}k" if freq >= 1000 else f"{freq:.0f}")
            value.setText(f"{gain:+.1f}")
            slider.setAccessibleName(f"{freq:g} Гц · фейдер, усиление {gain:+.1f} дБ")
            knob.setAccessibleName(f"{freq:g} Гц · точная ручка, усиление {gain:+.1f} дБ")
            for control in (slider, knob):
                control.blockSignals(True)
                control.setValue(round(gain * 10))
                control.blockSignals(False)
        level = self.editor.preamp.value()
        self.preamp.blockSignals(True)
        self.preamp.setValue(round(level * 10))
        self.preamp.blockSignals(False)
        self.readout.setText(f"{level:+.1f} дБ")
        self.info.setText(f"ПОЛОС {count or 10}  •  ±24 дБ")
        gains = tuple(self.editor.bands.cellWidget(i, 2).value() for i in range(count))
        for name, key in self.presets.items():
            same = gains == tuple(float(v) for v in CURVES[name]) if name in CURVES else not any(gains)
            key.setChecked(same)
