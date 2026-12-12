"""Панель «что реально стоит в цепи» (UI-03, B3).

Текст строится из `UiState` каждый кадр, без обращений к плееру. Различает
четыре случая: подтверждено mpv, ждёт старта воспроизведения, откат (mpv не
принял запрошенный профиль) и «состояние цепи неизвестно» (откат тоже не
удался) — последнее нельзя показывать как «Pure».
"""

from __future__ import annotations

from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget
from PySide6.QtCore import Qt

from .icons import icon
from ..theme import DEEP_SPACE
from ..viewmodel import UiState

MODE_LABELS = {"pure": "Pure", "enhanced": "Enhanced"}
WAITING_STATUSES = frozenset({"idle", "stopped"})


def dsp_status_text(snap: UiState) -> tuple[str, str]:
    """(текст, вид) для панели; вид — `ok`, `warning` или `unknown`."""
    if snap.dsp_unknown:
        reason = f" Не применилось: {snap.dsp_reason}." if snap.dsp_reason else ""
        return f"Состояние цепи неизвестно.{reason}", "unknown"
    if snap.dsp_fallback:
        reason = snap.dsp_reason or "причина не указана"
        return f"Не применилось: {reason}. Сейчас стоит «{snap.profile_name}»", "warning"
    mode = MODE_LABELS.get(snap.profile_mode, snap.profile_mode)
    if snap.dsp_confirmed:
        confirmation = "подтверждено mpv"
    elif snap.status in WAITING_STATUSES:
        confirmation = "ждёт старта воспроизведения"
    else:
        confirmation = "не подтверждено"
    return f"Сейчас: «{snap.profile_name}» · {mode} · {confirmation}", "ok"


class DspStatusPanel(QWidget):
    """Одна строка состояния цепи; цвет — через objectName (`Warning`, `StatusError`)."""

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("DspStatusPanel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(
            f"#DspStatusPanel {{ background: {DEEP_SPACE.panel}; border: 1px solid {DEEP_SPACE.border}; "
            f"border-radius: {DEEP_SPACE.radius_card}px; }}"
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 10, 16, 10)
        row = QHBoxLayout()
        row.setSpacing(12)
        self.glyph = QLabel()
        self.glyph.setFixedSize(24, 24)
        row.addWidget(self.glyph)
        self.label = QLabel("")
        self.label.setWordWrap(True)
        self.label.setAccessibleName("Состояние цепи DSP")
        row.addWidget(self.label, 1)
        layout.addLayout(row)
        self._kind = ""

    @property
    def kind(self) -> str:
        return self._kind

    def update_state(self, snap: UiState) -> None:
        text, kind = dsp_status_text(snap)
        if self.label.text() != text:
            self.label.setText(text)
        if kind != self._kind:
            self._kind = kind
            names = {"ok": ("check", DEEP_SPACE.mint), "warning": ("refresh", DEEP_SPACE.amber), "unknown": ("close", DEEP_SPACE.error)}
            name, color = names.get(kind, ("wave", DEEP_SPACE.cyan))
            self.glyph.setPixmap(icon(name, color, 20).pixmap(24, 24))
            self.label.setObjectName({"warning": "Warning", "unknown": "StatusError"}.get(kind, ""))
            style = self.label.style()
            style.unpolish(self.label)
            style.polish(self.label)
