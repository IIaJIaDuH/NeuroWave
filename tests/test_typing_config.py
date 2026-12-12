"""Конфигурация mypy: защита от тихого ослабления строгости ядра (WO-12c).

Сам прогон mypy здесь не запускается (медленно, нужен mypy): его делает CI.
"""

from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

STRICT_CORE = {
    "neurowave.domain",
    "neurowave.queue",
    "neurowave.state",
    "neurowave.config",
    "neurowave.streams",
    "neurowave.logs",
    "neurowave.events",
    "neurowave.dispatcher",
    "neurowave.storage.*",
    "neurowave.net.*",
    "neurowave.providers.base",
    "neurowave.providers.protocols",
    "neurowave.providers.registry",
    "neurowave.providers.router",
}
CHECKED_L2 = {"neurowave.ui.*", "neurowave.integrations.*"}


def _modules(override: dict) -> set[str]:
    module = override["module"]
    return {module} if isinstance(module, str) else set(module)


def test_mypy_config_tiers() -> None:
    tomllib = pytest.importorskip("tomllib")
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    mypy = config["tool"]["mypy"]
    overrides = mypy["overrides"]

    assert mypy["python_version"] == "3.10"
    assert mypy["files"] == ["src/neurowave"]
    assert mypy["warn_unused_ignores"] is True
    # ignore_missing_imports не включается глобально — только точечно.
    assert not mypy.get("ignore_missing_imports")

    strict: set[str] = set()
    for override in overrides:
        if override.get("disallow_untyped_defs") is True:
            strict |= _modules(override)
            for flag in ("disallow_incomplete_defs", "check_untyped_defs", "no_implicit_optional", "warn_return_any"):
                assert override.get(flag) is True, flag
    assert strict >= STRICT_CORE, STRICT_CORE - strict

    ignored: set[str] = set()
    for override in overrides:
        if override.get("ignore_errors"):
            ignored |= _modules(override)
    # WO-18: ui и integrations больше не под ignore_errors, а на втором уровне.
    assert not ignored
    level2: set[str] = set()
    for override in overrides:
        if override.get("check_untyped_defs") is True and override.get("disallow_untyped_defs") is not True:
            level2 |= _modules(override)
    assert level2 >= CHECKED_L2, CHECKED_L2 - level2

    # Строгое ядро не должно попадать под ignore_errors.
    assert not (strict & ignored)


def test_mypy_is_in_dev_extra_and_ci() -> None:
    tomllib = pytest.importorskip("tomllib")
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert any(item.startswith("mypy") for item in config["project"]["optional-dependencies"]["dev"])
    workflow = (ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")
    assert "python -m mypy" in workflow
