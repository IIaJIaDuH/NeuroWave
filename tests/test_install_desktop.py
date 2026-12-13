"""Скрипт ярлыка запускает окно приложения, а не терминальную «волну»."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """Проект минимального вида: скрипт, иконка и запускатель."""
    root = tmp_path / "project"
    (root / "packaging").mkdir(parents=True)
    for name in ("install-desktop.sh", "neurowave.svg"):
        shutil.copy(REPO / "packaging" / name, root / "packaging" / name)
    launcher = root / ".venv" / "bin" / "neurowave"
    launcher.parent.mkdir(parents=True)
    launcher.write_text("#!/bin/sh\n", encoding="utf-8")
    launcher.chmod(0o755)
    return root


def write_menu_entry(project: Path, home: Path) -> str:
    """Запускает скрипт с чужим HOME и возвращает запись из меню приложений."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("XDG_") and k != "DESKTOP_DIR"}
    env["HOME"] = str(home)
    subprocess.run(
        ["bash", str(project / "packaging" / "install-desktop.sh"), "--menu"],
        env=env,
        check=True,
        capture_output=True,
    )
    return (home / ".local" / "share" / "applications" / "neurowave.desktop").read_text(
        encoding="utf-8"
    )


def test_shortcut_opens_the_window(project: Path, tmp_path: Path) -> None:
    entry = write_menu_entry(project, tmp_path / "home")
    launcher = (project / ".venv" / "bin" / "neurowave").resolve()
    assert f'Exec="{launcher}" app' in entry.splitlines()
    assert "Terminal=false" in entry.splitlines()
