"""Проигрыватель из макета: стол и диск неподвижны, вращается этикетка, тонарм опускается на запись."""

from time import monotonic

from PySide6.QtCore import QEasingCurve, QPointF, QRectF, QSize, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPixmap

from . import skin
from .cover import CoverView, placeholder_pixmap
from .plate import lamp

#: Сцена в координатах макета 1366×768: левый верхний угол и размер.
SCENE = QRectF(238, 70, 700, 500)
CENTER = QPointF(557, 325.5)
RADIUS = 273.0
TILT = 0.83
PIVOT = QPointF(851, 183)
NEEDLE = QPointF(658, 398)
LABEL = 98.0
ARM_UP, ARM_DOWN = -21.0, 0.0
SPARK_FRAMES = 3


class Vinyl(CoverView):
    """``arm``: вся дека с тонармом. Без него только пластинка в круге."""

    def __init__(self, *args, arm: bool = False, **kwargs):
        self.arm = arm
        super().__init__(*args, **kwargs)
        self.setObjectName("Transparent")
        self._angle = 0.0
        self._down = False
        self._arm_angle = ARM_UP
        self._drop = QVariantAnimation(self)
        self._drop.setDuration(620)
        self._drop.setEasingCurve(QEasingCurve.Type.InOutSine)
        self._drop.valueChanged.connect(self._pose_arm)
        self._spinning = False
        self._last = 0.0
        self._still: QPixmap | None = None
        self._still_key: tuple[int, int, float] | None = None
        self._motor = QTimer(self)
        self._motor.setInterval(40)
        self._motor.timeout.connect(self._turn)

    # --- размер: сторона задаёт высоту сцены ---------------------------------
    def set_side(self, side: int) -> None:
        super().set_side(side)
        if self.arm:
            self.setFixedSize(round(side * SCENE.width() / SCENE.height()), side)

    def _turn(self):
        now = monotonic()
        self._angle = (self._angle + min(0.1, now - self._last) * 200) % 360
        self._last = now
        self.update(self._moving())

    def _moving(self):
        """Перерисовывается только этикетка, а с тонармом ещё игла и искры."""
        area = QRectF(-LABEL - 4, -LABEL * TILT - 4, 2 * LABEL + 8, 2 * LABEL * TILT + 8).translated(CENTER)
        if self.arm:
            area = area.united(QRectF(NEEDLE.x() - 100, NEEDLE.y() - 80, 200, 160))
        return self._to_widget().mapRect(area).toAlignedRect()

    def _to_widget(self):
        from PySide6.QtGui import QTransform

        view = QTransform()
        if self.arm:
            k = self.height() / SCENE.height()
            view.scale(k, k)
            view.translate(-SCENE.left(), -SCENE.top())
        else:
            k = self.width() / (2 * RADIUS + 24)
            view.translate(self.width() / 2, self.height() / 2)
            view.scale(k, k / TILT)
            view.translate(-CENTER.x(), -CENTER.y())
        return view

    def _pose_arm(self, angle):
        self._arm_angle = angle
        self.update()

    def drive(self, playing: bool, reduced: bool):
        if self.arm and (self._down != playing or (reduced and self._drop.state() == QVariantAnimation.State.Running)):
            self._down = playing
            self._drop.stop()
            target = ARM_DOWN if playing else ARM_UP
            if reduced or not self.isVisible():
                self._pose_arm(target)
            else:
                self._drop.setStartValue(self._arm_angle)
                self._drop.setEndValue(target)
                self._drop.start()
        self._spinning = playing and not reduced
        self._sync()

    def _sync(self):
        if not self._spinning or not self.isVisible() or self.window().isMinimized():
            self._motor.stop()
        elif not self._motor.isActive():
            self._last = monotonic()
            self._motor.start()

    def showEvent(self, event):
        super().showEvent(event)
        self._sync()

    def hideEvent(self, event):
        self._motor.stop()
        self._drop.stop()
        self._arm_angle = ARM_DOWN if self._down else ARM_UP
        super().hideEvent(event)

    # --- рисование ------------------------------------------------------------
    def _deck(self) -> QPixmap:
        """Неподвижный слой: основание тонарма, стол, диск, гравировка."""
        dpr = self.devicePixelRatioF()
        key = (self.width(), self.height(), dpr)
        if self._still is not None and self._still_key == key:
            return self._still
        pix = QPixmap(QSize(self.width(), self.height()) * dpr)
        pix.setDevicePixelRatio(dpr)
        pix.fill(Qt.GlobalColor.transparent)
        with QPainter(pix) as p:
            p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
            p.setTransform(self._to_widget(), True)
            if self.arm:
                skin.put(p, "arm-base", QRectF(766, 112, 172, 220))
            skin.put(p, "platter", QRectF(CENTER.x() - 319, CENTER.y() - 319 * TILT, 638, 638 * TILT))
            p.translate(CENTER)
            p.scale(1, TILT)
            p.setFont(skin.face(13, spacing=1))
            self._engrave(p, "DIRECT DRIVE  •  33⅓ RPM  •  СТАБИЛИЗАЦИЯ", 216)
        self._still, self._still_key = pix, key
        return pix

    @staticmethod
    def _engrave(p: QPainter, text: str, radius: float) -> None:
        """Надпись по дуге вдоль нижнего края диска."""
        metrics = p.fontMetrics()
        widths = [metrics.horizontalAdvance(char) for char in text]
        degrees = 57.2958 / radius
        p.setPen(QColor(214, 210, 198, 120))
        p.save()
        p.rotate(sum(widths) * degrees / 2 + 4)
        for char, width in zip(text, widths, strict=True):
            p.rotate(-width * degrees / 2)
            p.drawText(QRectF(-width, radius - 10, 2 * width, 20), Qt.AlignmentFlag.AlignCenter, char)
            p.rotate(-width * degrees / 2)
        p.restore()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
            p.drawPixmap(0, 0, self._deck())
            p.setTransform(self._to_widget(), True)
            p.save()
            p.translate(CENTER)
            p.scale(1, TILT)
            p.rotate(self._angle)
            circle = QPainterPath()
            circle.addEllipse(QPointF(), LABEL, LABEL)
            p.setClipPath(circle)
            pix = self.pixmap() if self._source is not None else placeholder_pixmap(200, 0, self._track_key)
            p.drawPixmap(QRectF(-LABEL, -LABEL, 2 * LABEL, 2 * LABEL), pix, QRectF())
            p.setClipping(False)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(0, 0, 0, 150), 3))
            p.drawEllipse(QPointF(), LABEL - 1, LABEL - 1)
            p.restore()
            p.setPen(QPen(QColor("#77736a"), 1.6))
            p.setBrush(QColor("#1a1a19"))
            p.drawEllipse(CENTER, 7, 6)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#d6d2c6"))
            p.drawEllipse(CENTER - QPointF(1.4, 1.6), 2.4, 2.1)
            if not self.arm:
                return
            p.save()
            p.translate(PIVOT)
            p.rotate(self._arm_angle)
            p.translate(-PIVOT)
            skin.put(p, "arm", QRectF(648, 72, 276, 328))
            p.restore()
            if self._down and self._arm_angle > -1:
                self._spark(p)

    def _spark(self, p: QPainter) -> None:
        """Разряд под иглой. При «меньше движения» остаётся спокойный огонёк."""
        if not self._motor.isActive():
            lamp(p, NEEDLE.x(), NEEDLE.y(), 20)
            return
        frame = int(self._angle / 24)
        spin = (frame * 47) % 360
        p.save()
        p.translate(NEEDLE)
        p.rotate(spin % 30 - 15)
        p.setOpacity(0.72 + 0.28 * ((frame * 7) % 5) / 4)
        skin.put(p, f"spark-{frame % SPARK_FRAMES}", QRectF(-90, -70, 180, 140))
        p.restore()

