"""Build Franky's optional C++ renderer into a writable NeuroWave installation."""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description="Build Franky's renderer with g++ or the C++17 compiler named by CXX.")
    parser.parse_args()

    if sys.byteorder != "little":
        sys.exit("The Franky renderer requires a little-endian system.")

    compiler_name = os.environ.get("CXX") or "g++"
    compiler = shutil.which(compiler_name)
    if compiler is None:
        sys.exit(f"C++ compiler {compiler_name!r} not found. Install g++ or set CXX to a C++17 compiler executable.")

    native = Path(__file__).parent / "native"
    renderer = native / "franky-render"
    try:
        with tempfile.TemporaryDirectory(dir=native) as work:
            target = Path(work) / renderer.name
            subprocess.run(
                [compiler, "-O3", "-std=c++17", "-Wall", "-Wextra", str(native / "render.cpp"), "-o", str(target)],
                check=True,
            )
            target.replace(renderer)
    except subprocess.CalledProcessError as exc:
        sys.exit(f"Franky renderer compilation failed (compiler exit status {exc.returncode}).")
    except PermissionError as exc:
        sys.exit(f"Franky renderer build needs a writable NeuroWave installation: {exc}")
    except OSError as exc:
        sys.exit(f"Could not build the Franky renderer: {exc}")

    print(renderer)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
