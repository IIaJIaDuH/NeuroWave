"""Пользовательская установка packaging/install.sh во временном HOME.

python3, pip, mpv и g++ подменены, сеть не нужна. Настоящую сборку эти тесты не проверяют.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
BASH = shutil.which("bash")
pytestmark = pytest.mark.skipif(BASH is None or not Path("/proc").is_dir(), reason="нужны bash и /proc Linux")

TOOLS = (
    "bash cat chmod cp date dirname env find flock git grep head id ln mkdir mv "
    "readlink rmdir sed sleep tar touch"
).split()

# Системный python3: знает только проверки версии и создание venv.
FAKE_PYTHON = r"""#!/usr/bin/env bash
[ "$1" != "-I" ] || shift
if [ "$1" = "-m" ] && [ "$2" = "venv" ]; then
  mkdir -p "$3/bin" "$3/lib"
  cp "$FAKE_VENV_PYTHON" "$3/bin/python"
fi
exit 0
"""

# python внутри venv: pip, сборка рендерера и импорт окна. FAKE_FAIL ломает нужный шаг.
FAKE_VENV_PYTHON = r"""#!/usr/bin/env bash
here="$(cd "$(dirname "$0")" && pwd)"
[ "$1" != "-I" ] || shift
case "$*" in
  "-m pip install"*)
    [ "${FAKE_FAIL:-}" != pip ] || exit 1
    cat >"$here/neurowave" <<'SCRIPT'
#!/usr/bin/env bash
if [ "$1" = doctor ]; then
  [ "${FAKE_FAIL:-}" != doctor ] || { echo "NeuroWave завершился из-за внутренней ошибки: X" >&2; exit 1; }
  exit 1
fi
echo "NeuroWave 0.1.0"
SCRIPT
    chmod +x "$here/neurowave"
    ;;
  "-m neurowave.franky.build")
    [ "${FAKE_FAIL:-}" != build ] || exit 1
    touch "$here/../lib/franky-render"
    ;;
  -c*) [ "${FAKE_FAIL:-}" != ui ] || exit 1 ;;
esac
"""


def rm_chain(root: Path) -> list[str]:
    """Все rm из PATH по порядку: если первый - обёртка, она ищет следующий."""
    dirs: list[str] = []
    for entry in os.environ["PATH"].split(os.pathsep):
        rm = Path(entry) / "rm"
        if not (rm.is_file() and os.access(rm, os.X_OK)):
            continue
        link = root / f"rm{len(dirs)}" / "rm"
        link.parent.mkdir()
        link.symlink_to(rm)
        dirs.append(str(link.parent))
    return dirs


class Box:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.home = root / "дом с пробелом"
        self.project = root / "исходники проекта"
        self.tools = root / "tools"
        self.home.mkdir()
        self.tools.mkdir()
        (self.project / "packaging").mkdir(parents=True)
        for name in ("install.sh", "install-desktop.sh", "neurowave.svg"):
            shutil.copy(REPO / "packaging" / name, self.project / "packaging" / name)
        (self.project / "src" / "neurowave").mkdir(parents=True)
        (self.project / "src" / "neurowave" / "__init__.py").write_text("", encoding="utf-8")
        for name in ("README.md", "LICENSE", "MANIFEST.in"):
            (self.project / name).write_text("x\n", encoding="utf-8")
        (self.project / "pyproject.toml").write_text('[project]\nversion = "0.1.0"\n', encoding="utf-8")
        for name in TOOLS:
            found = shutil.which(name)
            if found:
                (self.tools / name).symlink_to(found)
        self.script("python3", FAKE_PYTHON)
        for name in ("mpv", "g++", "pw-dump", "pw-cat"):
            self.script(name, "#!/bin/sh\n")
        venv_python = root / "venv-python"
        venv_python.write_text(FAKE_VENV_PYTHON, encoding="utf-8")
        venv_python.chmod(0o755)
        self.env = {
            "HOME": str(self.home),
            "PATH": os.pathsep.join([str(self.tools), *rm_chain(root)]),
            "FAKE_VENV_PYTHON": str(venv_python),
            "LANG": "C.UTF-8",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
        }
        self.git("init", "-q")
        self.commit("первый")
        self.app = self.home / ".local/share/neurowave-app"
        self.link = self.home / ".local/bin/neurowave"
        self.menu = self.home / ".local/share/applications/neurowave.desktop"

    def script(self, name: str, text: str) -> None:
        path = self.tools / name
        path.write_text(text, encoding="utf-8")
        path.chmod(0o755)

    def git(self, *args: str) -> None:
        identity = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
        subprocess.run(["git", "-C", str(self.project), *identity, *args], env=self.env, check=True)

    def commit(self, message: str) -> None:
        (self.project / "README.md").write_text(message, encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-qm", message)

    def run(self, *args: str, fail: str = "", **extra: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [str(self.tools / "bash"), str(self.project / "packaging" / "install.sh"), *args],
            env={**self.env, "FAKE_FAIL": fail, **extra},
            capture_output=True,
            text=True,
            timeout=60,
        )

    def ok(self, *args: str, **extra: str) -> str:
        result = self.run(*args, **extra)
        assert result.returncode == 0, result.stdout + result.stderr
        return result.stdout + result.stderr

    def versions(self) -> list[str]:
        return sorted(path.name for path in (self.app / "versions").iterdir())

    def active(self, link: str = "current") -> str:
        return Path(os.readlink(self.app / link)).name


@pytest.fixture
def box(tmp_path: Path) -> Box:
    return Box(tmp_path)


def test_install_then_repeat_is_idempotent(box: Box) -> None:
    box.ok()
    first = box.active()
    assert first.startswith("0.1.0-")
    assert os.readlink(box.link) == str(box.app / "current/venv/bin/neurowave")
    assert f'Exec="{box.link}" app' in box.menu.read_text(encoding="utf-8").splitlines()
    assert (box.app / "versions" / first / "venv/lib/franky-render").is_file()
    assert not (box.app / "versions" / first / "source").exists()

    assert "уже собрана" in box.ok("install")
    assert box.versions() == [first]
    assert not (box.app / "previous").exists()


def test_update_keeps_two_versions_and_rollback_swaps_them(box: Box) -> None:
    box.ok()
    first = box.active()
    box.commit("второй")
    box.ok()
    second = box.active()
    assert box.active("previous") == first
    box.commit("третий")
    box.ok()
    third = box.active()
    assert box.versions() == sorted([second, third])

    box.ok("rollback")
    assert (box.active(), box.active("previous")) == (second, third)
    assert "(активная)" in box.ok("status")
    box.ok("rollback")
    assert box.active() == third


@pytest.mark.parametrize("step", ["pip", "build", "ui", "doctor"])
def test_failed_update_leaves_old_version(box: Box, step: str) -> None:
    box.ok()
    first = box.active()
    box.commit("сломанный")

    result = box.run("install", fail=step)

    assert result.returncode != 0
    assert box.active() == first
    assert box.versions() == [first]
    assert subprocess.run([str(box.link), "--version"], env=box.env, capture_output=True).returncode == 0


def test_dirty_tree_is_rebuilt(box: Box) -> None:
    box.ok()
    first = box.active()
    (box.project / "src/neurowave/__init__.py").write_text("# правка\n", encoding="utf-8")
    box.ok()
    assert box.active() != first
    assert box.active("previous") == first


def test_running_version_is_not_removed(box: Box) -> None:
    box.ok()
    first = box.active()
    fake = box.app / "versions" / first / "venv/bin/running"
    # Не sleep: в новых coreutils это один файл на все команды, под чужим именем он не запускается.
    fake.symlink_to(shutil.which("bash"))
    player = subprocess.Popen([str(fake), "-c", "read -r _"], stdin=subprocess.PIPE)
    try:
        box.commit("второй")
        assert "закройте его и откройте заново" in box.ok()
        box.commit("третий")
        box.ok()
        assert first in box.versions()
        assert player.poll() is None
    finally:
        player.kill()
        player.communicate()


def test_uninstall_keeps_user_data_and_foreign_files(box: Box) -> None:
    data = [box.home / path for path in (".config/neurowave/config.json", ".local/share/neurowave/token")]
    for path in data:
        path.parent.mkdir(parents=True)
        path.write_text("мои", encoding="utf-8")
    box.ok()
    stray = box.app / "versions" / "чужое"
    stray.mkdir()

    out = box.ok("uninstall")

    assert all(path.read_text(encoding="utf-8") == "мои" for path in data)
    assert str(box.home / ".local/share/neurowave") in out
    assert stray.is_dir()
    assert not box.link.is_symlink() and not box.menu.exists()
    assert not (box.app / "current").is_symlink()
    assert box.versions() == ["чужое"]
    box.ok("uninstall")


def test_xdg_data_home_is_respected(box: Box) -> None:
    custom = box.root / "мои данные"
    box.ok(XDG_DATA_HOME=str(custom))
    assert (custom / "neurowave-app/current").is_symlink()
    assert (custom / "applications/neurowave.desktop").is_file()
    assert not box.app.exists()


def test_foreign_command_is_not_overwritten(box: Box) -> None:
    box.link.parent.mkdir(parents=True)
    box.link.write_text("свой скрипт", encoding="utf-8")
    result = box.run()
    assert result.returncode != 0
    assert box.link.read_text(encoding="utf-8") == "свой скрипт"
    assert not box.app.exists()


def test_missing_packages_give_one_apt_command(box: Box) -> None:
    for name in ("mpv", "g++", "pw-cat"):
        (box.tools / name).unlink()
    result = box.run()
    assert result.returncode != 0
    assert result.stdout.count("sudo apt install") == 1
    assert "sudo apt install mpv g++ pipewire-bin" in result.stdout
    assert not box.app.exists()


def test_optional_packages_only_warn(box: Box) -> None:
    for name in ("g++", "pw-cat"):
        (box.tools / name).unlink()
    assert "sudo apt install g++ pipewire-bin" in box.ok()
