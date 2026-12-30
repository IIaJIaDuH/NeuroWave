"""Раздел Sound Lab (UI-03, B3/B4), Qt offscreen: гейты 1–5 плана.

Команды идут через настоящий диспетчер. Чтобы увидеть состояние «ещё не
подтверждено», перед командой в очередь ставится блокирующая заглушка: пока
она держит рабочий поток, `command_done` не приходит.
"""

from __future__ import annotations

import os
import threading
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

pytest.importorskip("PySide6.QtWidgets", reason="нет PySide6")

from neurowave.audio import NullBackend  # noqa: E402
from neurowave.audio.dsp_controller import DspController  # noqa: E402
from neurowave.audio.dsp_profiles import BUILTIN_PROFILES, AudioProfile, EqBand  # noqa: E402
from neurowave.config import Settings  # noqa: E402
from neurowave.dispatcher import CommandDispatcher  # noqa: E402
from neurowave.errors import PlayerError  # noqa: E402
from neurowave.player import PlayerService  # noqa: E402
from neurowave.ui.components.dsp_status import dsp_status_text  # noqa: E402
from neurowave.ui.components.eq_graph import CAPTION  # noqa: E402
from neurowave.ui.data.eq_curve import log_frequencies, peak_gain_db, profile_response_db  # noqa: E402
from neurowave.ui.viewmodel import PlayerViewModel, UiState  # noqa: E402
from tests.conftest import FakeAdapter  # noqa: E402


class RefusingBackend(NullBackend):
    """mpv, который не принимает фильтры с усилением 7 дБ."""

    def set_audio_filter(self, graph: str) -> None:
        if "g=7" in graph:
            raise PlayerError("mpv отказал")
        super().set_audio_filter(graph)


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication

    yield QApplication.instance() or QApplication([])


class Lab:
    """Окно с настоящим диспетчером и ручным удержанием очереди."""

    def __init__(self, qapp, backend: NullBackend | None = None, confirm=None) -> None:
        from neurowave.ui.app import _build_window
        import neurowave.ui.pages.soundlab as page_module

        self.backend = backend or NullBackend()
        self.backend.is_running = True
        self.player = PlayerService(adapter=FakeAdapter(), backend=self.backend, settings=Settings(), prefetch=False)
        self.vm = PlayerViewModel(self.player, dispatcher=CommandDispatcher())
        self.confirm_answers: list[str] = []
        self.answer = True

        def ask(text: str) -> bool:
            self.confirm_answers.append(text)
            return self.answer

        original = page_module.soundlab_page
        page_module.soundlab_page = lambda vm, confirm=None: original(vm, confirm=ask)  # type: ignore[assignment]
        try:
            self.window = _build_window(self.vm)
        finally:
            page_module.soundlab_page = original  # type: ignore[assignment]
        self.window._nav_buttons["soundlab"].click()
        self.page = self.window._soundlab
        self.editor = self.page.editor
        self._gate: threading.Event | None = None

    # --- управление очередью --------------------------------------------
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

    def close(self) -> None:
        if self._gate is not None:
            self._gate.set()
        self.window.close()
        self.vm.close()

    # --- чтение ----------------------------------------------------------
    def editor_text(self) -> str:
        return self.editor.status.text()

    def ab_text(self) -> str:
        return self.page.ab_status.text()


@pytest.fixture
def lab(qapp):
    created: list[Lab] = []

    def build(backend: NullBackend | None = None) -> Lab:
        item = Lab(qapp, backend)
        created.append(item)
        return item

    yield build
    for item in created:
        item.close()


def _name_and_id(lab: Lab, name: str, profile_id: str) -> None:
    lab.editor.name_edit.setText(name)
    lab.editor.id_edit.setText(profile_id)


# --- гейт 1: успех только после command_done ------------------------------
def test_save_success_only_after_command_done(lab) -> None:
    item = lab()
    _name_and_id(item, "Свой", "my-one")
    item.hold()
    item.editor.on_save()
    item.window._refresh()
    assert item.editor_text() == "Сохраняем…"
    assert "Сохранено" not in item.editor_text()
    assert len(item.editor.pending_ids) == 1
    item.release()
    assert item.editor_text().startswith("Сохранено: my-one")
    assert not item.editor.pending_ids
    assert "my-one" in {item_id for item_id, _n, _b in item.vm.profiles()}


def test_save_error_shows_safe_text_and_no_success(lab) -> None:
    item = lab()
    _name_and_id(item, "Свой", "my-two")

    def boom(_profile: AudioProfile) -> None:
        raise ValueError("token=SECRET123 /home/user/.config")

    item.player.save_profile = boom  # type: ignore[method-assign]
    item.editor.on_save()
    item.settle()
    text = item.editor_text()
    assert text.startswith("Не сохранено")
    assert "SECRET123" not in text and "/home/user" not in text and "ValueError" not in text
    assert "Сохранено" not in text.replace("Не сохранено", "")


def test_save_error_with_our_text_is_shown(lab) -> None:
    item = lab()
    _name_and_id(item, "Свой", "my-three")

    def boom(_profile: AudioProfile) -> None:
        raise PlayerError("диск переполнен")

    item.player.save_profile = boom  # type: ignore[method-assign]
    item.editor.on_save()
    item.settle()
    assert "диск переполнен" in item.editor_text()


def test_delete_asks_confirmation_and_reports_after_done(lab) -> None:
    item = lab()
    item.player.save_profile(AudioProfile(id="gone", name="Уйдёт"))
    item.editor.fill_list(select="gone")
    item.editor.load_profile("gone")
    assert item.editor._selected == "gone"
    item.answer = False
    item.editor.on_delete()
    assert item.confirm_answers and not item.editor.pending_ids
    assert item.vm.dispatcher.stats["submitted"] == 0
    item.answer = True
    item.hold()
    item.editor.on_delete()
    assert item.editor_text() == "Удаляем…"
    item.release()
    assert item.editor_text() == "Удалено: gone"
    assert "gone" not in {item_id for item_id, _n, _b in item.vm.profiles()}


def test_delete_error_is_safe(lab) -> None:
    item = lab()
    item.player.save_profile(AudioProfile(id="keep", name="Остаётся"))
    item.editor.fill_list(select="keep")
    item.editor.load_profile("keep")

    def boom(_profile_id: str) -> bool:
        raise OSError("password=hunter2")

    item.player.delete_profile = boom  # type: ignore[method-assign]
    item.editor.on_delete()
    item.settle()
    text = item.editor_text()
    assert text.startswith("Не удалено") and "hunter2" not in text and "OSError" not in text
    assert "keep" in {item_id for item_id, _n, _b in item.vm.profiles()}


def test_apply_saved_profile_success_only_after_done_and_persists(lab) -> None:
    item = lab()
    item.editor.load_profile("hifi")
    item.hold()
    item.editor.on_apply()
    item.window._refresh()
    assert item.editor_text() == "Применяем…"
    item.release()
    assert item.editor_text() == f"Применено: «{BUILTIN_PROFILES['hifi'].name}»"
    assert item.player.settings.dsp_profile == "hifi"


def test_apply_unsaved_draft_does_not_persist_and_says_so(lab) -> None:
    item = lab()
    item.editor.load_profile("hifi")
    item.editor.preamp.setValue(-3.0)  # правка: больше не равен встроенному
    item.hold()
    item.editor.on_apply()
    item.window._refresh()
    assert "Применено" not in item.editor_text()
    item.release()
    text = item.editor_text()
    assert text.startswith("Применено без сохранения: после перезапуска вернётся «")
    assert "Без обработки" in text and text.endswith("Сохраните профиль, чтобы оставить.")
    assert item.player.settings.dsp_profile == "flat"


def test_apply_error_is_shown_without_success(lab) -> None:
    item = lab()

    def boom(_profile: object) -> None:
        raise RuntimeError("secret-path")

    item.player.set_dsp_profile = boom  # type: ignore[method-assign]
    item.editor.on_apply()
    item.settle()
    text = item.editor_text()
    assert text.startswith("Не применено") and "secret-path" not in text


def test_foreign_command_done_does_not_confirm(lab) -> None:
    item = lab()
    _name_and_id(item, "Свой", "my-four")
    item.hold()
    item.editor.on_save()
    item.page.handle_event("command_done", {"command": "save-profile", "command_id": 999_999})
    assert item.editor_text() == "Сохраняем…"
    item.release()
    assert item.editor_text().startswith("Сохранено")


def test_command_without_answer_expires_to_unknown_not_success(lab) -> None:
    item = lab()
    _name_and_id(item, "Свой", "my-five")
    item.hold()
    item.editor.on_save()
    item.editor.expire_pending(time.monotonic() + 3600)
    assert item.editor_text().startswith("Результат неизвестен")
    assert not item.editor.pending_ids
    item.release()
    assert "Сохранено" not in item.editor_text()


# --- гейт 2: предпросмотр не пишет настройки -----------------------------
def test_ab_preview_does_not_touch_settings_and_restart_restores(lab) -> None:
    item = lab()
    item.player.settings.dsp_profile = "hifi"
    item.editor.load_profile("night")
    item.editor.preamp.setValue(-2.0)
    item.page.switch("B")
    item.settle()
    assert item.page.view == "B"
    assert item.player.settings.dsp_profile == "hifi"
    backend = NullBackend()
    backend.is_running = True
    restarted = DspController(backend, settings=item.player.settings).sync()
    assert restarted.profile is not None and restarted.profile.id == "hifi"


# --- гейт 3: панель состояния ---------------------------------------------
def _snap(**kwargs: object) -> UiState:
    base: dict[str, object] = {"profile_name": "Hi-Fi: ровно", "profile_mode": "enhanced", "status": "playing"}
    base.update(kwargs)
    return UiState(**base)  # type: ignore[arg-type]


def test_panel_confirmed() -> None:
    text, kind = dsp_status_text(_snap(dsp_confirmed=True))
    assert text == "Сейчас: «Hi-Fi: ровно» · Enhanced · подтверждено mpv" and kind == "ok"


def test_panel_waiting_for_playback() -> None:
    text, _ = dsp_status_text(_snap(status="idle"))
    assert text == "Сейчас: «Hi-Fi: ровно» · Enhanced · ждёт старта воспроизведения"


def test_panel_not_confirmed_while_playing() -> None:
    text, _ = dsp_status_text(_snap(status="playing"))
    assert text.endswith("не подтверждено")


def test_panel_fallback_names_reason_and_current_profile() -> None:
    text, kind = dsp_status_text(
        _snap(dsp_confirmed=True, dsp_fallback=True, dsp_requested="x", dsp_reason="mpv отказал", profile_name="Ночь")
    )
    assert text == "Не применилось: mpv отказал. Сейчас стоит «Ночь»" and kind == "warning"


def test_panel_unknown_is_not_pure() -> None:
    text, kind = dsp_status_text(
        _snap(dsp_fallback=True, dsp_unknown=True, profile_mode="pure", profile_name="Без обработки", dsp_reason="сбой")
    )
    assert text.startswith("Состояние цепи неизвестно") and "Pure" not in text and kind == "unknown"


def test_panel_colors_use_theme_object_names(lab) -> None:
    item = lab()
    panel = item.page.panel
    panel.update_state(_snap(dsp_confirmed=True, dsp_fallback=True, dsp_reason="r"))
    assert panel.label.objectName() == "Warning"
    panel.update_state(_snap(dsp_fallback=True, dsp_unknown=True))
    assert panel.label.objectName() == "StatusError"
    panel.update_state(_snap(dsp_confirmed=True))
    assert panel.label.objectName() == ""


def test_soundlab_reflows_to_viewport_after_live_resize(lab, qapp) -> None:
    item = lab()
    item.window.show()
    for width, height in (
        (1440, 900),
        (900, 600),
        (1180, 720),
        (1320, 750),
        (1380, 740),
        (1420, 790),
        (1550, 850),
        (1366, 768),
    ):
        item.window.resize(width, height)
        qapp.processEvents()
        qapp.processEvents()
        area = item.page.widget
        assert area.horizontalScrollBar().maximum() == 0
        assert area.widget().width() <= area.viewport().width()


def test_panel_shows_real_fallback_after_refused_apply(lab) -> None:
    item = lab(RefusingBackend())
    item.editor.load_profile("hifi")
    item.page.editor.bands.setRowCount(0)
    item.editor.add_row(EqBand(kind="peaking", frequency_hz=1000.0, gain_db=7.0, q=1.0))
    item.editor.on_apply()
    item.settle()
    item.window._refresh()
    assert item.page.panel.label.text().startswith("Не применилось: ")
    assert "Применено" not in item.editor_text()
    assert item.editor_text().startswith("Не применилось")


# --- гейт 4: график и оговорка --------------------------------------------
def test_graph_is_captioned_as_calculation(lab) -> None:
    from PySide6.QtWidgets import QLabel

    item = lab()
    assert CAPTION == "Расчётная АЧХ — не измерение"
    assert any(label.text() == CAPTION for label in item.page.widget.findChildren(QLabel))
    assert item.page.graph.toolTip() == CAPTION


def test_graph_redraws_on_field_edit_without_timers(lab) -> None:
    item = lab()
    item.editor.load_profile("hifi")
    item.editor.bands.setRowCount(0)
    item.editor.add_row(EqBand(kind="peaking", frequency_hz=1000.0, gain_db=0.0, q=1.0))
    before = peak_gain_db(item.page.graph.draft_curve)
    item.editor.bands.cellWidget(0, 2).setValue(6.0)
    after = peak_gain_db(item.page.graph.draft_curve)
    assert before == pytest.approx(0.0, abs=0.01) and after == pytest.approx(6.0, abs=0.2)
    item.editor.preamp.setValue(-6.0)
    assert peak_gain_db(item.page.graph.draft_curve) == pytest.approx(0.0, abs=0.2)
    assert item.page.graph.reference_curve  # пунктир A на месте


def test_graph_paints_offscreen(lab) -> None:
    item = lab()
    image = item.page.graph.grab().toImage()
    assert not image.isNull() and image.width() > 100 and image.height() > 100


def test_level_match_sets_preamp_and_states_the_caveat(lab) -> None:
    item = lab()
    item.player.settings.dsp_profile = "bluetooth"
    item.page._a = item.vm.baseline_profile()
    item.editor.load_profile("hifi")
    item.editor.bands.setRowCount(0)
    item.editor.add_row(EqBand(kind="peaking", frequency_hz=1000.0, gain_db=9.0, q=1.0))
    item.page.match_button.click()
    note = item.page.match_note.text()
    assert "оценка по расчёту" in note and "не гарантия отсутствия клиппинга" in note
    freqs = log_frequencies(128)
    peak_a = peak_gain_db(profile_response_db(item.page.reference, freqs))
    peak_b = peak_gain_db(profile_response_db(item.editor.curve_profile(), freqs))
    assert peak_b == pytest.approx(peak_a, abs=0.1)


# --- A/B и откат -------------------------------------------------------------
def test_ab_buttons_call_preview_profile_with_the_right_profile(lab, monkeypatch) -> None:
    item = lab()
    calls: list[AudioProfile] = []
    original = item.vm.preview_profile
    monkeypatch.setattr(item.vm, "preview_profile", lambda profile: calls.append(profile) or original(profile))
    item.editor.load_profile("night")
    item.editor.preamp.setValue(-1.5)
    draft = item.editor.collect()
    item.hold()
    item.page.b_button.click()
    assert calls == [draft]
    assert item.ab_text() == "Переключаем…"
    item.release()
    assert item.page.view == "B" and item.page.b_button.isChecked()
    assert item.ab_text().startswith("Слушаете B")
    item.page.a_button.click()
    assert calls[-1] == item.page.reference
    item.settle()
    assert item.page.view == "A" and item.ab_text().startswith("Слушаете A")


def test_ab_invalid_draft_is_reported_without_command(lab) -> None:
    item = lab()
    item.editor.name_edit.setText("  ")
    item.page.b_button.click()
    assert item.ab_text().startswith("Проверьте параметры")
    assert item.vm.dispatcher.stats["submitted"] == 0


def test_revert_to_saved_a_uses_set_profile(lab, monkeypatch) -> None:
    item = lab()
    item.player.settings.dsp_profile = "hifi"
    item.page._a = item.vm.baseline_profile()
    item.page._refresh_labels()
    assert item.page.revert_button.text() == f"Вернуть «{BUILTIN_PROFILES['hifi'].name}»"
    calls: list[str] = []
    original = item.vm.set_profile
    monkeypatch.setattr(item.vm, "set_profile", lambda profile_id: calls.append(profile_id) or original(profile_id))
    item.editor.load_profile("night")
    item.editor.preamp.setValue(-1.0)
    item.page.b_button.click()
    item.settle()
    item.page.revert_button.click()
    item.settle()
    assert calls == ["hifi"]
    assert item.page.view == "A" and item.ab_text().startswith("Возвращено")
    assert item.player.dsp.status.profile.id == "hifi"


def test_revert_to_unsaved_a_uses_preview_profile(lab, monkeypatch) -> None:
    item = lab()
    item.editor.load_profile("hifi")
    item.editor.preamp.setValue(-3.0)
    item.editor.on_apply()  # несохранённый черновик стал A
    item.settle()
    applied = item.page.reference
    assert applied.preamp_db == -3.0 and not item.vm.is_saved_profile(applied)
    for _ in range(3):  # устаревшие кадры не подменяют A сохранённым
        item.window._refresh()
    assert item.page.reference == applied
    calls: list[AudioProfile] = []
    original = item.vm.preview_profile
    monkeypatch.setattr(item.vm, "preview_profile", lambda profile: calls.append(profile) or original(profile))
    item.editor.preamp.setValue(-8.0)
    item.page.b_button.click()
    item.settle()
    item.page.revert_button.click()
    item.settle()
    assert calls[-1] == applied
    assert item.player.settings.dsp_profile == "flat"


def test_a_follows_profile_changed_elsewhere(lab) -> None:
    item = lab()
    item.window._refresh()
    item.vm.set_profile("hifi")
    item.settle()
    item.window._refresh()
    assert item.page.a_button.text() == f"A: {BUILTIN_PROFILES['hifi'].name}"


# --- гейт 5: диалог-обёртка ---------------------------------------------------
def test_dialog_wrapper_confirms_save_only_after_events(qapp) -> None:
    from neurowave.ui.soundlab import _build_dialog

    backend = NullBackend()
    backend.is_running = True
    player = PlayerService(adapter=FakeAdapter(), backend=backend, settings=Settings(), prefetch=False)
    vm = PlayerViewModel(player, dispatcher=CommandDispatcher())
    dialog = _build_dialog(vm, confirm=lambda text: True)
    try:
        dialog._editor.name_edit.setText("Свой")
        dialog._editor.id_edit.setText("dlg-one")
        dialog._on_save()
        assert vm.dispatcher.wait_idle(3)
        assert "Сохранено" not in dialog._status.text()
        dialog._handle_events(vm.drain())
        assert dialog._status.text().startswith("Сохранено: dlg-one")
        dialog._load_profile("dlg-one")
        dialog._on_delete()
        assert vm.dispatcher.wait_idle(3)
        dialog._handle_events(vm.drain())
        assert dialog._status.text() == "Удалено: dlg-one"
    finally:
        dialog.close()
        vm.close()


def test_open_soundlab_wrapper_runs_the_same_editor(qapp, monkeypatch) -> None:
    from PySide6.QtCore import QCoreApplication
    from PySide6.QtWidgets import QDialog

    from neurowave.ui.soundlab import SoundLabEditor, open_soundlab

    backend = NullBackend()
    backend.is_running = True
    player = PlayerService(adapter=FakeAdapter(), backend=backend, settings=Settings(), prefetch=False)
    vm = PlayerViewModel(player, dispatcher=CommandDispatcher())
    seen: dict[str, str] = {}

    def fake_exec(self: QDialog) -> int:
        assert self.findChildren(SoundLabEditor)
        self._editor.name_edit.setText("Свой")
        self._editor.id_edit.setText("dlg-two")
        self._on_save()
        assert vm.dispatcher.wait_idle(3)
        deadline = time.monotonic() + 3
        while "Сохранено" not in self._status.text() and time.monotonic() < deadline:
            QCoreApplication.processEvents()
            time.sleep(0.02)
        seen["status"] = self._status.text()
        return 0

    monkeypatch.setattr(QDialog, "exec", fake_exec)
    try:
        dialog = open_soundlab(vm)
        assert seen["status"].startswith("Сохранено: dlg-two")
        dialog.close()
    finally:
        vm.close()


def test_page_has_no_dialog_button(lab) -> None:
    from PySide6.QtWidgets import QPushButton

    item = lab()
    assert all(button.text() != "Открыть Sound Lab" for button in item.page.widget.findChildren(QPushButton))


def test_long_profile_name_is_elided_on_buttons_with_full_tooltip() -> None:
    from neurowave.ui.pages.soundlab import BUTTON_NAME_LIMIT, _short

    name = "Очень длинное название профиля для машины"
    short = _short(name)
    assert len(short) <= BUTTON_NAME_LIMIT
    assert short.endswith("…")
    assert _short("Hi-Fi") == "Hi-Fi"


def test_rack_updates_editor_without_applying(lab):
    item=lab()
    rack=item.page.rack
    assert item.editor.bands.rowCount()==0
    rack.channels[2][1].setValue(15)
    draft=item.editor.collect()
    assert len(draft.bands)==10
    assert draft.bands[2].gain_db==1.5 and draft.limiter.enabled
    assert rack.channels[2][2].value()==15
    rack.channels[2][2].setValue(-8)
    assert item.editor.collect().bands[2].gain_db==-0.8
    rack.preset("Вокал")
    assert item.editor.collect().preamp_db==-4
    assert item.page.view=="A" and not item.editor.pending_ids
    item.editor.load_profile("bluetooth")
    assert len(item.editor.collect().bands)==4 and rack.channels[4][1].isHidden()
