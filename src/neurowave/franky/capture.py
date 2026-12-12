"""Linux audio observer. Only a unique output stream of the owned mpv is eligible."""

from __future__ import annotations

import json
import os
import select
import shutil
import subprocess
import threading
import time
from collections import deque
from typing import Any, Callable

from .engine import FRAME_TTL, AnalysisFrame

BLOCK = 3840
WAIT = "Жду отдельный поток mpv"
LIVE = "Анализ музыки"
NO_AUDIO = "Нет отдельного потока mpv · доступны события плеера"


def _json(*args: str) -> Any:
    data = subprocess.run(
        args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, timeout=1, check=True
    ).stdout
    return json.loads(data)


def pipewire_target(nodes: list[dict[str, Any]], pid: int) -> list[str] | None:
    # A native mpv stream may inherit its PID from the PipeWire client.
    # The pulse bridge usually publishes the PID directly on its stream.
    clients = {
        str(node["id"]): (node.get("info") or {}).get("props", {}).get("application.process.id")
        for node in nodes
        if node.get("type") == "PipeWire:Interface:Client" and "id" in node
    }
    targets = []
    for node in nodes:
        if node.get("type") != "PipeWire:Interface:Node":
            continue
        props = (node.get("info") or {}).get("props", {})
        owner = props.get("application.process.id", clients.get(str(props.get("client.id"))))
        if props.get("media.class") == "Stream/Output/Audio" and str(owner) == str(pid):
            targets.append(str(props.get("object.serial")))
    if len(targets) != 1 or not targets[0].isdecimal() or int(targets[0]) <= 0:
        return None
    # Target the immutable serial, never the default source or a global sink.
    return [
        "pw-cat",
        "--record",
        "--target",
        targets[0],
        "--rate",
        "48000",
        "--channels",
        "2",
        "--format",
        "s16",
        "--latency",
        "20ms",
        "--properties",
        json.dumps({"node.dont-reconnect": True, "node.dont-fallback": True, "node.dont-move": True}),
        "-",
    ]


def pulse_target(streams: list[dict[str, Any]], sinks: list[dict[str, Any]], pid: int) -> list[str] | None:
    matches = [s for s in streams if str(s.get("properties", {}).get("application.process.id")) == str(pid)]
    if len(matches) != 1:
        return None
    stream = matches[0]
    index = stream.get("index")
    if type(index) is not int or not 0 <= index < 0xFFFFFFFF or stream.get("corked") or stream.get("mute"):
        return None
    sources = [
        s.get("monitor_source") for s in sinks if s.get("index") == stream.get("sink") and s.get("index") is not None
    ]
    if len(sources) != 1 or not isinstance(sources[0], str) or not sources[0].endswith(".monitor"):
        return None
    return [
        "parec",
        f"--device={sources[0]}",
        f"--monitor-stream={index}",
        "--format=s16le",
        "--rate=48000",
        "--channels=2",
        "--latency-msec=20",
        "--raw",
    ]


def resolve(pid: int) -> list[str] | None:
    if pid <= 0:
        return None
    if shutil.which("pw-dump") and shutil.which("pw-cat"):
        try:
            cmd = pipewire_target(_json("pw-dump"), pid)
            if cmd:
                return cmd
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    if shutil.which("pactl") and shutil.which("parec"):
        server = _json("pactl", "-f", "json", "info")
        # Do not assume that Pulse emulation implements per-input isolation.
        if str(server.get("server_name", "")).lower() == "pulseaudio":
            return pulse_target(
                _json("pactl", "-f", "json", "list", "sink-inputs"), _json("pactl", "-f", "json", "list", "sinks"), pid
            )
    return None


class Capture:
    """One worker per visible panel. Context changes discard partial PCM and old FFTs."""

    def __init__(self, lookup: Callable[[int], list[str] | None] = resolve):
        self._lookup = lookup
        self._lock = threading.Lock()
        self._wanted: tuple[int, int] | None = None
        self._changed = threading.Event()
        self._closed = False
        self._frames: deque[AnalysisFrame] = deque(maxlen=10)
        self._thread: threading.Thread | None = None
        self._status = WAIT
        self._live_at = float("-inf")

    @property
    def status(self) -> str:
        if self._status == LIVE and time.monotonic() - self._live_at > FRAME_TTL:
            return NO_AUDIO
        return self._status

    def select(self, generation: int, pid: int | None) -> None:
        request = (generation, pid) if pid and pid > 0 else None
        with self._lock:
            if self._closed or request == self._wanted:
                return
            self._wanted = request
            self._status = WAIT
            self._frames.clear()
            self._changed.set()
            if request and self._thread is None:
                self._thread = threading.Thread(target=self._run, daemon=True, name="franky-pcm")
                self._thread.start()

    def drain(self) -> tuple[AnalysisFrame, ...]:
        with self._lock:
            frames = tuple(self._frames)
            self._frames.clear()
            return frames

    def close(self) -> None:
        with self._lock:
            self._closed = True
            self._wanted = None
            self._changed.set()
            self._frames.clear()

    def join(self, timeout: float = 2.0) -> None:
        worker = self._thread
        if worker:
            worker.join(timeout)

    def _run(self) -> None:
        while True:
            with self._lock:
                request = self._wanted
                self._changed.clear()
                if self._closed or request is None:
                    self._thread = None
                    return
            try:
                cmd = self._lookup(request[1])
                if cmd and not self._changed.is_set():
                    self._read(request, cmd)
            except ImportError:
                self._status = "Для анализа нужен NumPy"
                self._changed.wait()
                continue
            except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError):
                pass
            if not self._changed.is_set():
                self._status = NO_AUDIO
                self._changed.wait(1.5)

    def _read(self, request: tuple[int, int], cmd: list[str]) -> None:
        from .analyzer import Analyzer

        analyzer = Analyzer(request[0])
        if self._changed.is_set():
            return
        proc = subprocess.Popen(
            cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0
        )
        assert proc.stdout is not None
        buf = bytearray()
        skip = 0
        last = time.monotonic()
        analyzed_at = float("-inf")
        try:
            while not self._changed.is_set():
                if not select.select([proc.stdout], [], [], 0.05)[0]:
                    if time.monotonic() - last > 1.25:
                        return
                    continue
                chunk = os.read(proc.stdout.fileno(), BLOCK * 8)
                if not chunk:
                    return
                stamp = time.monotonic()
                if stamp - last > 0.25:
                    analyzer = Analyzer(request[0])
                    skip = (skip - len(buf)) % 4
                    buf.clear()
                last = stamp
                if skip:
                    discarded = min(skip, len(chunk))
                    chunk = chunk[discarded:]
                    skip -= discarded
                buf.extend(chunk)
                if analyzed_at == float("-inf") and buf.startswith((b"RIFF", b"RF64", b"OggS", b"fLaC")):
                    return
                count = len(buf) // BLOCK
                # Read boundaries are arbitrary. Preserve the FFT history and the
                # refractory timer when multiple hops arrive in one write.
                start = max(analyzed_at, stamp - 0.02 * count)
                for i in range(count):
                    data = bytes(buf[:BLOCK])
                    del buf[:BLOCK]
                    at = start + (stamp - start) * (i + 1) / count if i + 1 < count else stamp
                    if at <= analyzed_at:
                        continue
                    frame = analyzer.push(data, at)
                    analyzed_at = at
                    with self._lock:
                        if request != self._wanted or self._changed.is_set():
                            return
                        self._frames.append(frame)
                        self._live_at = frame.captured_at
                        self._status = LIVE
        finally:
            proc.stdout.close()
            if proc.poll() is None:
                proc.terminate()
            try:
                proc.wait(timeout=0.3)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
