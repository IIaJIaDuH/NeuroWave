"""Панель «что реально стоит в цепи» (UI-03, B3).

Текст строится из `UiState` каждый кадр, без обращений к плееру. Различает
четыре случая: подтверждено mpv, ждёт старта воспроизведения, откат (mpv не
принял запрошенный профиль) и «состояние цепи неизвестно» (откат тоже не
удался) — последнее нельзя показывать как «Pure».
"""

from __future__ import annotations

from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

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
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.label = QLabel("")
        self.label.setWordWrap(True)
        self.label.setAccessibleName("Состояние цепи DSP")
        layout.addWidget(self.label)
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
            self.label.setObjectName({"warning": "Warning", "unknown": "StatusError"}.get(kind, ""))
            style = self.label.style()
            style.unpolish(self.label)
            style.polish(self.label)
