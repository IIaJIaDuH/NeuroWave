"""Страница «Настройки» (UI-09a): основное, звук, источники, кеш, приватность, диагностика, о программе.

Правила страницы:

* изменение уходит командой через `PlayerViewModel.update_settings`; успех —
  только после `command_done` с id своей команды **и** успешной записи на диск
  (запись и диагностика идут в загрузчике, не в GUI-потоке);
* неверное значение в диспетчер не отправляется: ошибка видна рядом с полем;
* ничего выдуманного: чего не знаем — «неизвестно» / «не проверено»;
* в таблице, отчёте и буфере обмена нет домашнего пути и токенов (`sanitize`).
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QEvent, QObject, QSize, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from neurowave import __version__
from neurowave.config import SAFE_VOLUME, Paths

from ..data.catalog import Capability
from ..data.loader import Loader, LoadResult
from ..data.page_state import PageStatus
from ..data.settings_model import EDITABLE, DiagRow, diagnostic_report, doctor_rows, sanitize, save_error_text, validate_change
from ..components.icons import icon
from ..soundlab import PENDING_TIMEOUT_S, sentence
from ..theme import DEEP_SPACE
from ..viewmodel import PlayerViewModel, UiState
from .scroll import scrollable
from .franky_memory import MEMORY_KEY, MemoryPanel

log = logging.getLogger(__name__)

SAVING = "Сохраняем…"
SAVED = "Сохранено"
NOT_SAVED = "Применено, но не записано на диск."
UNKNOWN_RESULT = "Результат неизвестен: проверьте значение ещё раз."
RESTART_NOTE = "Новые значения вступят в силу после перезапуска."

SAVE_KEY = "settings-save"
DOCTOR_KEY = "settings-doctor"
PROVIDER_KEY = "settings-provider"

#: Возможности, которые показываем в «Источниках» (остальные — внутренние).
LISTED_CAPABILITIES: tuple[Capability, ...] = (
    Capability.CATALOG,
    Capability.LIBRARY,
    Capability.PLAYLISTS,
    Capability.PERSONAL_RADIO,
)

SECTION_TITLES: tuple[tuple[str, str], ...] = (
    ("general", "Основное"),
    ("sound", "Звук"),
    ("sources", "Источники"),
    ("cache", "Кеш"),
    ("privacy", "Приватность"),
    ("diagnostics", "Диагностика"),
    ("about", "О программе"),
)

_KIND_NAMES = {"error": "StatusError", "warning": "Warning"}


#: Уже этой ширины страницы боковая «Памятка» обрезала бы настройки.
HELP_PANEL_FROM = 1000


class _HideWhenNarrow(QObject):
    def __init__(self, page: QWidget, panel: QWidget, width: int) -> None:
        super().__init__(page)
        self._page, self._panel, self._width = page, panel, width
        page.installEventFilter(self)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        if watched is self._page and event.type() == QEvent.Type.Resize:
            self._panel.setVisible(self._page.width() >= self._width)
        return False


@dataclass
class _Pending:
    key: str
    deadline: float


def _parse(key: str, raw: Any) -> tuple[Any, str]:
    """Значение из поля ввода: `(значение, "")` или `(None, текст ошибки)`."""
    if key == "cache_quota_gb":
        try:
            return float(str(raw).strip().replace(",", ".")), ""
        except ValueError:
            return None, "Введите число гигабайт, например 2 или 1,5."
    if key == "cache_ttl_days":
        try:
            return int(str(raw).strip()), ""
        except ValueError:
            return None, "Введите целое число дней, например 7."
    return raw, ""


def _same(current: Any, value: Any) -> bool:
    return bool(current == value)


class SettingsPage:
    """Раздел окна; `widget` — контейнер со списком разделов слева и содержимым справа."""

    def __init__(
        self,
        vm: PlayerViewModel,
        guarded: Callable[[str, Callable[[], Any]], None],
        loader: Loader,
        catalog: Any = None,
        *,
        close_option: QWidget | None = None,
        save_settings: Callable[[], None] | None = None,
        doctor: Callable[[str], Sequence[Any]] | None = None,
        pick_directory: Callable[[str], str] | None = None,
        on_open_soundlab: Callable[[], None] | None = None,
    ) -> None:
        self._vm = vm
        self._guarded = guarded
        self._loader = loader
        self._catalog = catalog
        self._save = save_settings
        self._doctor = doctor
        self._pick = pick_directory
        self._open_soundlab = on_open_soundlab
        self._pending: dict[int, _Pending] = {}
        self._unsaved: set[str] = set()
        self._saving: set[str] = set()
        self._status: dict[str, tuple[str, str]] = {}
        self._status_labels: dict[str, QLabel] = {}
        self._rows: list[DiagRow] = []
        self._diag_started = False
        self._capabilities: dict[str, str] = {}
        self._provider_title: str | None = None
        self._provider_loaded = False
        self._memory_panel: MemoryPanel | None = None

        self.widget = QWidget()
        self.widget.setObjectName("SettingsPage")
        outer = QHBoxLayout(self.widget)
        outer.setContentsMargins(5, 4, 5, 3)
        outer.setSpacing(2)
        self.nav = QListWidget()
        self.nav.setObjectName("SettingsNav")
        self.nav.setMinimumWidth(208)
        self.nav.setMaximumWidth(240)
        self.nav.setSpacing(5)
        self.nav.setUniformItemSizes(True)
        self.nav.setStyleSheet(
            f"QListWidget#SettingsNav {{ background-color: transparent; border: none; padding: 4px; }}"
            f"QListWidget#SettingsNav::item {{ color: {DEEP_SPACE.muted}; padding: 10px 12px; "
            "border-radius: 5px; margin: 1px 0; font-size: 16px; }"
            f"QListWidget#SettingsNav::item:hover {{ color: {DEEP_SPACE.ivory}; background-color: {DEEP_SPACE.hover}; }}"
            f"QListWidget#SettingsNav::item:selected {{ color: {DEEP_SPACE.mint}; background-color: #1f2908; "
            f"border: 1px solid #66801a; border-left: 3px solid {DEEP_SPACE.mint}; padding-left: 9px; }}"
        )
        self.nav.setAccessibleName("Разделы настроек")
        self.stack = QStackedWidget()
        self.stack.setObjectName("SettingsContent")
        from ..components.plate import Plate, Tag
        rail = Plate()
        rail_column = QVBoxLayout(rail)
        rail_column.setContentsMargins(12, 26, 12, 20)
        rail_column.addWidget(self.nav)
        outer.addWidget(rail)
        outer.addWidget(self.stack, 1)
        from ..components.meter import Meter
        self.help_panel=Plate()
        self.help_panel.setFixedWidth(236)
        hints=QVBoxLayout(self.help_panel)
        hints.setContentsMargins(24, 22, 24, 24)
        hints.setSpacing(16)
        hints.addWidget(Tag("ПАМЯТКА"))
        self.help_text=QLabel()
        self.help_text.setWordWrap(True)
        hints.addWidget(self.help_text)
        self.health=Meter("ПРОЙДЕНО  %")
        hints.addWidget(self.health)
        hints.addStretch()
        hints.addWidget(self._muted("Ctrl + F     Поиск\nПробел     Пауза\nF11            Полный экран"))
        outer.addWidget(self.help_panel)
        self._help_fit = _HideWhenNarrow(self.widget, self.help_panel, HELP_PANEL_FROM)
        self.section_ids: list[str] = [item_id for item_id, _title in SECTION_TITLES]

        builders = {
            "general": lambda: self._build_general(close_option),
            "sound": self._build_sound,
            "sources": self._build_sources,
            "cache": self._build_cache,
            "privacy": self._build_privacy,
            "diagnostics": self._build_diagnostics,
            "about": self._build_about,
        }
        section_icons = {
            "general": "settings",
            "sound": "soundlab",
            "sources": "library",
            "cache": "clock",
            "privacy": "mute",
            "diagnostics": "wave",
            "about": "brand",
        }
        for item_id, title in SECTION_TITLES:
            item = QListWidgetItem(icon(section_icons[item_id], DEEP_SPACE.muted, 18), title)
            item.setSizeHint(QSize(188, 42))
            self.nav.addItem(item)
            self.stack.addWidget(scrollable(builders[item_id]()))
        self.nav.currentRowChanged.connect(self._on_row)
        self.nav.setCurrentRow(0)
        self._sync_all()

    # --- каркас -------------------------------------------------------------
    def _section(self, title: str) -> tuple[QWidget, QVBoxLayout]:
        body = QWidget()
        body.setObjectName("SettingsSection")
        outer = QVBoxLayout(body)
        outer.setContentsMargins(0, 0, 0, 0)
        from ..components.plate import Plate
        card = Plate()
        card.setObjectName("SettingsCard")
        card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        card.setStyleSheet(
            f"#SettingsCard {{ background-color: {DEEP_SPACE.panel}; border: 1px solid {DEEP_SPACE.border}; "
            f"border-radius: {DEEP_SPACE.radius_card}px; }}"
        )
        outer.addWidget(card, 1)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(34, 24, 34, 26)
        layout.setSpacing(14)
        heading = QLabel(title)
        heading.setObjectName("SectionTitle")
        heading.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(heading)
        return body, layout

    @staticmethod
    def _muted(text: str = "") -> QLabel:
        label = QLabel(text)
        label.setObjectName("Muted")
        label.setWordWrap(True)
        return label

    def _status_label(self, key: str) -> QLabel:
        label = self._muted()
        self._status_labels[key] = label
        self._status[key] = ("", "")
        return label

    @staticmethod
    def _restyle(label: QLabel, kind: str) -> None:
        label.setObjectName(_KIND_NAMES.get(kind, "Muted"))
        style = label.style()
        style.unpolish(label)
        style.polish(label)

    def _set_status(self, key: str, text: str, kind: str = "") -> None:
        self._status[key] = (text, kind)
        label = self._status_labels[key]
        label.setText(text)
        self._restyle(label, kind)

    def status(self, key: str) -> str:
        return self._status.get(key, ("", ""))[0]

    def status_kind(self, key: str) -> str:
        return self._status.get(key, ("", ""))[1]

    # --- разделы --------------------------------------------------------------
    def _build_general(self, close_option: QWidget | None) -> QWidget:
        body, layout = self._section("Основное")
        self.reduced_motion = QCheckBox("Меньше анимации")
        self.reduced_motion.setAccessibleName("Меньше анимации")
        self.reduced_motion.toggled.connect(lambda checked: self.submit("reduced_motion", checked))
        layout.addWidget(self.reduced_motion)
        layout.addWidget(self._status_label("reduced_motion"))

        self.wave_feedback = QCheckBox("Отзывы волне")
        self.wave_feedback.setAccessibleName("Отзывы волне")
        self.wave_feedback.toggled.connect(lambda checked: self.submit("autoplay_wave_feedback", checked))
        layout.addWidget(self.wave_feedback)
        layout.addWidget(self._status_label("autoplay_wave_feedback"))

        if close_option is not None:
            layout.addWidget(close_option)

        layout.addSpacing(8)
        layout.addWidget(QLabel("Язык интерфейса"))
        self.language = QComboBox()
        self.language.addItem("Русский")
        self.language.setEnabled(False)
        self.language.setMaximumWidth(220)
        self.language.setAccessibleName("Язык интерфейса")
        self.language_note = self._muted("Другие языки пока недоступны: интерфейс только на русском.")
        self.language.setToolTip(self.language_note.text())
        layout.addWidget(self.language)
        layout.addWidget(self.language_note)
        layout.addStretch(1)
        return body

    def _build_sound(self) -> QWidget:
        body, layout = self._section("Звук")
        self.output_label = QLabel("Аудиовыход: неизвестно")
        self.profile_label = QLabel("Профиль звука: неизвестно")
        layout.addWidget(self.output_label)
        layout.addWidget(self.profile_label)
        self.soundlab_button = QPushButton("Открыть Sound Lab")
        self.soundlab_button.setObjectName("PrimaryButton")
        self.soundlab_button.setIcon(icon("soundlab", DEEP_SPACE.midnight, 18))
        self.soundlab_button.setMinimumHeight(42)
        self.soundlab_button.setMaximumWidth(250)
        self.soundlab_button.clicked.connect(self._open_sound_lab)
        layout.addWidget(self.soundlab_button)
        layout.addSpacing(8)
        self.pause_on_loss = QCheckBox("Пауза, когда отключились наушники или другой выход")
        self.pause_on_loss.setAccessibleName("Пауза при отключении выхода")
        self.pause_on_loss.toggled.connect(lambda checked: self.submit("pause_on_output_loss", checked))
        layout.addWidget(self.pause_on_loss)
        layout.addWidget(self._status_label("pause_on_output_loss"))
        self.boost_label = self._muted()
        layout.addWidget(self.boost_label)
        layout.addStretch(1)
        return body

    def _build_sources(self) -> QWidget:
        body, layout = self._section("Источники")
        self.provider_label = QLabel("")
        layout.addWidget(self.provider_label)
        self.capabilities_box = QVBoxLayout()
        self.capabilities_box.setSpacing(2)
        layout.addLayout(self.capabilities_box)
        self.capability_labels: dict[str, QLabel] = {}
        layout.addWidget(self._muted("Вход и выход: в терминале neurowave login и neurowave logout."))

        layout.addSpacing(8)
        layout.addWidget(QLabel("Папка локальной музыки"))
        row = QHBoxLayout()
        self.local_dir_label = QLabel("")
        self.local_dir_label.setWordWrap(True)
        self.choose_dir_button = QPushButton("Выбрать…")
        self.clear_dir_button = QPushButton("Сбросить")
        self.choose_dir_button.clicked.connect(self._choose_dir)
        self.clear_dir_button.clicked.connect(lambda: self.submit("local_music_dir", ""))
        self.choose_dir_button.setEnabled(self._pick is not None)
        row.addWidget(self.local_dir_label, 1)
        row.addWidget(self.choose_dir_button)
        row.addWidget(self.clear_dir_button)
        layout.addLayout(row)
        layout.addWidget(self._muted(f"Нужна источнику «Локальные файлы». {RESTART_NOTE}"))
        layout.addWidget(self._status_label("local_music_dir"))
        layout.addStretch(1)
        self._render_provider()
        return body

    def _build_cache(self) -> QWidget:
        body, layout = self._section("Кеш")
        self.cache_quota = QLineEdit()
        self.cache_ttl = QLineEdit()
        for key, title, hint, edit in (
            ("cache_quota_gb", "Квота, ГБ", "Неотрицательное число, например 2 или 1,5.", self.cache_quota),
            ("cache_ttl_days", "Срок хранения, дней", "Целое неотрицательное число, например 7.", self.cache_ttl),
        ):
            layout.addWidget(QLabel(title))
            edit.setMaximumWidth(160)
            edit.setAccessibleName(title)
            edit.editingFinished.connect(lambda k=key: self._edited(k))
            layout.addWidget(edit)
            layout.addWidget(self._muted(hint))
            layout.addWidget(self._status_label(key))
        self.cache_note = self._muted(
            f"{RESTART_NOTE} Очистка кеша: в терминале neurowave cache clear (кнопка появится позже)."
        )
        layout.addWidget(self.cache_note)
        layout.addStretch(1)
        return body

    def _build_privacy(self) -> QWidget:
        body, layout = self._section("Приватность")
        self.ai_checkbox = QCheckBox("AI-помощник")
        self.ai_checkbox.setChecked(False)
        self.ai_checkbox.setEnabled(False)
        self.ai_note = self._muted("Выключен. Голосовой диджей пока недоступен.")
        self.ai_checkbox.setToolTip(self.ai_note.text())
        layout.addWidget(self.ai_checkbox)
        layout.addWidget(self.ai_note)
        layout.addSpacing(8)
        paths = Paths.resolve()
        self.privacy_paths = [
            f"Журнал: {sanitize(str(paths.log_dir / 'neurowave.log'))}",
            f"История прослушивания: {sanitize(str(paths.database_file))}",
            f"Настройки: {sanitize(str(paths.settings_file))}",
            f"Память Франки (если включали): {sanitize(str(paths.data_dir / 'franky'))}",
        ]
        for text in self.privacy_paths:
            label = QLabel(text)
            label.setWordWrap(True)
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            layout.addWidget(label)
        factory = getattr(self._vm, "memory_control", None)
        control = factory(paths.data_dir / "franky") if callable(factory) else None
        if control is not None:
            self._memory_panel = MemoryPanel(control, self._loader)
            layout.addWidget(self._memory_panel)
        layout.addStretch(1)
        return body

    def _build_diagnostics(self) -> QWidget:
        body, layout = self._section("Диагностика")
        layout.addWidget(self._muted(f"Версия NeuroWave: {__version__}"))
        buttons = QHBoxLayout()
        self.diag_button = QPushButton("Проверить")
        self.diag_button.setObjectName("PrimaryButton")
        self.diag_button.clicked.connect(self._start_diag)
        self.copy_button = QPushButton("Скопировать отчёт")
        self.copy_button.setEnabled(False)
        self.copy_button.clicked.connect(self._copy_report)
        buttons.addWidget(self.diag_button)
        buttons.addWidget(self.copy_button)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        self.diag_status = self._muted("Проверка ещё не запускалась.")
        layout.addWidget(self.diag_status)
        self.diag_table = QTableWidget(0, 3)
        self.diag_table.setObjectName("TrackTable")
        self.diag_table.setStyleSheet("font-size: 14px;")
        self.diag_table.setHorizontalHeaderLabels(["Статус", "Проверка", "Подробности"])
        self.diag_table.verticalHeader().setVisible(False)
        self.diag_table.horizontalHeader().setStretchLastSection(True)
        self.diag_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.diag_table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.diag_table.setMinimumHeight(260)
        self.diag_table.setAccessibleName("Результаты проверок")
        layout.addWidget(self.diag_table, 1)
        return body

    def _build_about(self) -> QWidget:
        body, layout = self._section("О программе")
        layout.addWidget(QLabel(f"NeuroWave {__version__}"))
        layout.addWidget(QLabel("Лицензия проекта: MIT (файл LICENSE в репозитории)."))
        notices = QLabel("Сторонние лицензии: docs/THIRD-PARTY-NOTICES.md в репозитории проекта.")
        notices.setWordWrap(True)
        notices.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(notices)
        layout.addStretch(1)
        return body

    # --- навигация по разделам -------------------------------------------------
    @property
    def section_id(self) -> str:
        return self.section_ids[max(0, self.nav.currentRow())]

    def select_section(self, section_id: str) -> None:
        self.nav.setCurrentRow(self.section_ids.index(section_id))

    def _on_row(self, row: int) -> None:
        if row < 0:
            return
        self.stack.setCurrentIndex(row)
        self.help_text.setText({
            "general":"Меньше анимации останавливает винил, подсветку и движение Франки. Музыка продолжает играть.",
            "sound":"В Sound Lab сравните сохранённый профиль A и черновик B. Pure отключает обработку.",
            "sources":"Укажите папку с музыкой для локального источника. Возможности других источников зависят от сервиса.",
            "cache":"Задайте объём и срок хранения загруженных треков. Исходные файлы в папке музыки сохранятся.",
            "privacy":"Отзывы помогают сервису учитывать ваш выбор при подборе музыки.",
            "diagnostics":"Доля успешных проверок. Подробности и предупреждения есть в отчёте.",
            "about":"Версия приложения и сведения о сборке.",
        }.get(self.section_id,""))
        self.health.setVisible(self.section_id=="diagnostics" and bool(self._rows))
        self._maybe_start_diag()
        self._maybe_show_memory()

    def on_show(self) -> None:
        self._sync_all()
        self._request_provider()
        self._maybe_start_diag()
        self._maybe_show_memory()

    def _maybe_show_memory(self) -> None:
        if self.section_id == "privacy" and self._memory_panel is not None:
            self._memory_panel.on_show()

    def _maybe_start_diag(self) -> None:
        if self.section_id == "diagnostics" and not self._diag_started:
            self._start_diag()

    # --- значения ------------------------------------------------------------------
    def _sync_all(self) -> None:
        for key in EDITABLE:
            self._sync_control(key)
        self._render_boost()

    def _sync_control(self, key: str) -> None:
        settings = self._vm.settings_snapshot()
        if key == "reduced_motion":
            self._set_checked(self.reduced_motion, settings.reduced_motion)
        elif key == "pause_on_output_loss":
            self._set_checked(self.pause_on_loss, settings.pause_on_output_loss)
        elif key == "autoplay_wave_feedback":
            self._set_checked(self.wave_feedback, settings.autoplay_wave_feedback)
        elif key == "local_music_dir":
            raw = settings.local_music_dir
            self.local_dir_label.setText(sanitize(raw) if raw else "не выбрана")
            self.local_dir_label.setToolTip("")
            self.clear_dir_button.setEnabled(bool(raw))
        elif key == "cache_quota_gb":
            self.cache_quota.setText(f"{settings.cache_quota_gb:g}")
        elif key == "cache_ttl_days":
            self.cache_ttl.setText(str(settings.cache_ttl_days))

    @staticmethod
    def _set_checked(box: QCheckBox, value: bool) -> None:
        if box.isChecked() != value:
            box.blockSignals(True)
            box.setChecked(value)
            box.blockSignals(False)

    def _render_boost(self) -> None:
        if self._vm.settings_snapshot().boost_verified:
            text = "Громкость выше 100 %: доступна — лимитер проверен."
        else:
            text = (
                f"Громкость выше 100 %: недоступна, пока лимитер не проверен измерениями. "
                f"Сейчас предел — {SAFE_VOLUME} %."
            )
        self.boost_label.setText(text)

    # --- изменение настройки ------------------------------------------------------------
    def submit(self, key: str, raw: Any) -> None:
        """Проверить значение и отправить команду; неверное не применяется (гейт 1)."""
        value, problem = _parse(key, raw)
        if problem:
            self._set_status(key, problem, "error")
            return
        ok, message = validate_change(self._vm.settings_snapshot(), key, value)
        if not ok:
            self._set_status(key, message, "error")
            return
        sent: dict[str, int] = {}

        def send() -> None:
            sent["id"] = self._vm.update_settings({key: value})

        self._guarded("Настройки", send)
        if "id" not in sent:
            self._set_status(key, "Не удалось отправить изменение.", "error")
            self._sync_control(key)
            return
        self._pending[sent["id"]] = _Pending(key, time.monotonic() + PENDING_TIMEOUT_S)
        self._set_status(key, SAVING)

    def _edited(self, key: str) -> None:
        edit = self.cache_quota if key == "cache_quota_gb" else self.cache_ttl
        value, problem = _parse(key, edit.text())
        if problem:
            self._set_status(key, problem, "error")
            return
        if _same(getattr(self._vm.settings_snapshot(), key), value):
            if self.status_kind(key) == "error":
                self._set_status(key, "")
            return
        self.submit(key, edit.text())

    def _choose_dir(self) -> None:
        if self._pick is None:
            return
        chosen = self._pick(self._vm.settings_snapshot().local_music_dir)
        if chosen:
            self.submit("local_music_dir", chosen)

    def _open_sound_lab(self) -> None:
        if self._open_soundlab is not None:
            self._open_soundlab()

    # --- события команд --------------------------------------------------------------------
    def handle_event(self, name: str, payload: dict[str, Any]) -> bool:
        """Свои `command_done`/`command_error` (по id) — страница; чужие не трогает (False)."""
        command_id = payload.get("command_id")
        if name not in ("command_done", "command_error") or not isinstance(command_id, int):
            return False
        pending = self._pending.pop(command_id, None)
        if pending is None:
            return False
        if name == "command_error":
            text = sentence(str(payload.get("message") or "не удалось сохранить настройку"))
            self._set_status(pending.key, text, "error")
            self._sync_control(pending.key)
            return True
        if pending.key == "local_music_dir":
            self._sync_control(pending.key)
        self._unsaved.add(pending.key)
        self._request_save()
        return True

    def _request_save(self) -> None:
        if self._save is None:
            for key in self._unsaved:
                self._set_status(key, NOT_SAVED, "warning")
            self._unsaved.clear()
            return
        save = self._save
        self._saving = set(self._unsaved)
        self._loader.request(SAVE_KEY, lambda: _run_save(save), "записать настройки")

    # --- кадр ---------------------------------------------------------------------------------
    def update_state(self, snap: UiState) -> None:
        output = "авто (системный выбор)" if snap.output_id == "auto" else snap.output_name
        self._set_text(self.output_label, f"Аудиовыход: {output}")
        self._set_text(self.profile_label, f"Профиль звука: {snap.profile_name}")
        now = time.monotonic()
        expired = [cid for cid, item in self._pending.items() if item.deadline <= now]
        for cid in expired:
            item = self._pending.pop(cid)
            self._set_status(item.key, UNKNOWN_RESULT, "warning")
            self._sync_control(item.key)

    @staticmethod
    def _set_text(label: QLabel, text: str) -> None:
        if label.text() != text:
            label.setText(text)

    # --- результаты загрузчика ---------------------------------------------------------------------
    def handles(self, key: str) -> bool:
        return key in (SAVE_KEY, DOCTOR_KEY, PROVIDER_KEY, MEMORY_KEY)

    def apply(self, result: LoadResult) -> None:
        if result.key == SAVE_KEY:
            self._apply_save(result)
        elif result.key == DOCTOR_KEY:
            self._apply_doctor(result)
        elif result.key == PROVIDER_KEY:
            self._apply_provider(result)
        elif result.key == MEMORY_KEY and self._memory_panel is not None:
            self._memory_panel.apply(result)

    def _apply_save(self, result: LoadResult) -> None:
        state = result.state
        outcome: tuple[str, str] = ("error", "Не удалось записать файл настроек.")
        if state.status is PageStatus.READY and state.items:
            outcome = (str(state.items[0][0]), str(state.items[0][1]))
        saved, message = outcome
        keys = self._saving or set(self._unsaved)
        busy = {item.key for item in self._pending.values()}  # новое изменение ещё в пути: его статус не трогаем
        for key in keys - busy:
            if saved == "ok":
                if self.status(key) == SAVING:
                    self._set_status(key, SAVED, "ok")
            else:
                self._set_status(key, f"{NOT_SAVED} {message}".strip(), "error")
        if saved == "ok":
            self._unsaved -= keys
        self._saving = set()

    # --- источники ---------------------------------------------------------------------------------------
    def _request_provider(self) -> None:
        catalog = self._catalog
        if catalog is None:
            self._render_provider()
            return
        self._loader.request(
            PROVIDER_KEY,
            lambda: [
                ("", str(catalog.provider_title())),
                *((cap.title, "есть" if catalog.supports(cap) else "нет") for cap in LISTED_CAPABILITIES),
            ],
            "узнать возможности сервиса",
        )

    def _apply_provider(self, result: LoadResult) -> None:
        if result.state.status is not PageStatus.READY:
            self._provider_loaded = False
            self._render_provider()
            return
        items = [(str(a), str(b)) for a, b in result.state.items]
        self._provider_title = items[0][1]
        self._capabilities = {title: value for title, value in items[1:]}
        self._provider_loaded = True
        self._render_provider()

    def _render_provider(self) -> None:
        provider_id = self._vm.settings_snapshot().provider
        if self._provider_loaded and self._provider_title:
            text = f"Сервис: {self._provider_title} ({provider_id})"
        else:
            text = f"Сервис в настройках: {provider_id}; название сервиса неизвестно."
        self.provider_label.setText(text)
        while self.capabilities_box.count():
            item = self.capabilities_box.takeAt(0)
            widget = item.widget() if item is not None else None
            if widget is not None:
                widget.hide()  # deleteLater срабатывает позже: без hide старая строка рисуется поверх новых
                widget.setParent(None)
                widget.deleteLater()
        self.capability_labels = {}
        if self._provider_loaded:
            for title, value in self._capabilities.items():
                label = QLabel(f"{title} — {value}")
                self.capability_labels[title] = label
                self.capabilities_box.addWidget(label)
        else:
            label = self._muted("Возможности сервиса: неизвестно.")
            self.capabilities_box.addWidget(label)

    def provider_text(self) -> str:
        return self.provider_label.text()

    def capability_texts(self) -> dict[str, str]:
        return dict(self._capabilities) if self._provider_loaded else {}

    # --- диагностика -----------------------------------------------------------------------------------------
    def _start_diag(self) -> None:
        self._diag_started = True
        doctor = self._doctor
        if doctor is None:
            self.diag_status.setText("Диагностика недоступна в этой сборке окна.")
            self.diag_button.setEnabled(False)
            return
        provider = self._vm.settings_snapshot().provider
        self.diag_button.setEnabled(False)
        self.diag_status.setText("Проверяем…")
        self._restyle(self.diag_status, "")
        self._loader.request(DOCTOR_KEY, lambda: doctor_rows(doctor(provider)), "выполнить проверку")

    def _apply_doctor(self, result: LoadResult) -> None:
        self.diag_button.setEnabled(True)
        state = result.state
        if state.status is not PageStatus.READY:
            message = state.message or "Не удалось выполнить проверку"
            self.diag_status.setText(sanitize(message))
            self._restyle(self.diag_status, "error")
            return
        rows = [row for row in state.items if isinstance(row, DiagRow)]
        self._rows = rows
        self.diag_table.setRowCount(len(rows))
        for index, row in enumerate(rows):
            for column, text in enumerate(("OK" if row.ok else "!!", row.name, row.detail)):
                self.diag_table.setItem(index, column, QTableWidgetItem(sanitize(text)))
        self.diag_table.resizeColumnToContents(0)
        self.diag_table.resizeColumnToContents(1)
        good = sum(1 for row in rows if row.ok)
        self.health.setVisible(self.section_id=="diagnostics" and bool(rows))
        self.health.set_level(good/max(1,len(rows)),True)
        self.diag_status.setText(f"Проверка завершена: в порядке {good} из {len(rows)}.")
        self._restyle(self.diag_status, "" if good == len(rows) else "warning")
        self.copy_button.setEnabled(bool(rows))

    def report_text(self) -> str:
        return diagnostic_report(self._rows, __version__)

    def _copy_report(self) -> None:
        if not self._rows:
            return
        QGuiApplication.clipboard().setText(self.report_text())
        self.diag_status.setText("Отчёт скопирован в буфер обмена.")
        self._restyle(self.diag_status, "")


def _run_save(save: Callable[[], None]) -> list[tuple[str, str]]:
    """Запись в потоке загрузчика: исход — данные, текст ошибки уже безопасный."""
    try:
        save()
    except Exception as exc:
        log.debug("запись настроек не удалась: %s", type(exc).__name__)
        return [("error", save_error_text(exc))]
    return [("ok", "")]


def settings_page(
    vm: PlayerViewModel,
    guarded: Callable[[str, Callable[[], Any]], None],
    loader: Loader,
    catalog: Any = None,
    **kwargs: Any,
) -> SettingsPage:
    return SettingsPage(vm, guarded, loader, catalog, **kwargs)
