"""Конфигурация pre-commit: оба хука на месте, регэксп контракта CLI рабочий."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

CONFIG = Path(__file__).resolve().parent.parent / ".pre-commit-config.yaml"


def _local_files_pattern() -> str:
    try:
        import yaml
    except ImportError:
        match = re.search(r"^\s*files:\s*(\S.*?)\s*$", CONFIG.read_text(encoding="utf-8"), re.MULTILINE)
        assert match, "в конфиге нет files у локального хука"
        return match.group(1)
    data = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
    local = next(repo for repo in data["repos"] if repo["repo"] == "local")
    hook = next(h for h in local["hooks"] if h["id"] == "cli-contract")
    return str(hook["files"])


def test_config_has_both_hooks() -> None:
    text = CONFIG.read_text(encoding="utf-8")
    assert "astral-sh/ruff-pre-commit" in text
    assert "id: ruff" in text
    assert "id: cli-contract" in text
    assert "pass_filenames: false" in text


def test_config_structure_when_yaml_available() -> None:
    yaml = pytest.importorskip("yaml")
    data = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
    hooks = {hook["id"]: hook for repo in data["repos"] for hook in repo["hooks"]}
    assert hooks["ruff"]["args"] == ["check", "src", "tests", "packaging"]
    assert "--fix" not in hooks["ruff"]["args"]
    assert hooks["cli-contract"]["language"] == "system"
    assert hooks["cli-contract"]["entry"] == "python -m pytest tests/test_cli_contract.py -q"
    assert hooks["cli-contract"]["pass_filenames"] is False


def test_cli_contract_pattern_matches_cli_files_only() -> None:
    pattern = re.compile(_local_files_pattern())
    assert pattern.search("src/neurowave/cli_commands/playback.py")
    assert pattern.search("src/neurowave/cli.py")
    assert pattern.search("tests/cli_snapshot.json")
    assert pattern.search("tests/test_cli_contract.py")
    assert not pattern.search("src/neurowave/player.py")
