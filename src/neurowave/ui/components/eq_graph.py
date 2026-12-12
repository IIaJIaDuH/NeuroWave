"""График расчётной АЧХ (UI-03, B3): QPainter, без таймеров.

Кривые считает `ui/data/eq_curve.py` (RBJ, 48 кГц) — это расчёт линейной части
цепи, а не измерение: лимитер и реальный тракт в него не входят. Виджет
перерисовывается только при `set_profiles`.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from ...audio.dsp_profiles import AudioProfile
from ..data.eq_curve import log_frequencies, profile_response_db
from ..theme import DEEP_SPACE

CAPTION = "Расчётная АЧХ — не измерение"
GRID_FREQUENCIES = (20, 50, 100, 200, 500, 1000, 2000, 5000, 10000, 20000)
POINTS = 128
_MIN_SPAN_DB = 6.0
_MAX_SPAN_DB = 30.0


def _freq_label(hz: int) -> str:
    return f"{hz // 1000}k" if hz >= 1000 else str(hz)  # подписи в герцах, ось описана в подсказке


def db_span(*curves: Sequence[float] | None) -> float:
    """Симметричный диапазон по оси дБ: кратен 3, не меньше 6 и не больше 30."""
    peak = max((abs(value) for curve in curves if curve for value in curve), default=0.0)
    return min(_MAX_SPAN_DB, max(_MIN_SPAN_DB, math.ceil(peak / 3.0) * 3.0))


class EqGraph(QWidget):
    """Кривая черновика (лайм) и пунктир эталона A (светлый)."""

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("EqGraph")
        self.setMinimumSize(320, 220)
        self.setMaximumHeight(300)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setToolTip(CAPTION)
        self.setAccessibleName(CAPTION)
        self._freqs = log_frequencies(POINTS)
        self.draft_curve: tuple[float, ...] = ()
        self.reference_curve: tuple[float, ...] = ()
        self.draft_label = "B"
        self.reference_label = "A"

    def set_profiles(
        self,
        draft: AudioProfile | None,
        reference: AudioProfile | None,
        draft_label: str = "B: черновик",
        reference_label: str = "A",
    ) -> None:
        self.draft_curve = profile_response_db(draft, self._freqs) if draft is not None else ()
        self.reference_curve = profile_response_db(reference, self._freqs) if reference is not None else ()
        self.draft_label = draft_label
        self.reference_label = reference_label
        self.update()

    # --- рисование ------------------------------------------------------
    def _plot_rect(self) -> QRectF:
        return QRectF(44.0, 12.0, max(10.0, self.width() - 58.0), max(10.0, self.height() - 40.0))

    def _x(self, rect: QRectF, hz: float) -> float:
        low, high = math.log10(self._freqs[0]), math.log10(self._freqs[-1])
        return float(rect.left() + (math.log10(hz) - low) / (high - low) * rect.width())

    def _path(self, rect: QRectF, curve: Sequence[float], span: float) -> QPainterPath:
        path = QPainterPath()
        for index, (hz, value) in enumerate(zip(self._freqs, curve, strict=False)):
            clamped = max(-span, min(span, value))
            point = QPointF(self._x(rect, hz), rect.center().y() - clamped / span * rect.height() / 2)
            if index == 0:
                path.moveTo(point)
            else:
                path.lineTo(point)
        return path

    def _fill_path(self, rect: QRectF, curve: Sequence[float], span: float) -> QPainterPath:
        path = self._path(rect, curve, span)
        zero_y = rect.center().y()
        path.lineTo(QPointF(rect.right(), zero_y))
        path.lineTo(QPointF(rect.left(), zero_y))
        path.closeSubpath()
        return path

    def paintEvent(self, event: object) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = self._plot_rect()
        span = db_span(self.draft_curve, self.reference_curve)
        painter.fillRect(self.rect(), QColor(DEEP_SPACE.panel))
        panel = QPainterPath()
        panel.addRoundedRect(rect.adjusted(-0.5, -0.5, 0.5, 0.5), 2, 2)
        painter.fillPath(panel, QColor(DEEP_SPACE.midnight))
        painter.setPen(QPen(QColor(DEEP_SPACE.border), 1.0))
        painter.drawPath(panel)
        font = QFont(painter.font())
        font.setPixelSize(DEEP_SPACE.font_meta - 1)
        font.setFamily("DejaVu Sans Mono")
        painter.setFont(font)
        grid_color = QColor(DEEP_SPACE.border)
        grid_color.setAlpha(150)
        grid = QPen(grid_color)
        grid.setWidthF(1.0)
        muted = QColor(DEEP_SPACE.muted)
        # вертикальные линии: частоты
        for hz in GRID_FREQUENCIES:
            x = self._x(rect, hz)
            painter.setPen(grid)
            painter.drawLine(QPointF(x, rect.top()), QPointF(x, rect.bottom()))
            painter.setPen(muted)
            painter.drawText(
                QRectF(x - 20.0, rect.bottom() + 4.0, 40.0, 16.0), Qt.AlignmentFlag.AlignCenter, _freq_label(hz)
            )
        # горизонтальные линии: дБ, нулевая — ярче
        step = span / 3.0 if span > 6.0 else 3.0
        db = -span
        while db <= span + 1e-9:
            y = rect.center().y() - db / span * rect.height() / 2
            zero = abs(db) < 1e-9
            pen = QPen(muted if zero else QColor(DEEP_SPACE.border))
            pen.setWidthF(1.0)
            painter.setPen(pen)
            painter.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))
            painter.setPen(muted)
            painter.drawText(
                QRectF(0.0, y - 8.0, rect.left() - 6.0, 16.0),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                f"{db:+.0f}" if not zero else "0",
            )
            db += step
        # кривые
        painter.save()
        painter.setClipRect(rect)
        if self.reference_curve:
            reference = QColor(DEEP_SPACE.ivory)
            pen = QPen(reference)
            pen.setWidthF(1.8)
            pen.setStyle(Qt.PenStyle.DashLine)
            painter.setPen(pen)
            painter.drawPath(self._path(rect, self.reference_curve, span))
        if self.draft_curve:
            signal = QColor(DEEP_SPACE.mint)
            fill = QLinearGradient(0, rect.top(), 0, rect.bottom())
            top = QColor(signal)
            top.setAlpha(64)
            bottom = QColor(signal)
            bottom.setAlpha(0)
            fill.setColorAt(0.0, top)
            fill.setColorAt(0.5, bottom)
            fill.setColorAt(1.0, top)
            painter.fillPath(self._fill_path(rect, self.draft_curve, span), fill)
            glow = QColor(signal)
            glow.setAlpha(14)
            glow_pen = QPen(glow)
            glow_pen.setWidthF(9.0)
            glow_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            glow_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(glow_pen)
            painter.drawPath(self._path(rect, self.draft_curve, span))
            pen = QPen(signal)
            pen.setWidthF(2.3)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.drawPath(self._path(rect, self.draft_curve, span))
        painter.restore()
        # легенда
        legend_y = rect.top() + 6.0
        painter.setPen(QColor(DEEP_SPACE.mint))
        painter.drawText(QPointF(rect.left() + 8.0, legend_y + 10.0), f"— {self.draft_label}")
        painter.setPen(QColor(DEEP_SPACE.ivory))
        painter.drawText(QPointF(rect.left() + 150.0, legend_y + 10.0), f"- - {self.reference_label}")
        painter.end()
