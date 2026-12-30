"""Пауза при отключении выхода на настоящем mpv. Только приватный тихий сервер.

Запуск: tools/check_output_loss.sh pulse|pipewire-pulse. Физические устройства
не участвуют: «наушники» здесь виртуальный sink, который выгружается.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import time
import wave
from contextlib import ExitStack

import pytest

from neurowave.audio.mpv import MpvBackend
from neurowave.config import Settings
from neurowave.domain import StreamInfo, Track
from neurowave.playback.output_loss import stream_sink
from neurowave.player import PlayerService
from neurowave.state import PlayerStatus

pytestmark = pytest.mark.integration

#: Дольше периода страховочного опроса: ложная пауза успела бы проявиться.
SETTLE = 2.5


def _pactl(*args: str) -> str:
    return subprocess.run(["pactl", *args], capture_output=True, text=True, check=True, timeout=5).stdout.strip()


def _wait(test, timeout: float = 8.0) -> float:
    started = time.monotonic()
    while time.monotonic() - started < timeout:
        if test():
            return time.monotonic() - started
        time.sleep(0.01)
    raise AssertionError("Timeout")


def _stream_sink(pid: int) -> str | None:
    snapshot = stream_sink(pid)
    return snapshot[0] if snapshot else None


class _Files:
    def __init__(self, path: str) -> None:
        self.path = path

    def stream_url(self, _track_id: str) -> StreamInfo:
        return StreamInfo(url=self.path)


class _Rig:
    def __init__(self, tmp_path, ao: str, stack: ExitStack) -> None:
        self.ao, self.stack = ao, stack
        path = tmp_path / "silence.wav"
        with wave.open(str(path), "wb") as out:
            out.setparams((2, 2, 48000, 0, "NONE", ""))
            out.writeframes(bytes(48000 * 4 * 120))
        self.events: list[str] = []
        self.mpv = MpvBackend(socket_path=tmp_path / "mpv.sock", extra_args=["--no-config", f"--ao={ao}"])
        self.player = PlayerService(
            adapter=_Files(str(path)),
            backend=self.mpv,
            settings=Settings(),
            listener=lambda name, _payload: self.events.append(name),
            prefetch=False,
        )
        stack.callback(self.player.close)
        self.modules: dict[str, str] = {}

    def add_sink(self, name: str) -> None:
        self.modules[name] = _pactl("load-module", "module-null-sink", f"sink_name={name}")
        self.stack.callback(subprocess.run, ["pactl", "unload-module", self.modules[name]], capture_output=True)

    def remove_sink(self, name: str) -> None:
        _pactl("unload-module", self.modules[name])

    def play(self) -> None:
        self.player.play_tracks([Track(id=str(i), title="тишина", provider="local") for i in (1, 2)])
        _wait(lambda: self.mpv.position_ms() > 200)

    def on(self, sink: str) -> None:
        pid = self.mpv.audio_process_id
        _wait(lambda: _stream_sink(pid) == sink)
        watch = self.player._output_watch
        _wait(lambda: watch._bound.name == sink)

    def lose(self, sink: str, label: str) -> None:
        started = time.monotonic()
        self.remove_sink(sink)
        _wait(lambda: self.player.state.status is PlayerStatus.PAUSED)
        spent = time.monotonic() - started
        print(f"{self.ao} {label}: пауза через {spent * 1000:.0f} мс")
        assert spent < 1.0
        assert self.events[-2:] == ["paused", "output_lost"]

    def stays_playing(self) -> None:
        position = self.mpv.position_ms()
        time.sleep(SETTLE)
        assert self.player.state.status is PlayerStatus.PLAYING
        # У виртуального выхода большая задержка, поэтому порог с запасом.
        assert self.mpv.position_ms() > position + 300
        assert "output_lost" not in self.events

    def stays_paused(self) -> None:
        position = self.mpv.position_ms()
        time.sleep(SETTLE)
        assert self.player.state.status is PlayerStatus.PAUSED
        assert abs(self.mpv.position_ms() - position) <= 50

    def resumes(self, sink: str) -> None:
        position = self.mpv.position_ms()
        assert position > 200  # та же позиция, а не начало трека
        self.player.toggle_pause()
        _wait(lambda: self.mpv.position_ms() > position + 500)
        assert _stream_sink(self.mpv.audio_process_id) == sink


@pytest.fixture
def make_rig(tmp_path):
    route = os.getenv("OUTPUT_LOSS_TEST_AUDIO")
    if not route:
        pytest.skip("private audio server required (tools/check_output_loss.sh)")
    assert os.getenv("PULSE_SERVER") == "unix:" + os.environ["XDG_RUNTIME_DIR"] + "/test-pulse"
    assert shutil.which("mpv")
    with ExitStack() as stack:

        def make(ao: str) -> _Rig:
            if ao == "pipewire" and route != "pipewire-pulse":
                pytest.skip("нужен PipeWire")
            _pactl("set-default-sink", "base")
            return _Rig(tmp_path, ao, stack)

        yield make


AOS = ("pulse", "pipewire")


@pytest.mark.parametrize("ao", AOS)
def test_explicit_output_disappears(make_rig, ao) -> None:
    rig = make_rig(ao)
    rig.add_sink("phones")
    rig.play()
    rig.player.set_output(f"{ao}/phones")
    rig.on("phones")
    rig.lose("phones", "явный выход")
    rig.stays_paused()
    assert rig.mpv.audio_device() == "auto"
    assert rig.player.settings.audio_output == f"{ao}/phones"
    rig.add_sink("phones")  # наушники вернулись
    rig.stays_paused()
    rig.resumes("phones")
    rig.on("phones")
    rig.events.clear()
    rig.lose("phones", "явный выход, повторно")
    rig.resumes("base")


@pytest.mark.parametrize("ao", AOS)
def test_default_output_disappears_in_auto(make_rig, ao) -> None:
    rig = make_rig(ao)
    rig.add_sink("phones")
    _pactl("set-default-sink", "phones")
    rig.play()
    rig.on("phones")
    rig.lose("phones", "auto")
    rig.stays_paused()
    rig.resumes("base")


@pytest.mark.parametrize("ao", AOS)
def test_deliberate_changes_keep_playing(make_rig, ao) -> None:
    rig = make_rig(ao)
    rig.play()
    rig.on("base")
    rig.add_sink("phones")  # новое устройство
    rig.stays_playing()
    _pactl("set-default-sink", "phones")  # выход по умолчанию в настройках ОС
    _pactl("set-default-sink", "base")
    rig.player.set_output(f"{ao}/phones")  # выход в плеере
    rig.on("phones")
    rig.stays_playing()
    rig.player.set_output(f"{ao}/base")
    rig.on("base")
    rig.remove_sink("phones")  # убрали уже не используемый выход
    rig.stays_playing()
    rig.player.next_track()
    rig.on("base")
    rig.stays_playing()


@pytest.mark.parametrize("ao", AOS)
def test_no_false_pause_after_mpv_restart_and_stop(make_rig, ao) -> None:
    rig = make_rig(ao)
    rig.add_sink("phones")
    _pactl("set-default-sink", "phones")
    rig.play()
    rig.on("phones")
    old = rig.mpv.audio_process_id
    rig.mpv._process.kill()
    _wait(lambda: rig.mpv.audio_process_id not in (None, old) and rig.player.state.status is PlayerStatus.PLAYING)
    rig.on("phones")
    rig.stays_playing()
    rig.player.stop()
    time.sleep(0.5)
    rig.remove_sink("phones")  # во время остановки: не пауза
    time.sleep(0.5)
    rig.player.play_current()
    _wait(lambda: rig.mpv.position_ms() > 200)
    rig.stays_playing()
