"""Документы не расходятся с репозиторием: ссылки, карта, установка и рисунок Франки.

Тест не доказывает, что окно или звук проверены живьём.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "neurowave"
LINK = re.compile(r"\]\(([^)\s]+)\)")
EXTERNAL = re.compile(r"^[a-z][a-z0-9+.-]*:")
SKIP = {".git", ".venv", ".tools", "build", "dist", "node_modules"}

CURRENT = ("README.md", "CONTRIBUTING.md", "AGENTS.md", *(
    f"docs/{name}.md"
    for name in ("PROJECT-MAP", "ARCHITECTURE", "IMPLEMENTATION", "ROADMAP", "HELP")
))
#: Утверждения, которые уже были ложными и не должны вернуться.
STALE = (
    "GUI ещё не реализован",
    "пока не выбрана лицензия",
    "PlayerBridge",
    "git checkout front",
    "git switch front",
)


def _read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def _slug(heading: str) -> str:
    """Якорь заголовка по правилам GitHub (достаточно для наших документов)."""
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", heading).strip().lower()
    return re.sub(r"[^\w\- ]", "", text).replace(" ", "-")


def _anchors(path: Path) -> set[str]:
    text = re.sub(r"^```.*?^```", "", path.read_text(encoding="utf-8"), flags=re.M | re.S)
    return {_slug(line) for line in re.findall(r"^#{1,6}\s+(.+)$", text, flags=re.M)}


def _documents() -> list[Path]:
    return [
        path
        for path in sorted(ROOT.rglob("*.md"))
        if not SKIP.intersection(path.relative_to(ROOT).parts)
    ]


def test_relative_links_in_all_documents() -> None:
    broken = []
    for document in _documents():
        for raw in LINK.findall(document.read_text(encoding="utf-8")):
            if EXTERNAL.match(raw):
                continue
            name, _, anchor = raw.partition("#")
            target = (document.parent / name).resolve() if name else document
            if not target.exists():
                broken.append(f"{document.relative_to(ROOT)} -> {raw}")
            elif anchor and target.suffix == ".md" and anchor not in _anchors(target):
                broken.append(f"{document.relative_to(ROOT)} -> {raw} (нет заголовка)")
    assert not broken, "битые ссылки:\n" + "\n".join(broken)


@pytest.mark.parametrize("path", CURRENT)
def test_current_documents_do_not_repeat_old_mistakes(path: str) -> None:
    text = _read(path)
    assert not [claim for claim in STALE if claim in text]


def test_map_mentions_every_package_and_only_existing_paths() -> None:
    text = _read("docs/PROJECT-MAP.md")
    packages = [entry.name for entry in SRC.iterdir() if (entry / "__init__.py").is_file()]
    missing = [name for name in packages if f"`{name}/`" not in text]
    assert not missing, f"нет в карте: {missing}"

    wrong = []
    for name in re.findall(r"`([\w./*-]+\.py|[\w./-]+/)`", text):
        if name.startswith("~"):
            continue
        bases = (ROOT, SRC, SRC / "ui", ROOT / "tests")
        if not any(any(base.glob(name.rstrip("/"))) for base in bases):
            wrong.append(name)
    assert not wrong, f"карта ссылается на несуществующее: {wrong}"


def test_quick_start_installs_the_window() -> None:
    quick_start = _read("README.md").split("## Быстрый старт", 1)[1].split("\n## ", 1)[0]
    assert "neurowave app" in quick_start
    assert "pip install -e '.[desktop" in quick_start


def test_franky_canon_matches_the_picture() -> None:
    text = _read("docs/brand/FRANKY-V2-CANON.md")
    picture = SRC / "franky" / "art" / "Franky_v2.png"
    assert hashlib.sha256(picture.read_bytes()).hexdigest() in text
