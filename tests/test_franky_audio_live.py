"""End-to-end test on two real mpv processes. Only uses a private, silent sound server.

Run via tools/check_franky_audio.sh. Never record the mixed output, even in a test.
"""

from __future__ import annotations

import os
import shutil
import time
import wave
from contextlib import ExitStack

import pytest

from neurowave.audio.mpv import MpvBackend
from neurowave.franky.capture import Capture, resolve
from neurowave.franky.engine import FrankyEngine

pytestmark = pytest.mark.integration


def _tone(path, hz):
    import numpy as np

    t = np.arange(48000 * 20) / 48000
    tone = (np.sin(t * (2 * np.pi * hz)) * 16000).astype("<i2")
    with wave.open(str(path), "wb") as out:
        out.setparams((2, 2, 48000, 0, "NONE", ""))
        out.writeframes(np.column_stack((tone, tone)).tobytes())
    return str(path)


def _wait(test, timeout=8):
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        if test():
            return
        time.sleep(0.02)
    raise AssertionError("Timeout waiting for mpv or the isolated audio stream")


def _wait_qt(condition, expected, panel):
    from PySide6.QtCore import QEventLoop, QTimer

    loop = QEventLoop()
    deadline = time.monotonic() + 4
    while not condition():
        if time.monotonic() >= deadline:
            portrait = panel.portrait
            process = portrait._process
            raise AssertionError(
                f"Timed out waiting for {expected}. "
                f"bands={panel.pose.bands}, capture={panel.capture.status}, frames={portrait.frames}, "
                f"fallback={portrait.fallback}, pending={portrait._pending is not None}, "
                f"queued_bytes={process.bytesToWrite() if process else None}"
            )
        QTimer.singleShot(10, loop.quit)
        loop.exec()


def _check_panel(first, second, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    import shiboken6
    from PySide6.QtCore import QProcess
    from PySide6.QtWidgets import QApplication

    from neurowave.domain import Track
    from neurowave.franky.panel import FrankyPanel
    from neurowave.player import PlayerService
    from neurowave.state import PlayerStatus
    from neurowave.ui.state import UiPreferences
    from neurowave.ui.viewmodel import PlayerViewModel

    app = QApplication.instance() or QApplication([])
    assert app.platformName() == "offscreen"

    with ExitStack() as stack:
        # The fixture has already loaded the local WAV into this backend.
        player = PlayerService(adapter=None, backend=first, prefetch=False)
        stack.callback(player.close)
        track = Track(id="tone", title="120 Hz", provider="local")
        player.queue.add(track)
        for status in (PlayerStatus.READY, PlayerStatus.BUFFERING, PlayerStatus.PLAYING):
            player.state.transition(status)
        vm = PlayerViewModel(player)
        stack.callback(vm.close)
        assert vm.franky_audio_pid == first.audio_process_id
        panel = FrankyPanel(vm, None, UiPreferences(franky_audio=True))
        stack.callback(panel.capture.join)
        stack.callback(panel.close)
        stack.callback(panel.shutdown)
        panel.resize(480, 480)
        panel.show()

        def isolated_tone():
            return panel.pose.bands[1] > 0.6 and panel.pose.bands[5] < 0.01

        def capture_stopped():
            return panel.capture._thread is None and not any(panel.pose.bands)

        _wait_qt(isolated_tone, "isolated audio in the pose", panel)
        rendered = panel.portrait.frames
        _wait_qt(lambda: panel.portrait.frames > rendered, "a new native renderer frame", panel)
        assert not panel.portrait.fallback

        vm.toggle()
        _wait_qt(capture_stopped, "capture to stop on pause", panel)
        assert not first.is_playing() and second.is_playing()
        vm.toggle()
        _wait_qt(isolated_tone, "isolated audio after resume", panel)
        panel.audio.setChecked(False)
        _wait_qt(capture_stopped, "capture to stop when switched off", panel)
        assert first.is_playing() and second.is_playing()
        panel.audio.setChecked(True)
        _wait_qt(isolated_tone, "isolated audio after switching capture on", panel)

        renderer = panel.portrait._process
        assert renderer is not None
        panel.hide()
        _wait_qt(lambda: panel.capture._thread is None, "capture to stop after hide", panel)
        _wait_qt(
            lambda: not shiboken6.isValid(renderer) or renderer.state() == QProcess.ProcessState.NotRunning,
            "the native renderer to exit after hide",
            panel,
        )
        assert panel.portrait._process is None and not panel._timer.isActive()
        assert first.is_playing() and second.is_playing()


def test_two_real_players_on_same_output(tmp_path, monkeypatch):
    route = os.getenv("FRANKY_TEST_AUDIO")
    if not route:
        pytest.skip("private audio server required (tools/check_franky_audio.sh)")
    assert route in {"pulse", "pipewire", "pipewire-pulse"}
    ao = "pipewire" if route == "pipewire" else "pulse"
    assert shutil.which("mpv")
    assert os.getenv("PULSE_SERVER") == "unix:" + os.environ["XDG_RUNTIME_DIR"] + "/franky-pulse"
    assert os.getenv("PIPEWIRE_REMOTE") == "franky-pw"
    import numpy as np

    from neurowave.franky.capture import _json

    # The two instances are identical except for their PIDs and frequencies.
    with ExitStack() as stack:
        players = []
        for i, hz in enumerate((120, 3000)):
            mpv = MpvBackend(
                socket_path=tmp_path / f"{i}.sock", extra_args=["--no-config", f"--ao={ao}", "--volume=85"]
            )
            stack.callback(mpv.shutdown)
            mpv.load(_tone(tmp_path / f"{i}.wav", hz))
            players.append(mpv)
        _wait(lambda: all(p.position_ms() > 200 for p in players))
        ids = [p.audio_process_id for p in players]
        assert all(ids) and len(set(ids)) == 2
        _wait(lambda: all(resolve(pid) for pid in ids))
        if route != "pipewire":
            server = _json("pactl", "-f", "json", "info")["server_name"]
            if route == "pipewire-pulse":
                assert "PipeWire" in server
            else:
                assert server.lower() == "pulseaudio"
            inputs = _json("pactl", "-f", "json", "list", "sink-inputs")
            assert len(inputs) == 2 and inputs[0]["sink"] == inputs[1]["sink"]
            assert {str(stream["properties"]["application.process.id"]) for stream in inputs} == set(map(str, ids))
        if route != "pulse":
            nodes = _json("pw-dump")
            sinks = {
                node["id"]
                for node in nodes
                if (node.get("info") or {}).get("props", {}).get("media.class") == "Audio/Sink"
            }
            assert len(sinks) == 1
            linked = {
                node["info"]["output-node-id"]
                for node in nodes
                if node["type"] == "PipeWire:Interface:Link" and node["info"]["input-node-id"] in sinks
            }
            assert len(linked) == 2
        engine = FrankyEngine(time.monotonic())
        capture = Capture()
        stack.callback(capture.join)
        stack.callback(capture.close)

        def select(pid):
            engine.transport("track", time.monotonic(), f"local:{pid}")
            capture.select(engine.generation, pid)

        def assert_tone(band, foreign):
            frames = []

            def enough():
                for f in capture.drain():
                    assert f.generation == engine.generation
                    if engine.feed(f, time.monotonic()) and f.energy > 0.25:
                        frames.append(f)
                return len(frames) >= 40

            _wait(enough)
            levels = np.array([f.bands for f in frames[5:]])
            print(
                f"{route} target band {band}, min={levels[:, band].min():.3f}, foreign max={levels[:, foreign].max():.3f}"
            )
            assert np.median(levels[:, band]) > 0.85
            assert levels[:, foreign].max() < 0.01

        for pid, band, foreign in ((ids[0], 1, 5), (ids[1], 5, 1)):
            select(pid)
            positions = [player.position_ms() for player in players]
            assert_tone(band, foreign)
            assert all(player.position_ms() > start + 300 for player, start in zip(players, positions, strict=True))
            assert all(p.is_playing() for p in players)

        first, second = players
        first.pause()
        assert not first.is_playing()
        paused_at, second_at = first.position_ms(), second.position_ms()
        capture.drain()
        assert_tone(5, 1)
        assert not first.is_playing()
        assert abs(first.position_ms() - paused_at) <= 50
        assert second.is_playing() and second.position_ms() > second_at + 300

        first.play()
        select(ids[0])
        second_at = second.position_ms()
        assert_tone(1, 5)
        assert first.is_playing() and first.position_ms() > paused_at + 300
        assert second.is_playing() and second.position_ms() > second_at + 300

        capture.select(engine.generation, None)
        capture.join()
        assert capture.drain() == ()
        assert not capture._thread or not capture._thread.is_alive()
        assert all(p.is_playing() for p in players)
        _check_panel(first, second, monkeypatch)
