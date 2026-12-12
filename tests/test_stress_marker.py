"""Метка ``stress`` и ``stress_iterations``: инфраструктура усиленного прогона."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from tests.conftest import stress_iterations

TESTS_DIR = Path(__file__).parent


def test_stress_iterations_defaults_to_base(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NEUROWAVE_STRESS_ITERATIONS", raising=False)
    assert stress_iterations(60) == 60


def test_stress_iterations_multiplies_base(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NEUROWAVE_STRESS_ITERATIONS", "10")
    assert stress_iterations(60) == 600


@pytest.mark.parametrize("raw", ["0", "-3", "abc", "", "1.5"])
def test_stress_iterations_ignores_invalid_value(monkeypatch: pytest.MonkeyPatch, raw: str) -> None:
    monkeypatch.setenv("NEUROWAVE_STRESS_ITERATIONS", raw)
    assert stress_iterations(60) == 60


def _is_stress_mark(node: ast.expr) -> bool:
    return isinstance(node, ast.Attribute) and node.attr == "stress"


def test_repository_has_enough_stress_tests() -> None:
    """Разбор AST: быстро и не зависит от плагинов и от запуска вложенного pytest."""
    found = []
    for path in sorted(TESTS_DIR.glob("test_*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"):
                if any(_is_stress_mark(d) for d in node.decorator_list):
                    found.append(f"{path.name}::{node.name}")
    assert len(found) >= 5, found
