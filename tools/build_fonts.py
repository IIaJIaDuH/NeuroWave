"""Собрать шрифты интерфейса из пакетов @fontsource (Sofia Sans, OFL 1.1).

    npm pack @fontsource/sofia-sans-semi-condensed @fontsource/sofia-sans-extra-condensed
    python tools/build_fonts.py ПАПКА_С_РАСПАКОВАННЫМИ_ПАКЕТАМИ

Исходный шрифт по умолчанию рисует болгарские формы букв. Русские формы лежат
в нём же, в таблице locl: здесь они ставятся основными. Нужны fonttools и brotli.
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

from fontTools.merge import Merger
from fontTools.ttLib import TTFont

OUT = Path(__file__).resolve().parents[1] / "src/neurowave/ui/fonts"
FACES = (
    ("Sofia Sans Semi Condensed", "sofia-sans-semi-condensed", 400, "Regular"),
    ("Sofia Sans Semi Condensed", "sofia-sans-semi-condensed", 700, "Bold"),
    ("Sofia Sans Extra Condensed", "sofia-sans-extra-condensed", 900, "Black"),
)


def russian(font: TTFont) -> None:
    table = font["GSUB"].table
    forms: dict[str, str] = {}
    for record in table.FeatureList.FeatureRecord:
        if record.FeatureTag != "locl":
            continue
        for index in record.Feature.LookupListIndex:
            for sub in table.LookupList.Lookup[index].SubTable:
                forms.update(getattr(getattr(sub, "ExtSubTable", sub), "mapping", None) or {})
    for cmap in font["cmap"].tables:
        for code, glyph in list(cmap.cmap.items()):
            cmap.cmap[code] = forms.get(glyph, glyph)


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    OUT.mkdir(parents=True, exist_ok=True)
    for family, package, weight, style in FACES:
        with tempfile.TemporaryDirectory() as tmp:
            parts = []
            for subset in ("latin", "latin-ext", "cyrillic", "cyrillic-ext"):
                source = next(Path(sys.argv[1]).rglob(f"{package}-{subset}-{weight}-normal.woff2"))
                font = TTFont(source)
                font.flavor = None
                if "GSUB" in font:
                    russian(font)
                for tag in ("GSUB", "GPOS", "GDEF", "STAT"):
                    if tag in font:
                        del font[tag]
                parts.append(str(Path(tmp) / f"{subset}.ttf"))
                font.save(parts[-1])
            merged = Merger().merge(parts)
        names = {1: family, 2: "Bold" if weight == 700 else "Regular", 4: f"{family} {style}"}
        for record in list(merged["name"].names):
            if record.nameID in names:
                merged["name"].setName(names[record.nameID], record.nameID, record.platformID, record.platEncID, record.langID)
        merged["OS/2"].usWeightClass = weight
        target = OUT / f"{family.replace(' ', '')}-{style}.ttf"
        merged.save(target)
        print(target.name, len(merged.getBestCmap()), "знаков", target.stat().st_size // 1024, "КБ")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
