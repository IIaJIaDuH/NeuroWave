"""Build the optional Linux renderer next to the source code (no install step)."""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

native = Path(__file__).resolve().parents[1] / "src/neurowave/franky/native"
if __name__ == "__main__":
    if sys.byteorder != "little":
        raise SystemExit("The Franky renderer currently requires little endian")
    with tempfile.TemporaryDirectory(dir=native) as work:
        target = Path(work) / "franky-render"
        subprocess.run(
            [
                os.environ.get("CXX", "g++"),
                "-O3",
                "-std=c++17",
                "-Wall",
                "-Wextra",
                str(native / "render.cpp"),
                "-o",
                str(target),
            ],
            check=True,
        )
        target.replace(native / target.name)
    print(native / "franky-render")
