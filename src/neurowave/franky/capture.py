"""Linux audio observer. Only a unique output stream of the owned mpv is eligible.

One :class:`CaptureHub` per application owns the only recorder process. Every
consumer (Franky, the Wave posters, Sound Lab) holds its own :class:`Capture`
with a private analyzer, generation and bounded queue. See docs/decisions/0008.
"""

from __future__ import annotations

import json
import logging
import os
import select
import shutil
import subprocess
import threading
import time
from collections import deque
from typing import Any, Callable

from .engine import FRAME_TTL, NEVER

log = logging.getLogger(__name__)

BLOCK = 3840
WAIT = "Жду отдельный поток mpv"
LIVE = "Анализ музыки"
NO_AUDIO = "Нет отдельного потока mpv · доступны события плеера"
NO_NUMPY = "Для анализа нужен NumPy"
BROKEN = "Ошибка анализа"
# Consumers notice the same seek or track on different timer ticks. The later
# ones join the recorder that the first one has just restarted.
COALESCE = 0.15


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


def _franky_analyzer(generation: int) -> Any:
    from .analyzer import Analyzer

    return Analyzer(generation)


class CaptureHub:
    """One worker and at most one recorder process, however many consumers are active.

    The worker exists only while somebody listens. Analyzers run on its thread,
    so neither Qt nor the player ever waits for PCM.
    """

    def __init__(self, lookup: Callable[[int], list[str] | None] = resolve):
        self._lookup = lookup
        # Reentrant: a signal handler may close the window while the GUI thread is inside drain().
        self._lock = threading.RLock()
        self._active: list[Capture] = []  # the most recent request is last and picks the PID
        self._pid: int | None = None
        self._changed = threading.Event()
        self._renewed: tuple[float, Capture | None] = (NEVER, None)
        self._closed = False
        self._thread: threading.Thread | None = None
        self._status = WAIT

    @property
    def consumers(self) -> int:
        return len(self._active)

    def _select(self, sub: Capture, request: tuple[int, int] | None) -> None:
        now = time.monotonic()
        with self._lock:
            if self._closed or sub._closed or request == sub._request:
                return
            old, sub._request = sub._request, request
            sub._reset(now)
            if sub in self._active:
                self._active.remove(sub)
            if request:
                self._active.append(sub)
            newest = self._active[-1]._request if self._active else None
            pid = newest[1] if newest else None
            # Same mpv, new generation: a seek, a track or an output. The stream may
            # have been replaced, so its ownership has to be proved again.
            context = bool(old and request and old[1] == request[1])
            at, by = self._renewed
            # A newcomer does not sit out the retry pause of the others.
            waiting = old is None and request is not None and self._status == NO_AUDIO
            if pid != self._pid or waiting or (context and (by is sub or now - at > COALESCE)):
                self._pid = pid
                self._renewed = (now, sub)
                self._status = WAIT
                self._changed.set()
            if pid and self._thread is None:
                worker = threading.Thread(target=self._run, daemon=True, name="neurowave-pcm")
                worker.start()
                self._thread = worker

    def close(self) -> None:
        with self._lock:
            self._closed = True
            self._pid = None
            for sub in self._active:
                sub._request = None
                sub._reset(NEVER)
            self._active.clear()
            self._changed.set()

    def join(self, timeout: float = 2.0) -> None:
        worker = self._thread
        if worker:
            worker.join(timeout)

    def _run(self) -> None:
        while True:
            with self._lock:
                pid = self._pid
                self._changed.clear()
                if self._closed or pid is None:
                    self._thread = None
                    return
            try:
                import numpy  # noqa: F401  # optional: do not start a recorder without it

                cmd = self._lookup(pid)
                if cmd and not self._changed.is_set():
                    self._read(pid, cmd)
            except ImportError:
                self._status = NO_NUMPY
                self._changed.wait()
                continue
            except Exception as exc:
                # A dead worker would silence every consumer until the next launch.
                log.debug("захват PCM прерван: %s", type(exc).__name__)
            if not self._changed.is_set():
                self._status = NO_AUDIO
                self._changed.wait(1.5)

    def _publish(self, pid: int, data: bytes, at: float, analyzers: dict[Capture, tuple[tuple[int, int], Any]]) -> None:
        """Give one 20 ms packet to every consumer of this mpv. A broken one does not affect the others."""
        with self._lock:
            targets = [(s, s._request, s._since) for s in self._active if s._request and s._request[1] == pid]
        for sub, request, since in targets:
            if request is None or at <= since:
                continue
            known = analyzers.get(sub)
            if known is not None and known[0] == request and known[1] is None:
                continue
            try:
                if known is None or known[0] != request:
                    known = analyzers[sub] = (request, sub._analyzer(request[0]))
                frame = known[1].push(data, at)
            except Exception as exc:
                log.warning("анализатор звука остановлен: %s", type(exc).__name__)
                analyzers[sub] = (request, None)
                sub._fail(request)
                continue
            if frame is not None:
                sub._put(request, frame, at)

    def _read(self, pid: int, cmd: list[str]) -> None:
        proc = subprocess.Popen(
            cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0
        )
        assert proc.stdout is not None
        self._status = WAIT
        analyzers: dict[Capture, tuple[tuple[int, int], Any]] = {}
        buf = bytearray()
        skip = 0
        last = time.monotonic()
        analyzed_at = NEVER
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
                    analyzers.clear()
                    skip = (skip - len(buf)) % 4
                    buf.clear()
                last = stamp
                if skip:
                    discarded = min(skip, len(chunk))
                    chunk = chunk[discarded:]
                    skip -= discarded
                buf.extend(chunk)
                if analyzed_at == NEVER and buf.startswith((b"RIFF", b"RF64", b"OggS", b"fLaC")):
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
                    if self._changed.is_set():
                        return
                    self._publish(pid, data, at, analyzers)
                    analyzed_at = at
        finally:
            proc.stdout.close()
            if proc.poll() is None:
                proc.terminate()
            try:
                proc.wait(timeout=0.3)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


class Capture:
    """One consumer of the shared recorder. Its context change discards only its own frames and history.

    Without ``hub`` the consumer gets a private one: that is for tests and the demo,
    the window always passes the hub of its view model.
    """

    def __init__(
        self,
        lookup: Callable[[int], list[str] | None] = resolve,
        *,
        hub: CaptureHub | None = None,
        analyzer: Callable[[int], Any] = _franky_analyzer,
    ):
        self._hub = hub if hub is not None else CaptureHub(lookup)
        self._analyzer = analyzer
        self._closed = False
        self._request: tuple[int, int] | None = None
        self._frames: deque[Any] = deque(maxlen=10)
        self._reset(NEVER)

    def _reset(self, since: float) -> None:
        self._since = since
        self._live_at = NEVER
        self._broken = False
        self._frames.clear()

    def _put(self, request: tuple[int, int], frame: Any, at: float) -> None:
        with self._hub._lock:
            # A frame of a context that ended during the FFT is dropped here.
            if request == self._request and at > self._since and not self._hub._changed.is_set():
                self._frames.append(frame)
                self._live_at = at
                self._broken = False

    def _fail(self, request: tuple[int, int]) -> None:
        with self._hub._lock:
            self._broken = request == self._request

    @property
    def _thread(self) -> threading.Thread | None:
        return self._hub._thread

    @property
    def status(self) -> str:
        if self._request is None:
            return WAIT
        if self._broken:
            return BROKEN
        if self._live_at == NEVER:
            return self._hub._status
        return LIVE if time.monotonic() - self._live_at <= FRAME_TTL else NO_AUDIO

    def select(self, generation: int, pid: int | None) -> None:
        self._hub._select(self, (generation, pid) if pid and pid > 0 else None)

    def drain(self) -> tuple[Any, ...]:
        with self._hub._lock:
            # A lost stream leaves nothing to show, not its last levels.
            live = time.monotonic() - self._live_at <= FRAME_TTL
            frames = tuple(self._frames) if live else ()
            self._frames.clear()
            return frames

    def close(self) -> None:
        self._hub._select(self, None)
        self._closed = True

    def join(self, timeout: float = 2.0) -> None:
        self._hub.join(timeout)
