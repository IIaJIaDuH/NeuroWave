"""UI-09a B3: страница «Настройки» и диагностика (Qt offscreen), гейты 1–6 плана.

Команды идут через настоящий диспетчер; загрузчик бывает ручным (ответы приходят,
когда решает тест) и настоящим (проверка потока). Секрет и «домашний» путь не
должны попасть ни в таблицу, ни в отчёт, ни в буфер обмена.
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

pytest.importorskip("PySide6.QtWidgets", reason="нет PySide6")

from neurowave.audio import NullBackend  # noqa: E402
from neurowave.config import ConfigStore, Paths, Settings  # noqa: E402
from neurowave.dispatcher import CommandDispatcher  # noqa: E402
from neurowave.errors import ConfigError, NeuroWaveError  # noqa: E402
from neurowave.player import PlayerService  # noqa: E402
from neurowave.providers.base import Capability  # noqa: E402
from neurowave.ui.data.loader import THREAD_PREFIX, Loader  # noqa: E402
from neurowave.ui.data.settings_model import save_error_text  # noqa: E402
from neurowave.ui.navigation import SECTIONS, section  # noqa: E402
from neurowave.ui.viewmodel import PlayerViewModel  # noqa: E402
from tests.conftest import FakeAdapter  # noqa: E402
from tests.test_ui_music_pages import ManualLoader  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
UI = ROOT / "src" / "neurowave" / "ui"
SECRET = "Bearer SECRET-TOKEN-123"
TOKEN = "AQAAAAAAAAbcdefghijklmnopqrstuvwxyz0123456789"
HOME = "/home/alice-secret"


@dataclass
class Check:
    name: str
    ok: bool
    detail: str


class FakeCatalog:
    def __init__(self, supported: set[Capability] | None = None) -> None:
        self.supported = supported or set()
        self.calls: list[str] = []

    def provider_title(self) -> str:
        self.calls.append(threading.current_thread().name)
        return "Тестовый сервис"

    def supports(self, capability: Capability) -> bool:
        return capability in self.supported


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


class Rig:
    def __init__(
        self,
        tmp_path: Path,
        *,
        catalog: Any = None,
        loader: Loader | None = None,
        save: Any = "default",
        doctor: Any = None,
        pick: Any = None,
        settings: Settings | None = None,
    ) -> None:
        from neurowave.ui.app import _build_window

        backend = NullBackend()
        backend.is_running = True
        self.player = PlayerService(
            adapter=FakeAdapter(), backend=backend, settings=settings or Settings(), prefetch=False
        )
        self.vm = PlayerViewModel(self.player, dispatcher=CommandDispatcher())
        self.loader = loader if loader is not None else ManualLoader()
        self.saves: list[str] = []
        self.save_threads: list[str] = []

        def default_save() -> None:
            self.saves.append("save")
            self.save_threads.append(threading.current_thread().name)

        self.submitted: list[dict[str, Any]] = []
        original = self.vm.update_settings

        def spy(changes: Any) -> int:
            self.submitted.append(dict(changes))
            return original(changes)

        self.vm.update_settings = spy  # type: ignore[method-assign]
        self.window = _build_window(
            self.vm,
            catalog=catalog,
            loader=self.loader,
            tray_factory=lambda: None,
            save_settings=default_save if save == "default" else save,
            doctor=doctor,
            pick_directory=pick,
        )
        self.page = self.window._settings
        self._gate: threading.Event | None = None

    def open(self, section_id: str | None = None) -> None:
        self.window._nav_buttons["settings"].click()
        if section_id is not None:
            self.page.select_section(section_id)
        self.window._drain_pages()

    def hold(self) -> None:
        gate = threading.Event()
        started = threading.Event()

        def blocker() -> None:
            started.set()
            gate.wait(5)

        self.vm.dispatcher.submit("blocker", blocker)
        assert started.wait(2)
        self._gate = gate

    def release(self) -> None:
        assert self._gate is not None
        self._gate.set()
        self._gate = None
        self.settle()

    def settle(self) -> None:
        assert self.vm.dispatcher.wait_idle(3)
        self.window._refresh()

    def flush(self) -> None:
        self.loader.flush()  # type: ignore[attr-defined]
        self.window._drain_pages()

    def wait(self, condition: Any, timeout: float = 3.0) -> None:
        from PySide6.QtWidgets import QApplication

        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.window._refresh()
            self.window._drain_pages()
            QApplication.processEvents()
            if condition():
                return
            time.sleep(0.01)
        raise AssertionError("условие не наступило")

    def close(self) -> None:
        if self._gate is not None:
            self._gate.set()
        self.window.close()
        self.vm.close()
        self.loader.close()


@pytest.fixture
def make(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("NEUROWAVE_HOME", str(tmp_path))
    monkeypatch.setenv("NEUROWAVE_KEYRING", "off")
    monkeypatch.setenv("HOME", HOME)
    created: list[Rig] = []

    def build(**kwargs: Any) -> Rig:
        rig = Rig(tmp_path, **kwargs)
        created.append(rig)
        return rig

    yield build
    for rig in created:
        rig.close()


def all_text(widget: Any) -> str:
    from PySide6.QtWidgets import QCheckBox, QLabel, QLineEdit, QPushButton, QTableWidget

    parts = [label.text() for label in widget.findChildren(QLabel)]
    parts += [box.text() for box in widget.findChildren(QCheckBox)]
    parts += [edit.text() for edit in widget.findChildren(QLineEdit)]
    parts += [button.text() for button in widget.findChildren(QPushButton)]
    for table in widget.findChildren(QTableWidget):
        for row in range(table.rowCount()):
            for column in range(table.columnCount()):
                item = table.item(row, column)
                parts.append(item.text() if item is not None else "")
    return "\n".join(parts)


# --- навигация и состав --------------------------------------------------------
def test_settings_section_is_ready_and_has_no_stage_stub(make) -> None:
    assert section("settings").ready is True
    rig = make()
    rig.open()
    page = rig.window._pages.currentWidget()
    assert rig.window._pages.indexOf(rig.page.widget) == rig.window._pages.currentIndex()
    assert "UI-09" not in all_text(page)
    assert "Раздел появится" not in all_text(page)
    assert rig.page.section_ids == ["general", "sound", "sources", "cache", "privacy", "diagnostics", "about"]
    assert [item.id for item in SECTIONS if item.id == "settings"] == ["settings"]


def test_general_section_defaults_and_disabled_choices(make) -> None:
    rig = make(settings=Settings(reduced_motion=True, autoplay_wave_feedback=False))
    rig.open("general")
    page = rig.page
    assert page.reduced_motion.isChecked() is True
    assert page.wave_feedback.isChecked() is False
    assert page.language.isEnabled() is False
    assert "Русский" in page.language.currentText()
    assert page.language_note.text()  # причина видна
    assert page.ai_checkbox.isEnabled() is False and page.ai_checkbox.isChecked() is False
    assert "недоступен" in page.ai_note.text() and "UI-08" not in page.ai_note.text()


# --- гейт 6: close-to-tray переехал на страницу -----------------------------------
def test_close_to_tray_option_lives_on_settings_page(make) -> None:
    from neurowave.ui.components.app_tray import CloseToTrayOption

    rig = make()
    option = rig.window._close_option
    assert isinstance(option, CloseToTrayOption)
    assert rig.page.widget.isAncestorOf(option)
    rig.open("general")
    # Трея в тесте нет (tray_factory → None): флажок выключен, причина видна; выбор не затирается.
    assert option.checkbox.isEnabled() is False and option.note.text()
    assert rig.window._prefs.close_to_tray is False


def test_pause_on_output_loss_is_on_by_default_and_can_be_switched_off(make) -> None:
    rig = make()
    rig.open("sound")
    assert rig.page.pause_on_loss.isChecked()
    rig.page.pause_on_loss.setChecked(False)
    rig.settle()
    rig.flush()
    assert rig.player.settings.pause_on_output_loss is False
    assert rig.page.status("pause_on_output_loss") == "Сохранено"


# --- гейт 1: успех только после command_done и записи ----------------------------
def test_success_only_after_command_done_and_disk_write(make) -> None:
    rig = make()
    rig.open("general")
    rig.hold()
    rig.page.reduced_motion.setChecked(True)
    assert rig.page.status("reduced_motion") == "Сохраняем…"
    rig.window._refresh()
    assert rig.page.status("reduced_motion") == "Сохраняем…"
    assert rig.player.settings.reduced_motion is False  # команда ещё не выполнялась
    rig.release()  # command_done получен
    assert rig.player.settings.reduced_motion is True
    assert rig.page.status("reduced_motion") == "Сохраняем…"  # записи на диск ещё не было
    assert rig.saves == []
    rig.flush()
    assert rig.saves == ["save"]
    assert rig.page.status("reduced_motion") == "Сохранено"
    assert rig.page.status_kind("reduced_motion") == "ok"


def test_foreign_command_done_does_not_confirm_setting(make) -> None:
    rig = make()
    rig.open("general")
    rig.hold()
    rig.page.wave_feedback.setChecked(False)
    # Чужая команда с другим id: страница обязана ждать именно свой id.
    rig.page.handle_event("command_done", {"command": "settings", "command_id": 10_000})
    assert rig.page.status("autoplay_wave_feedback") == "Сохраняем…"
    rig.release()
    rig.flush()
    assert rig.page.status("autoplay_wave_feedback") == "Сохранено"


@pytest.mark.parametrize(
    ("key", "raw", "fragment"),
    [
        ("cache_quota_gb", "-1", "отрицательной"),
        ("cache_quota_gb", "много", "число"),
        ("cache_quota_gb", "nan", "Некорректное значение"),
        ("cache_ttl_days", "-5", "отрицательным"),
        ("cache_ttl_days", "1.5", "целое"),
        ("cache_ttl_days", "", "целое"),
    ],
)
def test_invalid_value_is_not_applied_and_error_is_next_to_field(make, key: str, raw: str, fragment: str) -> None:
    rig = make()
    rig.open("cache")
    before = rig.player.settings.to_dict()
    rig.page.submit(key, raw)
    rig.settle()
    assert rig.submitted == []  # в диспетчер даже не ушло
    assert rig.player.settings.to_dict() == before
    assert rig.page.status_kind(key) == "error"
    assert fragment in rig.page.status(key)
    assert rig.saves == []


def test_valid_cache_values_are_applied_and_saved(make) -> None:
    rig = make()
    rig.open("cache")
    rig.page.submit("cache_quota_gb", "3,5")
    rig.page.submit("cache_ttl_days", "14")
    rig.settle()
    rig.flush()
    assert rig.player.settings.cache_quota_gb == 3.5
    assert rig.player.settings.cache_ttl_days == 14
    assert rig.page.status("cache_quota_gb") == "Сохранено"
    assert rig.page.status("cache_ttl_days") == "Сохранено"
    assert "перезапуск" in rig.page.cache_note.text()


@pytest.mark.parametrize("failure", [ConfigError(f"Некорректное значение {SECRET}"), RuntimeError(SECRET)])
def test_command_error_is_safe_and_reverts_the_control(make, failure: Exception) -> None:
    rig = make()
    rig.open("general")

    def boom(changes: Any) -> Any:
        raise failure

    rig.player.update_settings = boom  # type: ignore[method-assign]
    rig.page.reduced_motion.setChecked(True)
    rig.settle()
    assert rig.page.status_kind("reduced_motion") == "error"
    assert rig.page.status("reduced_motion") != "Сохранено"
    assert "SECRET" not in all_text(rig.window)
    assert rig.page.reduced_motion.isChecked() is False  # вернулось к действительному значению
    assert rig.saves == []


# --- гейт 2: запись на диск в потоке загрузчика, сразу ------------------------------
def test_settings_are_written_right_away_in_loader_thread(make, tmp_path) -> None:
    paths = Paths.resolve({"NEUROWAVE_HOME": str(tmp_path)})
    store = ConfigStore(paths)
    state: dict[str, Any] = {}
    threads: list[str] = []

    def save() -> None:
        threads.append(threading.current_thread().name)
        state["baseline"] = store.save_changes(rig.player.settings, state["baseline"], strict=True)

    rig = make(loader=Loader(max_workers=2), save=save)
    state["baseline"] = rig.player.settings.to_dict()
    rig.open("cache")
    rig.page.submit("cache_ttl_days", "21")
    rig.wait(lambda: rig.page.status("cache_ttl_days") == "Сохранено")
    assert json.loads(paths.settings_file.read_text(encoding="utf-8"))["cache_ttl_days"] == 21
    assert threads and all(name.startswith(THREAD_PREFIX) for name in threads)
    assert threading.current_thread().name not in threads


def test_write_failure_is_visible_and_never_reports_saved(make) -> None:
    def save() -> None:
        raise OSError(f"{HOME}/.config/neurowave/config.json: {SECRET}")

    rig = make(save=save)
    rig.open("general")
    rig.page.reduced_motion.setChecked(True)
    rig.settle()
    rig.flush()
    text = rig.page.status("reduced_motion")
    assert rig.page.status_kind("reduced_motion") == "error"
    assert "Сохранено" not in text and "не записано" in text
    assert "SECRET" not in all_text(rig.window) and "alice-secret" not in all_text(rig.window)
    assert rig.player.settings.reduced_motion is True  # применено в памяти


def test_without_save_callback_success_is_not_claimed(make) -> None:
    rig = make(save=None)
    rig.open("general")
    rig.page.reduced_motion.setChecked(True)
    rig.settle()
    rig.flush()
    assert rig.page.status("reduced_motion") != "Сохранено"
    assert "не записано" in rig.page.status("reduced_motion")


# --- гейт 5: повреждённый config.json -----------------------------------------------
def test_corrupt_config_is_not_rewritten_from_window(make, tmp_path) -> None:
    paths = Paths.resolve({"NEUROWAVE_HOME": str(tmp_path)}).ensure()
    paths.settings_file.write_text("{не json", encoding="utf-8")
    before = hashlib.sha256(paths.settings_file.read_bytes()).hexdigest()
    store = ConfigStore(paths)
    state: dict[str, Any] = {}

    def save() -> None:
        state["baseline"] = store.save_changes(rig.player.settings, state["baseline"], strict=True)

    rig = make(save=save)
    state["baseline"] = rig.player.settings.to_dict()
    rig.open("general")
    rig.page.reduced_motion.setChecked(True)
    rig.settle()
    rig.flush()
    assert hashlib.sha256(paths.settings_file.read_bytes()).hexdigest() == before
    assert rig.page.status_kind("reduced_motion") == "error"
    assert "не будет перезаписан" in rig.page.status("reduced_motion")
    assert "Сохранено" not in rig.page.status("reduced_motion")
    assert str(tmp_path) not in rig.page.status("reduced_motion")
    assert rig.player.settings.reduced_motion is True  # изменение осталось в памяти


def test_save_error_text_is_safe() -> None:
    assert save_error_text(OSError(f"{HOME}/x {SECRET}"), HOME) == "Не удалось записать файл настроек."
    assert save_error_text(ConfigError(f"Файл {HOME}/c.json повреждён"), HOME) == "Файл ~/c.json повреждён"
    assert HOME not in save_error_text(ConfigError(f"{HOME}"), HOME)


# --- источники, звук: ничего выдуманного (гейт 4) -------------------------------------
def test_sources_unknown_without_catalog_and_known_with_it(make) -> None:
    rig = make(catalog=None)
    rig.open("sources")
    rig.flush()
    assert "неизвестно" in rig.page.provider_text().lower()
    assert "не выбрана" in rig.page.local_dir_label.text().lower()
    assert "neurowave login" in all_text(rig.page.widget) and "neurowave logout" in all_text(rig.page.widget)

    catalog = FakeCatalog({Capability.CATALOG, Capability.PLAYLISTS})
    other = make(catalog=catalog, loader=ManualLoader(auto=True))
    other.open("sources")
    text = other.page.provider_text()
    assert "Тестовый сервис" in text
    assert other.page.capability_texts() == {
        "каталог и поиск": "есть",
        "библиотека и лайки": "нет",
        "плейлисты": "есть",
        "персональный поток": "нет",
    }
    assert catalog.calls


def test_catalog_is_asked_only_from_loader_thread(make) -> None:
    catalog = FakeCatalog({Capability.CATALOG})
    rig = make(catalog=catalog, loader=Loader(max_workers=1))
    assert catalog.calls == []
    rig.open("sources")
    rig.wait(lambda: bool(rig.page.capability_texts()))
    assert catalog.calls and all(name.startswith(THREAD_PREFIX) for name in catalog.calls)


def test_sound_section_shows_state_and_boost_reason(make) -> None:
    rig = make()
    rig.open("sound")
    rig.window._refresh()
    text = all_text(rig.page.widget)
    assert "Без обработки" in text
    assert "недоступна" in rig.page.boost_label.text() and "лимитер" in rig.page.boost_label.text()
    verified = make(settings=Settings(boost_verified=True))
    verified.open("sound")
    assert "доступна" in verified.page.boost_label.text()
    assert "недоступна" not in verified.page.boost_label.text()


def test_open_soundlab_link_switches_section(make) -> None:
    rig = make()
    rig.open("sound")
    rig.page.soundlab_button.click()
    assert rig.window._nav_buttons["soundlab"].isChecked()


# --- выбор каталога ----------------------------------------------------------------
def test_directory_picker_applies_chosen_folder_and_cancel_does_nothing(make) -> None:
    answers = ["/music/lib", ""]
    starts: list[str] = []

    def pick(start: str) -> str:
        starts.append(start)
        return answers.pop(0)

    rig = make(pick=pick)
    rig.open("sources")
    rig.page.choose_dir_button.click()
    rig.settle()
    rig.flush()
    assert rig.player.settings.local_music_dir == "/music/lib"
    assert "/music/lib" in rig.page.local_dir_label.text()
    assert rig.page.status("local_music_dir") == "Сохранено"
    count = len(rig.submitted)
    rig.page.choose_dir_button.click()  # отмена диалога
    rig.settle()
    assert len(rig.submitted) == count
    assert starts[0] == "" and starts[1] == "/music/lib"


def test_local_dir_label_hides_home_prefix(make) -> None:
    rig = make(settings=Settings(local_music_dir=f"{HOME}/Music"))
    rig.open("sources")
    assert rig.page.local_dir_label.text() == "~/Music"


def test_clear_local_dir(make) -> None:
    rig = make(settings=Settings(local_music_dir="/music/lib"))
    rig.open("sources")
    rig.page.clear_dir_button.click()
    rig.settle()
    assert rig.player.settings.local_music_dir == ""


# --- приватность ---------------------------------------------------------------------
def test_privacy_paths_use_tilde(make, monkeypatch) -> None:
    monkeypatch.delenv("NEUROWAVE_HOME", raising=False)
    monkeypatch.delenv("XDG_STATE_HOME", raising=False)
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    rig = make()
    rig.open("privacy")
    text = all_text(rig.page.widget)
    assert "~/.local/state/neurowave" in text or "~/.local/share/neurowave" in text
    assert "alice-secret" not in text


# --- гейт 3: диагностика ---------------------------------------------------------------
def _doctor(calls: list[tuple[Any, str]]) -> Any:
    def run(provider: Any) -> list[Check]:
        calls.append((provider, threading.current_thread().name))
        return [
            Check("Python ≥ 3.10", True, "3.12.1"),
            Check("Каталоги XDG", True, f"{HOME}/.config · журнал: {HOME}/.local/state/neurowave/neurowave.log"),
            Check("Токен", True, f"token=abc {TOKEN} Authorization: {SECRET}"),
            Check("mpv", False, "sudo apt install mpv"),
        ]

    return run


def test_doctor_runs_only_in_loader_thread_and_on_demand(make) -> None:
    calls: list[tuple[Any, str]] = []
    rig = make(doctor=_doctor(calls), loader=Loader(max_workers=2))
    rig.open()  # на первом показе страницы (раздел «Основное») диагностика не нужна
    rig.window._refresh()
    assert calls == []
    rig.page.select_section("diagnostics")  # первый показ раздела
    rig.wait(lambda: rig.page.diag_table.rowCount() == 4)
    assert len(calls) == 1
    assert calls[0][1].startswith(THREAD_PREFIX) and calls[0][1] != threading.current_thread().name
    assert calls[0][0] == "yandex"
    rig.page.select_section("about")
    rig.page.select_section("diagnostics")
    assert len(calls) == 1  # повторно сама не запускается
    rig.page.diag_button.click()
    rig.wait(lambda: len(calls) == 2 and rig.page.diag_button.isEnabled())


def test_diagnostics_table_report_and_clipboard_hide_home_and_secrets(make) -> None:
    from PySide6.QtGui import QGuiApplication

    calls: list[tuple[Any, str]] = []
    rig = make(doctor=_doctor(calls), loader=ManualLoader(auto=True))
    rig.open("diagnostics")
    assert rig.page.diag_table.rowCount() == 4
    cells = all_text(rig.page.diag_table)
    marks = [rig.page.diag_table.item(row, 0).text() for row in range(4)]
    assert marks == ["OK", "OK", "OK", "!!"]
    rig.page.copy_button.click()
    clip = QGuiApplication.clipboard().text()
    report = rig.page.report_text()
    for blob in (cells, clip, report, all_text(rig.window)):
        assert "alice-secret" not in blob
        assert TOKEN not in blob and "SECRET" not in blob
        assert "/home/" not in blob
    assert clip == report
    assert clip.splitlines()[0].startswith("NeuroWave ")
    assert "[!!] mpv — sudo apt install mpv" in clip
    assert "~/.config" in clip
    assert rig.page.diag_status.text()


def test_doctor_failure_is_safe_and_copy_is_disabled(make) -> None:
    def broken(provider: Any) -> list[Check]:
        raise NeuroWaveError(f"{SECRET} {HOME}")

    rig = make(doctor=broken, loader=ManualLoader(auto=True))
    rig.open("diagnostics")
    assert rig.page.diag_table.rowCount() == 0
    assert rig.page.copy_button.isEnabled() is False
    assert rig.page.diag_button.isEnabled() is True
    assert "SECRET" not in all_text(rig.window) and "alice-secret" not in all_text(rig.window)
    assert rig.page.diag_status.text()


def test_about_section_texts(make) -> None:
    from neurowave import __version__

    rig = make()
    rig.open("about")
    text = all_text(rig.page.widget)
    assert __version__ in text
    assert "THIRD-PARTY-NOTICES.md" in text
    assert "MIT" in text


# --- проводка --------------------------------------------------------------------------
def test_cmd_app_passes_strict_save_hook(monkeypatch) -> None:
    import neurowave.ui.app as app_module
    from neurowave.cli_commands import playback

    seen: dict[str, Any] = {}
    player = SimpleNamespace(open_session=lambda: None, close=lambda: None)
    monkeypatch.setattr(playback, "_build_player", lambda args, ctx: player)
    monkeypatch.setattr(app_module, "is_available", lambda: (True, ""))

    def fake_run(p: Any, catalog: Any = None, save_settings: Any = None, mpris: bool = False) -> int:
        seen["save"] = save_settings
        return 0

    monkeypatch.setattr(app_module, "run_window", fake_run)
    calls: list[dict[str, Any]] = []
    ctx = SimpleNamespace(
        adapter=FakeAdapter(), router=None, db=None, save_settings=lambda **kw: calls.append(kw)
    )
    assert playback._cmd_app(SimpleNamespace(), ctx) == 0
    assert calls == [{}]  # выход из app: прежняя нестрогая запись
    seen["save"]()
    assert calls == [{}, {"strict": True}]


# --- архитектура ---------------------------------------------------------------------------
def test_doctor_is_referenced_only_inside_loader_job() -> None:
    offenders: list[str] = []
    for path in sorted(UI.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        parents: dict[int, ast.AST] = {}
        for node in ast.walk(tree):
            for child in ast.iter_child_nodes(node):
                parents[id(child)] = node
        for node in ast.walk(tree):
            hit = (
                (isinstance(node, ast.ImportFrom) and any(a.name == "collect_doctor" for a in node.names))
                or (isinstance(node, ast.Name) and node.id == "collect_doctor")
                or (isinstance(node, ast.Attribute) and node.attr == "collect_doctor")
            )
            if not hit:
                continue
            owner: ast.AST | None = parents.get(id(node))
            while owner is not None and not isinstance(owner, ast.FunctionDef):
                owner = parents.get(id(owner))
            if owner is None or owner.name != "_run_doctor":  # type: ignore[attr-defined]
                offenders.append(f"{path.name}:{node.lineno}")
    assert offenders == []


def test_settings_page_does_not_import_cli_or_touch_player() -> None:
    source = (UI / "pages" / "settings.py").read_text(encoding="utf-8")
    assert "cli_commands" not in source
    assert "collect_doctor" not in source
    assert "QFileDialog" not in source  # диалог приходит снаружи (инъекция)
    from tests.test_ui_music_pages import _catalog_access_outside_loader

    assert _catalog_access_outside_loader(UI / "pages" / "settings.py") == []
