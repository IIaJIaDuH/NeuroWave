"""Слежение за выходом, на котором реально играет наш mpv.

Когда Bluetooth-наушники отключаются или USB выдернут, звуковой сервер сам
переносит поток на другой sink, и музыка продолжает играть из колонок. mpv
этого не замечает. Поэтому здесь запоминается sink нашего потока, и если он
исчез из системы, плееру сообщают о потере. Смена выхода при живом старом
sink (в плеере или в настройках системы) потерей не считается.

События берутся из `pactl subscribe` (PulseAudio и pipewire-pulse). Без pactl
или сервера слежение молча ничего не делает. Модуль только читает.
"""

from __future__ import annotations

import logging
import os
import re
import select
import shutil
import subprocess
import threading
import time
from typing import Callable

log = logging.getLogger(__name__)

#: Страховка на случай пропущенного события.
POLL_SECONDS = 2.0
#: Пауза перед новой подпиской, когда сервера нет или он перезапустился.
RETRY_SECONDS = 5.0
#: Заглушка сервера без устройств. Её исчезновение значит, что выход появился.
DUMMY_SINK = "auto_null"

#: Изменения самих sink (громкость, состояние) и клиентов (в том числе наших
#: вызовов pactl) не интересны.
_RELEVANT = re.compile(rb"'(?:new|remove)' on sink #|'(?:new|change|remove)' on sink-input #")


def parse_short_sinks(text: str) -> dict[str, str]:
    """`pactl list short sinks` → {номер: имя}."""
    result = {}
    for line in text.splitlines():
        parts = line.split("\t")
        if len(parts) >= 2:
            result[parts[0]] = parts[1]
    return result


def parse_clients(text: str, pid: int) -> set[str]:
    """Номера клиентов процесса ``pid`` из `pactl list clients` (C locale)."""
    result = set()
    for block in re.split(r"^Client #", text, flags=re.MULTILINE):
        if re.search(rf'application\.process\.id = "{pid}"', block):
            result.add(block.split(maxsplit=1)[0])
    return result


def parse_stream_sink(text: str, pid: int, clients: set[str] | None = None) -> str | None:
    """Номер sink потока процесса ``pid`` из `pactl list sink-inputs` (C locale).

    Поток нативного PipeWire не несёт PID сам: он есть только у клиента.
    """
    found = None
    for block in re.split(r"^Sink Input #", text, flags=re.MULTILINE):
        client = re.search(r"^\s*Client: (\d+)\s*$", block, flags=re.MULTILINE)
        own = client is not None and clients is not None and client.group(1) in clients
        if not own and not re.search(rf'application\.process\.id = "{pid}"', block):
            continue
        match = re.search(r"^\s*Sink: (\d+)\s*$", block, flags=re.MULTILINE)
        if match:
            found = match.group(1)  # при переоткрытии выхода последний поток новее
    return found


def stream_sink(pid: int) -> tuple[str | None, set[str]] | None:
    """Имя sink нашего потока и все sink системы; None, если сервер не ответил."""
    # Порядок важен: сначала потоки, потом sink. Если sink пропадёт между
    # вызовами, его уже не будет в списке и перенос не примется за выбор.
    inputs = _pactl("list", "sink-inputs")
    if inputs is None:
        return None
    index = parse_stream_sink(inputs, pid)
    if index is None:
        clients = _pactl("list", "clients")
        if clients is None:
            return None
        index = parse_stream_sink(inputs, pid, parse_clients(clients, pid))
    listing = _pactl("list", "short", "sinks")
    if listing is None:
        return None
    sinks = parse_short_sinks(listing)
    return sinks.get(index or ""), set(sinks.values())


class BoundSink:
    """Память о том, где играл поток. Чистая логика без процессов."""

    def __init__(self) -> None:
        self.name: str | None = None

    def observe(self, stream_sink: str | None, sinks: set[str]) -> bool:
        """Учесть свежий снимок; True, если прежний выход исчез."""
        lost = self.name is not None and self.name not in sinks and self.name != DUMMY_SINK
        if stream_sink in sinks:
            self.name = stream_sink
        elif self.name not in sinks:
            self.name = None
        return lost


def _pactl(*args: str) -> str | None:
    try:
        result = subprocess.run(
            ["pactl", *args], capture_output=True, text=True, errors="replace", timeout=2,
            check=False, env={**os.environ, "LC_ALL": "C"},
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout if result.returncode == 0 else None


class OutputWatcher:
    """Поток, который вызывает ``on_lost``, когда пропал выход процесса ``pid()``."""

    def __init__(self, pid: Callable[[], int | None], on_lost: Callable[[], None]) -> None:
        self._pid = pid
        self._on_lost = on_lost
        self._bound = BoundSink()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._process: subprocess.Popen[bytes] | None = None

    def start(self) -> None:
        """Запустить при первом треке. Повторный вызов ничего не делает."""
        if self._thread is not None or self._stop.is_set() or self._pid() is None:
            return
        if shutil.which("pactl") is None:
            return
        self._thread = threading.Thread(target=self._run, name="neurowave-output-watch", daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._stop.set()
        process = self._process
        if process is not None:
            process.terminate()  # будит select концом потока
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(timeout=3)

    def check(self) -> None:
        pid = self._pid()
        if pid is None:
            self._bound = BoundSink()
            return
        snapshot = stream_sink(pid)
        if snapshot is None:
            return
        if self._bound.observe(*snapshot) and not self._stop.is_set():
            log.info("аудиовыход отключён")
            self._on_lost()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self._watch()
            except Exception:
                # Слежение не имеет права влиять на звук.
                log.warning("слежение за аудиовыходом прервалось", exc_info=True)
            # Сервер перезапущен или недоступен: прежняя привязка недействительна.
            self._bound = BoundSink()
            self._stop.wait(RETRY_SECONDS)

    def _watch(self) -> None:
        process = subprocess.Popen(
            ["pactl", "subscribe"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, env={**os.environ, "LC_ALL": "C"},
        )
        self._process = process
        try:
            assert process.stdout is not None
            fd = process.stdout.fileno()
            tail = b""
            self.check()
            checked = time.monotonic()
            while not self._stop.is_set():
                changed = False
                if select.select([fd], [], [], POLL_SECONDS)[0]:
                    data = os.read(fd, 65536)
                    if not data:
                        return
                    complete, _, tail = (tail + data).rpartition(b"\n")
                    changed = _RELEVANT.search(complete) is not None
                if changed or time.monotonic() - checked >= POLL_SECONDS:
                    self.check()
                    checked = time.monotonic()
        finally:
            self._process = None
            process.kill()
            process.wait()
            if process.stdout is not None:
                process.stdout.close()
