from __future__ import annotations

import os
from dataclasses import replace
from time import monotonic

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")
import shiboken6  # noqa: E402
from PySide6.QtCore import QProcess  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from neurowave.franky import panel as module  # noqa: E402
from neurowave.ui.state import UiPreferences  # noqa: E402


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


def wait_for(condition, timeout=8000):
    deadline = monotonic() + timeout / 1000
    while monotonic() < deadline:
        if condition():
            return True
        QTest.qWait(25)
    return bool(condition())


def test_missing_renderer_fallback_and_manual_settings(app, monkeypatch, tmp_path):
    monkeypatch.setattr(module, "RENDERER", tmp_path / "missing")
    prefs = UiPreferences(franky_auto=True, franky_audio=True, franky_reduced=False)
    panel = module.FrankyPanel(None, None, prefs)
    try:
        panel.resize(480, 360)
        panel.show()
        QTest.qWait(50)
        assert panel.portrait.fallback and panel.portrait._process is None
        assert not panel.portrait._image.isNull()
        assert "Статичный портрет" in panel.note.text()
        panel.reduce.click()
        assert prefs.franky_reduced and not panel.auto.isEnabled() and not panel.audio.isEnabled()
        panel.reduce.click()
        panel.auto.click()
        panel.audio.click()
        assert not prefs.franky_auto and not prefs.franky_audio
        panel.hide()
        assert not panel._timer.isActive()
    finally:
        panel.shutdown()
        panel.close()


@pytest.mark.skipif(not module.RENDERER.is_file(), reason="native renderer not built")
def test_renderer_changes_frames_and_restarts_after_hiding(app):
    panel = module.FrankyPanel(None, None, UiPreferences(franky_auto=True))
    try:
        panel.resize(480, 360)
        panel.show()
        assert wait_for(lambda: panel.portrait.frames >= 1)
        panel._timer.stop()
        assert wait_for(lambda: panel.portrait._pending is None)
        first = panel.portrait._image.copy()
        count = panel.portrait.frames
        panel.portrait.submit(replace(panel.pose, yaw=0.8, smile=1.0), panel.engine.generation, monotonic())
        assert wait_for(lambda: panel.portrait.frames > count)
        assert panel.portrait._image != first
        process = panel.portrait._process
        assert process is not None
        panel.hide()
        assert not panel._timer.isActive() and panel.portrait._process is None
        assert wait_for(lambda: not shiboken6.isValid(process) or process.state() == QProcess.ProcessState.NotRunning)
        panel.show()
        count = panel.portrait.frames
        assert wait_for(lambda: panel.portrait.frames > count)
        assert not panel.portrait.fallback
        panel.shutdown()
        assert not panel._timer.isActive() and panel.portrait._process is None
    finally:
        panel.shutdown()
        panel.close()


class StalledRenderer(QProcess):
    """Рендер, в трубу которому ещё дописывается текстура."""

    def __init__(self, parent):
        super().__init__(parent)
        self.unwritten = 0
        self.written: list[bytes] = []

    def state(self):
        return QProcess.ProcessState.Running

    def bytesToWrite(self) -> int:
        return self.unwritten

    def write(self, data):  # type: ignore[override]
        self.written.append(bytes(data))
        return len(data)


def test_pose_waits_until_the_texture_is_written(app, monkeypatch, tmp_path):
    # Чистая копия без собранного рендерера: путь подменяем существующим
    # файлом, иначе Portrait сразу уходит в fallback и тест красный.
    renderer = tmp_path / "franky-render"
    renderer.touch()
    monkeypatch.setattr(module, "RENDERER", renderer)
    """Текстура идёт в трубу секунды, если ядро урезало её буфер. Поза, отправленная раньше, заставляла сторож запроса отказаться от рендера до первого кадра."""
    holder = QWidget()
    portrait = module.Portrait(holder)
    proc = StalledRenderer(portrait)
    proc.unwritten = 6_290_064
    portrait._process = proc
    pose = module.Pose(state="idle", emotion="neutral")
    for now in (1.0, 1.5, 2.5, 3.9):
        portrait.submit(pose, 7, now)
    assert proc.written == [] and not portrait.fallback and portrait._pending is None
    proc.unwritten = 0
    portrait.submit(pose, 7, 4.0)
    assert [len(payload) for payload in proc.written] == [26 * 4]
    assert portrait._pending == (4.0, 7)


def test_texture_that_never_arrives_falls_back(app, monkeypatch, tmp_path):
    renderer = tmp_path / "franky-render"
    renderer.touch()
    monkeypatch.setattr(module, "RENDERER", renderer)
    """Зависший рендер замечают и без отправленной позы."""
    holder = QWidget()
    portrait = module.Portrait(holder)
    proc = StalledRenderer(portrait)
    proc.unwritten = 6_290_064
    portrait._process = proc
    pose = module.Pose(state="idle", emotion="neutral")
    portrait.submit(pose, 7, 1.0)
    assert not portrait.fallback
    portrait.submit(pose, 7, 1.0 + module.STALL_TIMEOUT)
    portrait.submit(pose, 7, 2.0 + module.STALL_TIMEOUT)
    assert portrait.fallback and portrait._process is None and proc.written == []


def test_nowplaying_compact_and_large_layout_and_controls(app, monkeypatch, tmp_path):
    from neurowave.ui.pages.nowplaying import NowPlayingPage

    monkeypatch.setattr(module, "RENDERER", tmp_path / "missing")
    page = NowPlayingPage(None, lambda f: f, None, UiPreferences(nowplaying_mode="franky"))
    try:
        for width, height in ((800, 600), (1200, 900)):
            page.resize(width, height)
            page.show()
            app.processEvents()
            panel = page.franky
            assert panel.isVisible() and panel.portrait.isVisible()
            assert panel.portrait.height() >= 112
            for control in (panel.auto, panel.audio, panel.reduce):
                assert control.isVisible() and page.rect().contains(control.mapTo(page, control.rect().center()))
            assert page.rect().contains(page.controls.geometry())
            assert not page.grab().isNull()
        page._show_controls(False)
        assert panel._options_row.isHidden()
        page._show_controls(True)
        assert panel.auto.isVisible() and panel.reduce.isVisible()
        page.hide()
        assert not panel._timer.isActive()
        page.show()
        app.processEvents()
        assert panel._timer.isActive()
    finally:
        page.shutdown()
        page.close()


def test_animation_timer_is_15_fps(app):
    panel = module.FrankyPanel(None, None, UiPreferences())
    try:
        assert panel._timer.interval() >= 66
    finally:
        panel.shutdown()
        panel.close()
