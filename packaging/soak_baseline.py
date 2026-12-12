#!/usr/bin/env python3
"""База к soak: та же сборка mpv без NeuroWave.

Играет те же тон-треки теми же флагами, что и `soak.py`, но файлы меняет голый
клиент IPC (`loadfile replace` на каждый `end-file`). Так кривую PSS mpv под
NeuroWave можно сравнить с кривой самого mpv за те же часы: вердикт `soak.py`
выносится только по процессу Python.

Флаги запуска mpv — копия `audio/mpv.py` и `soak.py`; при их изменении поправить
и здесь. Запускать параллельно с soak из отдельной копии сборки mpv (`--mpv`):
при общих файлах страницы кода делятся между процессами, и PSS каждого занижается.

Запуск: `python packaging/soak_baseline.py --mpv <путь к mpv> --minutes 360`
"""

from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import socket
import struct
import subprocess
import tempfile
import threading
import time
import wave
from pathlib import Path

RATE = 48000
TONE_SECONDS = 8
TRACKS = 6
MPV_ARGS = ("--no-video", "--idle=yes", "--no-terminal", "--really-quiet", "--cache=yes")
SOAK_EXTRA_ARGS = ("--ao=null", "--volume=40")


def make_tracks(directory: Path) -> list[Path]:
    directory.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    for index in range(TRACKS):
        path = directory / f"track-{index}.wav"
        freq = 220 + index * 40
        frames = b"".join(
            struct.pack("<h", int(6000 * math.sin(2 * math.pi * freq * i / RATE)))
            for i in range(int(RATE * TONE_SECONDS))
        )
        with wave.open(str(path), "w") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(RATE)
            handle.writeframes(frames)
        paths.append(path)
    return paths


def status(pid: int) -> dict[str, float]:
    values: dict[str, float] = {}
    try:
        for line in Path(f"/proc/{pid}/status").read_text().splitlines():
            key, _, value = line.partition(":")
            if key in {"VmRSS", "VmSwap", "Threads"}:
                values[key] = float(value.split()[0])
        for line in Path(f"/proc/{pid}/smaps_rollup").read_text().splitlines():
            if line.startswith("Pss:"):
                values["Pss"] = float(line.split()[1])
    except OSError:
        pass
    return values


def connect(sock_path: Path, timeout: float = 15.0) -> socket.socket:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if sock_path.exists():
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            try:
                sock.settimeout(5)
                sock.connect(str(sock_path))
                sock.settimeout(None)
                return sock
            except OSError:
                sock.close()
        time.sleep(0.05)
    raise RuntimeError(f"mpv не открыл IPC: {sock_path}")


def send(sock: socket.socket, *command: str) -> None:
    sock.sendall((json.dumps({"command": list(command)}) + "\n").encode())


def read_events(sock: socket.socket, on_end) -> None:
    try:
        with sock.makefile("rb") as stream:
            for raw in stream:
                try:
                    message = json.loads(raw)
                except ValueError:
                    continue
                if message.get("event") == "end-file":
                    on_end()
    except OSError:
        pass  # mpv закрывает сокет без прощания на quit — это нормальный конец


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mpv", default="mpv")
    parser.add_argument("--minutes", type=float, default=360.0)
    parser.add_argument("--interval", type=float, default=30.0)
    args = parser.parse_args()
    if shutil.which(args.mpv) is None and not Path(args.mpv).is_file():
        print(f"mpv не найден: {args.mpv}")
        return 2

    version = subprocess.run([args.mpv, "--version"], capture_output=True, text=True).stdout.splitlines()[0]
    print(f"База soak: {version}; {args.minutes:.0f} мин; тон-треки по {TONE_SECONDS} с; "
          f"старт {time.strftime('%d.%m %H:%M:%S')}", flush=True)
    print("t,сек,pss_mpv,МБ,rss_mpv,МБ,swap_mpv,МБ,fd,потоки,треков", flush=True)
    with tempfile.TemporaryDirectory(prefix="neurowave-soak-") as tmp:
        sock_path = Path(tmp) / "mpv.sock"
        tracks = make_tracks(Path(tmp) / "tracks")
        process = subprocess.Popen(
            [args.mpv, *MPV_ARGS, f"--input-ipc-server={sock_path}", *SOAK_EXTRA_ARGS],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
        )
        sock = connect(sock_path)
        changes = 0

        def on_end() -> None:
            nonlocal changes
            changes += 1
            send(sock, "loadfile", str(tracks[changes % len(tracks)]), "replace")

        threading.Thread(target=read_events, args=(sock, on_end), daemon=True).start()
        send(sock, "loadfile", str(tracks[0]), "replace")
        pid = process.pid
        first: dict[str, float] = {}
        last: dict[str, float] = {}
        start = time.monotonic()
        while True:
            elapsed = time.monotonic() - start
            if elapsed >= args.minutes * 60:
                break
            last = dict(status(pid), t=elapsed, fds=float(len(os.listdir(f"/proc/{pid}/fd"))), tracks=float(changes))
            if not first:
                first = dict(last)
            print(f"{elapsed:.0f},{last.get('Pss', 0.0) / 1024:.1f},{last.get('VmRSS', 0.0) / 1024:.1f},"
                  f"{last.get('VmSwap', 0.0) / 1024:.1f},{last['fds']:.0f},{last.get('Threads', 0.0):.0f},"
                  f"{last['tracks']:.0f}", flush=True)
            time.sleep(max(0.0, min(args.interval, args.minutes * 60 - elapsed)))
        try:
            send(sock, "quit")
        except OSError:
            pass
        sock.close()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()

    elapsed = max(last["t"] - first["t"], 1.0)
    print(f"\nДлительность: {elapsed / 60:.1f} мин")
    print(f"mpv PSS: {first.get('Pss', 0.0) / 1024:.1f} → {last.get('Pss', 0.0) / 1024:.1f} МБ "
          f"(дрейф {(last.get('Pss', 0.0) - first.get('Pss', 0.0)) / 1024:+.1f})")
    print(f"mpv RSS+swap: {(first.get('VmRSS', 0.0) + first.get('VmSwap', 0.0)) / 1024:.1f} → "
          f"{(last.get('VmRSS', 0.0) + last.get('VmSwap', 0.0)) / 1024:.1f} МБ")
    print(f"Дескрипторы: {first['fds']:.0f} → {last['fds']:.0f}; "
          f"потоки: {first.get('Threads', 0):.0f} → {last.get('Threads', 0):.0f}")
    print(f"Смен трека: {int(last['tracks'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
