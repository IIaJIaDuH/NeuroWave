"""Верхняя панель: название раздела, поиск, выход звука, Pure и настройки."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPaintEvent, QPen, QResizeEvent
from PySide6.QtWidgets import QCheckBox, QComboBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from ..navigation import Section
from ..theme import DEEP_SPACE
from ..viewmodel import UiState
from . import skin
from .elided import ElidedLabel
from .icons import icon
from .plate import Plate

SEARCH_HINT = "Поиск треков, артистов, альбомов"
#: Раздел → (белая часть, лаймовая часть, подпись, значок). У остальных заголовок внутри страницы.
HEADINGS: dict[str, tuple[str, str, str, str]] = {
    "wave": ("Моя ", "волна", "Персональное радио  •  Подбирает музыку под ваше настроение", "wave"),
    "library": ("Медиатека", "", "ВИНИЛОВЫЙ АРХИВ", "library"),
    "soundlab": ("Sound ", "Lab", "ЭКВАЛАЙЗЕР  •  ОБРАБОТКА ЗВУКА", "soundlab"),
    "favorites": ("Избранное", "", "ЛЮБИМЫЕ ТРЕКИ", "heart"),
    "playlists": ("Плейлисты", "", "ВАШИ ПОДБОРКИ", "playlists"),
    "queue": ("Очередь", "", "ЧТО ИГРАЕТ ДАЛЬШЕ", "queue"),
    "settings": ("Настройки", "", "ПЛЕЕР, ЗВУК И ДОСТУП", "settings"),
    "franky": ("DJ ", "Franky", "ЖИВАЯ КАБИНА", "headphones"),
    "nowplaying": ("Сейчас ", "играет", "ПРОИГРЫВАТЕЛЬ", "nowplaying"),
    "search": ("Поиск", "", "ТРЕКИ, АРТИСТЫ, АЛЬБОМЫ", "search"),
}


class _Heading(QWidget):
    """Крупное название раздела с лаймовым акцентом."""

    def __init__(self) -> None:
        super().__init__()
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        self.setMinimumWidth(150)
        self._data = ("", "", "", "")

    def show_heading(self, data: tuple[str, str, str, str] | None) -> None:
        self.setVisible(data is not None)
        if data is not None and data != self._data:
            self._data = data
            self.setAccessibleName(data[0] + data[1])
            self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        first, second, note, glyph = self._data
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            h = self.height()
            x = 0
            if self.width() > 210:
                icon(glyph, DEEP_SPACE.mint, 28).paint(p, 2, (h - 28) // 2, 28, 28)
                x = 44
            p.setFont(skin.face(26, bold=True))
            p.setPen(QColor(DEEP_SPACE.ivory))
            y = h // 2 + 4
            p.drawText(x, y, first)
            p.setPen(QColor(DEEP_SPACE.mint))
            p.drawText(x + p.fontMetrics().horizontalAdvance(first), y, second)
            p.setFont(skin.face(13, spacing=0.7 if note.isupper() else 0))
            p.setPen(QColor(DEEP_SPACE.muted))
            room = self.width() - x
            p.drawText(QRect(x, y + 5, room, 17), Qt.AlignmentFlag.AlignVCenter, p.fontMetrics().elidedText(note, Qt.TextElideMode.ElideRight, room))


class _SearchField(QLineEdit):
    """Подсказка сочетания видна только в пустом широком поле."""

    def paintEvent(self, event: QPaintEvent) -> None:
        super().paintEvent(event)
        if self.text() or self.hasFocus() or self.width() < 330:
            return
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            box = QRectF(self.width() - 61, (self.height() - 21) / 2, 50, 21)
            p.setPen(QPen(QColor("#4b473f"), 1))
            p.setBrush(QColor("#121211"))
            p.drawRoundedRect(box, 4, 4)
            p.setFont(skin.face(12))
            p.setPen(QColor(DEEP_SPACE.muted))
            p.drawText(box, Qt.AlignmentFlag.AlignCenter, "Ctrl F")


class _OutputPlate(Plate):
    """Табличка выхода. Список устройств лежит поверх неё целиком и рисует только стрелку."""

    def __init__(self) -> None:
        super().__init__()
        self.setFixedSize(226, 58)
        self.combo: QComboBox | None = None

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        if self.combo is not None:
            self.combo.setGeometry(self.rect())


class Topbar(QWidget):
    HEIGHT = 66

    def __init__(
        self,
        on_settings: Callable[[], None],
        on_search: Callable[[str], None] | None = None,
    ) -> None:
        super().__init__()
        self.setObjectName("Topbar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedHeight(self.HEIGHT)
        layout = QHBoxLayout(self)
        self._row = layout
        layout.setContentsMargins(14, 4, 14, 4)
        layout.setSpacing(12)

        self.heading = _Heading()
        self.heading.hide()
        layout.addWidget(self.heading, 5)
        self.search = _SearchField()
        self.search.setObjectName("TopbarSearch")
        self.search.setPlaceholderText(SEARCH_HINT)
        self.search.setToolTip(SEARCH_HINT)
        self.search.setAccessibleName("Поиск")
        self.search.setClearButtonEnabled(True)
        self.search.addAction(icon("search", DEEP_SPACE.mint), QLineEdit.ActionPosition.LeadingPosition)
        if on_search is not None:
            self.search.textChanged.connect(on_search)
        self.search.setFixedHeight(36)
        self.search.setMinimumWidth(150)
        self.search.setMaximumWidth(470)
        self.search.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        layout.addWidget(self.search, 4)
        layout.addStretch(1)

        self.output_plate = _OutputPlate()
        inner = QHBoxLayout(self.output_plate)
        inner.setContentsMargins(16, 5, 30, 6)
        inner.setSpacing(12)
        speaker = QLabel()
        speaker.setPixmap(icon("volume", DEEP_SPACE.mint, 24).pixmap(24, 24))
        inner.addWidget(speaker)
        lines = QVBoxLayout()
        lines.setSpacing(0)
        head = QHBoxLayout()
        head.setSpacing(6)
        caption = QLabel("ВЫХОД")
        caption.setObjectName("OutputCaption")
        head.addWidget(caption)
        self._mode = QLabel()
        self._mode.setObjectName("OutputMode")
        head.addWidget(self._mode)
        head.addStretch(1)
        lines.addLayout(head)
        self.output_label = ElidedLabel("")
        self.output_label.setObjectName("TopbarOutputName")
        self.output_label.setAccessibleName("Аудиовыход")
        lines.addWidget(self.output_label)
        self._quality = QLabel()
        self._quality.setObjectName("SourceQuality")
        self._quality.setTextFormat(Qt.TextFormat.PlainText)
        self._quality.hide()
        lines.addWidget(self._quality)
        inner.addLayout(lines, 1)
        layout.addWidget(self.output_plate)

        self.settings_button = QPushButton()
        self.settings_button.setIcon(icon("settings", DEEP_SPACE.ivory))
        self.settings_button.setIconSize(QSize(22, 22))
        self.settings_button.setAccessibleName("Настройки")
        self.settings_button.setToolTip("Настройки")
        self.settings_button.setObjectName("TopbarSettings")
        self.settings_button.setFixedSize(38, 38)
        self.settings_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.settings_button.clicked.connect(lambda: on_settings())
        layout.addWidget(self.settings_button)
        t = DEEP_SPACE
        self.setStyleSheet(
            f"""
            #Topbar {{ background: #080909; border-bottom: 1px solid #24231f; }}
            QLineEdit#TopbarSearch {{
                background: #060706; color: {t.ivory}; placeholder-text-color: #85847c;
                border: 1px solid #55524a; border-radius: 6px; padding: 0 8px; font-size: 15px;
            }}
            QLineEdit#TopbarSearch:focus {{ border-color: {t.mint}; }}
            #OutputCaption {{ color: {t.mint}; font-size: 11px; letter-spacing: 0.8px; }}
            #OutputMode {{ color: {t.muted}; font-size: 11px; letter-spacing: 0.8px; }}
            #TopbarOutputName {{ color: {t.ivory}; font-size: 15px; }}
            #SourceQuality {{ color: {t.muted}; font-size: 12px; }}
            QPushButton#TopbarSettings {{ background: transparent; border: 1px solid transparent; border-radius: 6px; padding: 0; }}
            QPushButton#TopbarSettings:hover {{ background: {t.hover}; }}
            QPushButton#TopbarSettings:focus {{ border-color: {t.mint}; }}
            """
        )

    def adopt(self, output: QComboBox, pure: QCheckBox) -> None:
        """Выбор выхода и Pure стоят наверху, команды по-прежнему шлёт плеер-бар."""
        output.setParent(self.output_plate)
        self.output_plate.combo = output
        output.setGeometry(self.output_plate.rect())
        output.raise_()
        output.show()
        self._row.insertWidget(self._row.indexOf(self.settings_button), pure)
        pure.show()

    def show_section(self, item: Section) -> None:
        self.heading.show_heading(HEADINGS.get(item.id))

    def update_state(self, snap: UiState) -> None:
        mode = "Pure" if snap.profile_mode == "pure" else "Enhanced"
        original = snap.output_name
        system_output = snap.output_id == "auto" and original.casefold() in {
            "auto",
            "autoselect device",
            "autoselect device · auto",
        }
        self.output_label.set_full_text("Системный выход" if system_output else original)
        self.output_label.setToolTip(original)
        self._mode.setText("?" if snap.dsp_unknown else mode.upper())
        self._mode.setVisible(snap.dsp_unknown)  # обычное состояние показывает клавиша PURE рядом
        self._quality.setText(snap.quality)
        self._quality.setToolTip(snap.quality)
        self._quality.setVisible(bool(snap.quality) and self.width() >= 960)


def draw_chevron(p: QPainter, x: float, y: float, color: str) -> None:
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QPen(QColor(color), 2))
    p.drawPolyline([QPointF(x - 5, y - 2.5), QPointF(x, y + 2.5), QPointF(x + 5, y - 2.5)])
