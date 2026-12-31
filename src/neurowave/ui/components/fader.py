"""Рейка эквалайзера. Единый источник значений — черновик редактора."""

from PySide6.QtCore import Qt, QRectF
from PySide6.QtGui import QPainter, QPen, QColor
from PySide6.QtWidgets import (
    QHBoxLayout,
    QVBoxLayout,
    QSlider,
    QLabel,
    QPushButton,
    QStyleOptionSlider,
    QStyle,
    QCheckBox,
)
from ..theme import DEEP_SPACE as t
from .knob import Knob
from .plate import Plate, gradient
from .meter import Meter

FREQUENCIES = (31, 63, 125, 250, 500, 1000, 2000, 4000, 8000, 16000)
CURVES = {
    "Тёплый": (1, 2, 2, 1, 0, 0, -1, -1, -1, -2),
    "Яркий": (-1, -1, -1, 0, 0, 1, 1, 2, 2, 1),
    "Вокал": (-3, -2, -1, 0, 1, 2, 3, 2, 0, -1),
}


class Fader(QSlider):
    def __init__(self, name):
        super().__init__(Qt.Orientation.Vertical)
        self.setRange(-240, 240)
        self.setPageStep(10)
        self.setAccessibleName(name)
        self.setFixedSize(39, 112)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setStyleSheet(
            "QSlider::groove:vertical {width:7px;} QSlider::handle:vertical {height:24px;margin:0 -12px;}"
        )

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
        y = (
            self.style()
            .subControlRect(QStyle.ComplexControl.CC_Slider, opt, QStyle.SubControl.SC_SliderHandle, self)
            .center()
            .y()
        )
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(QColor(t.rim))
            for i in range(17):
                n = round(12 + i * 5.5)
                width = 9 if i % 4 == 0 else 4
                for x in [2, 37 - width]:
                    p.drawLine(x, n, x + width, n)
            p.fillRect(16, 9, 7, 94, QColor(t.black))
            p.fillRect(18, y, 3, 103 - y, QColor(t.mint))
            p.setPen(QPen(QColor(t.mint if self.hasFocus() else t.black), 1.5))
            p.setBrush(gradient(y - 12, 24, "#a19886", "#302b29", t.black, "#625d56", "#171616", "#8a8378"))
            p.drawRoundedRect(QRectF(4, y - 12, 31, 24), 3, 3)
            p.fillRect(6, y - 1, 27, 2, QColor(t.mint))


class Rack(Plate):
    def __init__(self, editor, vm):
        super().__init__()
        self.editor = editor
        self.setMinimumWidth(0)
        root = QVBoxLayout(self)
        root.setContentsMargins(17, 14, 17, 15)
        row = QHBoxLayout()
        row.setSpacing(2)
        root.addLayout(row)
        self.channels = []
        self.row = row
        for i in range(16):
            column = QVBoxLayout()
            column.setSpacing(3)
            heading = QLabel()
            heading.setObjectName("Legend")
            fader = Fader("Усиление")
            knob = Knob("Точно", 47, wheel_needs_focus=True)
            knob.setRange(-240, 240)
            value = QLabel()
            value.setStyleSheet(f"color:{t.mint};font: bold 11px '{t.mono}';")
            for widget in (heading, fader, knob, value):
                column.addWidget(widget, 0, Qt.AlignmentFlag.AlignHCenter)
            for control in [knob, fader]:
                control.valueChanged.connect(lambda n, index=i: self.edit(index, n))
            self.channels.append((heading, fader, knob, value))
            row.addLayout(column, 1)
        meter = QVBoxLayout()
        self.meter = Meter("ГРОМКОСТЬ  %")
        self.meter.setFixedSize(165, 80)
        meter.addWidget(self.meter, 0, Qt.AlignmentFlag.AlignCenter)
        self.preamp = Knob("Предусиление", 54, wheel_needs_focus=True)
        self.preamp.setRange(-240, 120)
        self.preamp.valueChanged.connect(lambda v: editor.set_preamp(v / 10))
        self.readout = QLabel()
        self.readout.setObjectName("Legend")
        meter.addWidget(self.preamp, 0, Qt.AlignmentFlag.AlignCenter)
        meter.addWidget(self.readout, 0, Qt.AlignmentFlag.AlignCenter)
        row.addLayout(meter)
        presets = QHBoxLayout()
        root.addLayout(presets)
        self.pure = QCheckBox("Pure")
        self.pure.clicked.connect(lambda checked: vm.set_mode("pure" if checked else "enhanced"))
        presets.addWidget(self.pure)
        for name in ["Без обработки", *CURVES]:
            b = QPushButton(name)
            b.setToolTip("Загрузить в черновик B")
            b.clicked.connect(lambda _, n=name: self.preset(n))
            presets.addWidget(b, 1)
        preview = QPushButton("Слушать B")
        preview.setObjectName("PrimaryButton")
        self.preview = preview
        presets.addWidget(preview)
        editor.draft_changed.connect(self.sync)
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
            for w in (title, slider, knob, value):
                w.setVisible(visible)
            if not visible:
                continue
            freq = self.editor.bands.cellWidget(i, 1).value() if count else FREQUENCIES[i]
            gain = self.editor.bands.cellWidget(i, 2).value() if count else 0
            title.setText(f"{freq / 1000:.2g}k" if freq >= 1000 else f"{freq:.0f}")
            value.setText(f"{gain:+.1f}")
            slider.setAccessibleName(f"{freq:g} Гц · фейдер, усиление {gain:+.1f} дБ")
            knob.setAccessibleName(f"{freq:g} Гц · точная ручка, усиление {gain:+.1f} дБ")
            for control in (slider, knob):
                control.blockSignals(True)
                control.setValue(round(gain * 10))
                control.blockSignals(False)
        self.meter.setVisible(count <= 10)
        level = self.editor.preamp.value()
        self.preamp.blockSignals(True)
        self.preamp.setValue(round(level * 10))
        self.preamp.blockSignals(False)
        self.readout.setText(f"PRE  {level:+.1f} дБ")
