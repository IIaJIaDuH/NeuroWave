"""docs/README.md — полный указатель: ничего не остаётся без ссылки, ссылки живые."""

from __future__ import annotations

import re
from pathlib import Path

DOCS = Path(__file__).resolve().parent.parent / "docs"
INDEX = DOCS / "README.md"
LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")


def _index_text() -> str:
    return INDEX.read_text(encoding="utf-8")


def test_every_top_level_document_and_directory_is_indexed() -> None:
    text = _index_text()
    missing = [
        entry.name + ("/" if entry.is_dir() else "")
        for entry in sorted(DOCS.iterdir())
        if entry != INDEX
        and ((entry.is_file() and entry.suffix == ".md") or (entry.is_dir() and not entry.name.startswith((".", "_"))))
        and entry.name not in text
    ]
    assert not missing, f"не упомянуты в docs/README.md: {missing}"


def test_relative_links_point_to_existing_files() -> None:
    broken = []
    for target in LINK.findall(_index_text()):
        if re.match(r"^[a-z][a-z0-9+.-]*:", target) or target.startswith("#"):
            continue
        if not (DOCS / target.split("#", 1)[0]).exists():
            broken.append(target)
    assert not broken, f"битые ссылки: {broken}"
