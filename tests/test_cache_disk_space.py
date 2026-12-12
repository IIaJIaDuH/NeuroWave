"""Место на диске под кеш: нехватка против квоты (BE-01, A3).

`shutil.disk_usage` подменяется: тест не зависит от реального диска.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from neurowave.storage import cache as cache_module
from neurowave.storage.cache import DiskShortage, disk_shortage, shortage_text

GB = 1024**3


def _fake_usage(monkeypatch: pytest.MonkeyPatch, free: int, seen: list[Path] | None = None) -> None:
    def usage(path: str) -> SimpleNamespace:
        if seen is not None:
            seen.append(Path(path))
        return SimpleNamespace(total=10 * GB, used=10 * GB - free, free=free)

    monkeypatch.setattr(shutil, "disk_usage", usage)


def test_shortage_when_free_space_below_quota(tmp_path, monkeypatch) -> None:
    _fake_usage(monkeypatch, free=int(3.2 * GB))
    result = disk_shortage(tmp_path, 5 * GB)
    assert result == DiskShortage(free_bytes=int(3.2 * GB), quota_bytes=5 * GB)


def test_no_shortage_when_space_is_enough(tmp_path, monkeypatch) -> None:
    _fake_usage(monkeypatch, free=6 * GB)
    assert disk_shortage(tmp_path, 5 * GB) is None


def test_no_shortage_exactly_at_quota(tmp_path, monkeypatch) -> None:
    _fake_usage(monkeypatch, free=5 * GB)
    assert disk_shortage(tmp_path, 5 * GB) is None


def test_zero_quota_never_reports_shortage(tmp_path, monkeypatch) -> None:
    _fake_usage(monkeypatch, free=0)
    assert disk_shortage(tmp_path, 0) is None


def test_os_error_is_not_a_shortage(tmp_path, monkeypatch) -> None:
    def broken(path: str) -> None:
        raise OSError("нет доступа")

    monkeypatch.setattr(shutil, "disk_usage", broken)
    assert disk_shortage(tmp_path, 5 * GB) is None


def test_missing_directory_checks_nearest_existing_ancestor(tmp_path, monkeypatch) -> None:
    seen: list[Path] = []
    _fake_usage(monkeypatch, free=GB, seen=seen)
    missing = tmp_path / "a" / "b" / "media"
    assert disk_shortage(missing, 5 * GB) is not None
    assert seen == [tmp_path]


def test_used_bytes_by_cache_are_not_a_shortage(tmp_path, monkeypatch) -> None:
    """Место, которое занял сам кеш, освободится вытеснением: не нехватка."""
    _fake_usage(monkeypatch, free=2 * GB)
    assert disk_shortage(tmp_path, 5 * GB) is not None
    assert disk_shortage(tmp_path, 5 * GB, used_bytes=3 * GB) is None


def test_shortage_text_format(tmp_path) -> None:
    text = shortage_text(DiskShortage(free_bytes=int(3.2 * GB), quota_bytes=5 * GB))
    assert text == "свободно 3.2 ГБ — меньше квоты кеша 5 ГБ"


def test_shortage_text_drops_trailing_zero_and_keeps_fraction(tmp_path) -> None:
    text = shortage_text(DiskShortage(free_bytes=GB // 2, quota_bytes=GB))
    assert text == "свободно 0.5 ГБ — меньше квоты кеша 1 ГБ"


def test_module_exports_are_public() -> None:
    assert cache_module.disk_shortage is disk_shortage
