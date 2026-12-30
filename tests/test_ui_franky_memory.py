from __future__ import annotations

import pytest

pytest.importorskip("PySide6.QtWidgets")

from PySide6.QtWidgets import QApplication  # noqa: E402
from neurowave.franky.memory_control import MemoryControl  # noqa: E402
from neurowave.ui.pages.franky_memory import MemoryPanel  # noqa: E402
from tests.test_ui_music_pages import ManualLoader  # noqa: E402


def test_memory_panel_controls(player, tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    loader = ManualLoader()
    panel = MemoryPanel(MemoryControl(player, tmp_path), loader)

    def flush():
        loader.flush()
        for result in loader.drain():
            panel.apply(result)
        app.processEvents()

    try:
        assert not panel.enable.isEnabled()
        panel.on_show()
        flush()
        assert panel.enable.isEnabled() and not panel.disable.isEnabled()
        panel.enable.click()
        flush()
        assert panel.disable.isEnabled() and not panel.clear.isEnabled()
        panel.disable.click()
        flush()
        assert panel.clear.isEnabled() and panel.export.isEnabled()
        panel.profile.setText("other")
        assert not panel.clear.isEnabled()
        panel.refresh.click()
        flush()
        assert panel.clear.isEnabled()
    finally:
        panel.close()
        loader.close()
