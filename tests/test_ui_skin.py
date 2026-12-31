"""Детали интерфейса из макетов: всё, что рисует окно, лежит в пакете."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

pytest.importorskip("PySide6.QtWidgets", exc_type=ImportError)

from PySide6.QtCore import QRectF  # noqa: E402
from PySide6.QtGui import QFont, QFontInfo, QImage, QPainter, QRawFont  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from neurowave.ui.components import skin  # noqa: E402

SOURCE = Path(skin.__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _named_in_code() -> set[str]:
    names = set(skin.CORNERS)
    for path in SOURCE.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        names |= set(re.findall(r'skin\.(?:sprite|scene)\("([\w-]+)"\)', text))
        for call in re.findall(r"skin\.put\(\s*\w+,([^\n]*)", text):
            names |= set(re.findall(r'"([a-z][\w-]+)"', call.split("QRectF")[0]))
    return names | {f"spark-{i}" for i in range(3)}


def test_every_drawn_part_is_shipped(app):
    names = _named_in_code()
    assert {"arm", "platter", "lab", "matte", "skip-on", "rocker-off"} <= names
    for name in sorted(names):
        pix = skin.sprite(name)
        assert not pix.isNull(), name
        assert pix.devicePixelRatio() == skin.DENSITY


def test_no_unused_parts(app):
    shipped = {path.stem for path in (SOURCE / "ui/skin").glob("*.webp")}
    assert shipped - _named_in_code() - {"metal", "wear"} == set()


def test_package_data_covers_parts_and_fonts():
    config = (SOURCE.parents[1] / "pyproject.toml").read_text(encoding="utf-8")
    assert '"neurowave.ui" = ["skin/*.webp", "fonts/*.ttf", "fonts/OFL.txt"]' in config
    assert (SOURCE / "ui/fonts/OFL.txt").is_file()


def test_fonts_load_with_cyrillic(app):
    assert skin.install_fonts()
    for display in (False, True):
        font: QFont = skin.face(20, display=display)
        assert QFontInfo(font).family() == (skin.DISPLAY if display else skin.TEXT)
    # QFontMetrics.inFont в PySide неверно принимает нелатинские буквы, поэтому сверяются номера глифов.
    text = "АБВГДЕЁЖЗИЙЛФЩЪЫЬЭЮЯабвдёжйлтщъыьэюяіїєNeuro0123•×"
    files = sorted((SOURCE / "ui/fonts").glob("*.ttf"))
    assert len(files) == 3
    for path in files:
        assert all(QRawFont(str(path), 16).glyphIndexesForString(text)), path.name


@pytest.mark.parametrize("name", sorted(skin.CORNERS))
@pytest.mark.parametrize("size", [(40, 24), (300, 90), (1700, 1000)])
def test_frame_reaches_every_edge(app, name, size):
    width, height = size
    image = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(0)
    with QPainter(image) as p:
        skin.nine(p, name, QRectF(0, 0, width, height))
    for x, y in ((width // 2, 2), (width // 2, height - 3), (2, height // 2), (width - 3, height // 2)):
        assert image.pixelColor(x, y).alpha() > 150, (name, size, x, y)


def test_focus_is_visible_on_keys_that_are_on(app, monkeypatch):
    from neurowave.ui.components.keys import PresetKey, PureBadge, PureSwitch

    for key in (PresetKey("Тёплый"), PureSwitch(), PureBadge()):
        key.resize(118, 150) if not isinstance(key, PureBadge) else None
        key.setChecked(True)
        monkeypatch.setattr(key, "hasFocus", lambda: False)
        plain = key.grab().toImage()
        monkeypatch.setattr(key, "hasFocus", lambda: True)
        assert key.grab().toImage() != plain, type(key).__name__
