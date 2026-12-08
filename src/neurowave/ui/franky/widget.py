"""Self-contained PySide6 widget for the DJ Franky sprite rig."""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from time import monotonic

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Slot
from PySide6.QtGui import QHideEvent, QImage, QPainter, QPaintEvent, QShowEvent
from PySide6.QtWidgets import QWidget

from .motion import FrankyMotion, Pose
from .reactions import AnalysisFrame, FrankyReactions, ReactionEvent

_ART = Path(__file__).with_name("art")


@dataclass(frozen=True)
class _Sprite:
    id: str
    image: QImage
    rect: QRectF
    on_head: bool


@dataclass(frozen=True)
class _Rig:
    stage: QRectF
    pivot: QPointF
    sprites: tuple[_Sprite, ...]
    eyes: dict[str, str]
    mouths: dict[str, str]
    face_ids: frozenset[str]
    lights: frozenset[str]

    def paint(self, painter: QPainter, viewport: QRectF, pose: Pose) -> None:
        scale = min(viewport.width() / self.stage.width(), viewport.height() / self.stage.height())
        top_left = viewport.center() - QPointF(self.stage.width() * scale / 2, self.stage.height() * scale / 2)
        selected = (self.eyes[pose.eyes], self.mouths[pose.mouth])
        painter.translate(top_left)
        painter.scale(scale, scale)
        painter.setClipRect(self.stage, Qt.ClipOperation.IntersectClip)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

        for sprite in self.sprites:
            if sprite.id in self.face_ids and sprite.id not in selected:
                continue
            painter.save()
            if sprite.on_head:
                painter.translate(self.pivot + QPointF(0, pose.drop))
                painter.rotate(pose.angle)
                painter.translate(-self.pivot)
            if sprite.id in self.lights:
                painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Screen)
                painter.setOpacity(pose.light)
            painter.drawImage(sprite.rect, sprite.image)
            painter.restore()


@lru_cache(maxsize=1)
def _load_rig() -> _Rig:
    data = json.loads((_ART / "franky-rig.json").read_text(encoding="utf-8"))
    stage, pivot = data["stage"], data["neckPivot"]
    sprites: list[_Sprite] = []
    for layer in sorted(data["sprites"], key=lambda layer: layer["z"]):
        size = QSize(layer["width"], layer["height"])
        source = _ART / layer["src"]
        image = QImage(str(source))
        if image.isNull() or image.size() != size:
            raise RuntimeError(f"Invalid Franky sprite: {source} (expected {size.width()}×{size.height()})")
        sprites.append(
            _Sprite(
                layer["id"],
                image.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied),
                QRectF(layer["x"], layer["y"], size.width(), size.height()),
                layer["parent"] == "head",
            )
        )
    eyes, mouths = data["expressions"]["eyes"], data["expressions"]["mouth"]
    return _Rig(
        QRectF(0, 0, stage["width"], stage["height"]),
        QPointF(pivot["x"], pivot["y"]),
        tuple(sprites),
        eyes,
        mouths,
        frozenset((*eyes.values(), *mouths.values())),
        frozenset(data["lights"]),
    )


class FrankyWidget(QWidget):
    """Render Franky in a Qt layout and accept read-only analysis frames."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        reduced_motion: bool = False,
        automatic_reactions: bool = False,
    ) -> None:
        super().__init__(parent)
        self.setAccessibleName("DJ Franky")
        self._rig = _load_rig()
        now = monotonic()
        self._motion = FrankyMotion(now, reduced_motion=reduced_motion)
        self._reactions = FrankyReactions(self._motion, enabled=automatic_reactions)
        self._pose = self._motion.step(now)

        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self._advance)

    @property
    def pose(self) -> Pose:
        """The pose most recently applied to the widget."""
        return self._pose

    @Slot(bool)
    def set_playing(self, playing: bool) -> None:
        self._reactions.set_playing(monotonic(), playing)
        self._advance()

    @Slot(int)
    def set_generation(self, generation: int) -> None:
        """Reset the visual context on track change, seek or stop."""
        if self._reactions.set_generation(generation):
            self._advance()

    @Slot(bool)
    def set_automatic_reactions(self, enabled: bool) -> None:
        self._reactions.set_enabled(enabled)
        self._advance()

    @Slot(object)
    def react(self, event: ReactionEvent) -> str | None:
        """Process a player or UI event on the Qt thread."""
        if not self.isVisible():
            return None
        cue = self._reactions.react(monotonic(), event)
        if cue is not None:
            self._advance()
        return cue

    @Slot(object)
    def feed_analysis(self, frame: AnalysisFrame) -> None:
        if self.isVisible():
            self._reactions.feed_analysis(monotonic(), frame)

    @Slot(float, float)
    @Slot(float, float, bool)
    def feed_audio(self, bass: float, energy: float, beat: bool | None = None) -> None:
        """Receive normalized levels. A missing beat enables bass onset detection."""
        if self.isVisible():
            self._motion.feed_audio(monotonic(), bass, energy, beat)

    @Slot(bool)
    def set_reduced_motion(self, enabled: bool) -> None:
        self._motion.reduced_motion = enabled
        if enabled:
            self._motion.clear_audio()
            self._reactions.suspend()
        self._advance()

    @Slot(str)
    def express(self, name: str, *, duration: float | None = None) -> None:
        """Play a named cue and restore the resting expression when it ends."""
        self._motion.express(monotonic(), name, duration=duration)
        self._advance()

    @Slot(float)
    def speak(self, duration: float) -> None:
        """Imitate speech for the supplied number of seconds."""
        self._motion.speak(monotonic(), duration)
        self._advance()

    def _advance(self) -> None:
        pose = self._motion.step(monotonic())
        if pose != self._pose:
            self._pose = pose
            self.update()

    def sizeHint(self) -> QSize:
        return QSize(400, round(400 * self._rig.stage.height() / self._rig.stage.width()))

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self._advance()
        self._timer.start()

    def hideEvent(self, event: QHideEvent) -> None:
        self._timer.stop()
        self._motion.clear_audio()
        self._reactions.suspend()
        super().hideEvent(event)

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        try:
            self._rig.paint(painter, QRectF(self.contentsRect()), self._pose)
        finally:
            painter.end()
