"""Register the original Franky artwork and export transparent WebP sprites.

Run with Pillow installed. See the rig README for the source and output paths.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

EYES = ("neutral", "angry", "closed", "wink-left", "wink-right", "wide")
MOUTHS = ("smile", "grin", "smirk", "laugh", "pucker", "grimace", "talk", "surprised")
EFFECTS = {
    "waveform": (0, 0, 1448, 260),
    "ear-left": (0, 250, 460, 560),
    "equalizer": (460, 250, 990, 560),
    "ear-right": (990, 250, 1448, 560),
    "sparks": (0, 550, 1448, 850),
    "rings": (0, 850, 1448, 1086),
}

PADDING = 80
TORSO_Y = 642
HEAD_Y = 174
HEAD_HEIGHT = 660
NECK_EXTENSION = 76


def _trim(image: Image.Image) -> Image.Image:
    alpha = image.getchannel("A").point(lambda value: 0 if value < 10 else value)
    image.putalpha(alpha)
    bounds = alpha.getbbox()
    if bounds is None:
        raise ValueError("Source crop contains no art")
    return image.crop(bounds)


def _mouth_patch(sheet: Image.Image, index: int) -> Image.Image:
    column, row = index % 4, index // 4
    left = column * 362 + 85
    top = 225 if row == 0 else 675
    patch = sheet.crop((left, top, left + 205, top + 100))
    mask = Image.new("L", patch.size)
    ImageDraw.Draw(mask).ellipse((15, 12, 190, 88), fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(13))

    # Fade the separately illustrated nose above the lip shape.
    fade = Image.new("L", (1, mask.height))
    fade.putdata([round(255 * max(0.0, min(1.0, (y - 18) / 20))) for y in range(mask.height)])
    patch.putalpha(ImageChops.multiply(mask, fade.resize(mask.size)))
    return patch


def _neon(crop: Image.Image) -> Image.Image:
    # Keep the bright, saturated pixels in the printed symbol/ring. Generate a
    # broader halo from that mask, retaining the original sprite's silhouette.
    _, saturation, value = crop.convert("HSV").split()
    chroma = saturation.point(lambda x: max(0, min(255, (x - 48) * 3)))
    highlights = value.point(lambda x: max(0, min(255, (x - 117) * 2)))
    core = ImageChops.multiply(chroma, highlights)
    core = ImageChops.multiply(core, crop.getchannel("A"))
    halo = core.filter(ImageFilter.GaussianBlur(6)).point(lambda x: min(255, x * 2))
    edge = Image.new("L", crop.size)
    ImageDraw.Draw(edge).rounded_rectangle((5, 5, crop.width - 6, crop.height - 6), radius=10, fill=255)
    halo = ImageChops.multiply(halo, edge.filter(ImageFilter.GaussianBlur(4)))
    # Extend the original neon colors into adjacent pixels before compositing.
    diffuse = crop.convert("RGB").filter(ImageFilter.GaussianBlur(4))
    glow = ImageChops.lighter(crop.convert("RGB"), diffuse).convert("RGBA")
    glow.putalpha(ImageChops.multiply(ImageChops.lighter(core, halo), crop.getchannel("A")))
    return glow


def _extend_neck(image: Image.Image) -> Image.Image:
    # Extend only the lower throat so the original edge stays below the shirt
    # opening throughout head rotation. The face, bolts and stitches keep their fit.
    stretch_from = 566
    extension = image.crop((0, stretch_from, image.width, image.height))
    extension = extension.resize((image.width, extension.height + NECK_EXTENSION), Image.Resampling.BICUBIC)
    result = Image.new("RGBA", (image.width, image.height + NECK_EXTENSION))
    result.paste(image.crop((0, 0, image.width, stretch_from)))
    result.paste(extension, (0, stretch_from))
    return result


def _front_collar(torso: Image.Image) -> tuple[Image.Image, tuple[int, int, int, int]]:
    # Trace the inside rim of the fitted shirt opening in torso sprite pixels.
    # It must stay in front of the rotating neck and behind both headphone cups.
    rim = (
        (410, 126), (445, 141), (466, 155), (471, 174), (480, 190), (495, 203),
        (515, 215), (536, 224), (558, 230), (582, 234), (605, 236), (629, 237),
        (653, 236), (675, 233), (698, 228), (720, 220), (741, 210), (760, 198),
        (775, 184), (783, 169), (784, 155), (804, 141), (844, 126),
    )
    left, top, right, bottom = 410, 124, 845, 290
    image = torso.crop((left, top, right, bottom))
    polygon = (*rim, (right, bottom), (left, bottom))
    scale = 4
    mask = Image.new("L", (image.width * scale, image.height * scale))
    ImageDraw.Draw(mask).polygon([((x - left) * scale, (y - top) * scale) for x, y in polygon], fill=255)
    mask = mask.resize(image.size, Image.Resampling.LANCZOS)
    image.putalpha(ImageChops.multiply(image.getchannel("A"), mask))
    return image, (left, TORSO_Y + top, image.width, image.height)


def build(source: Path, output: Path) -> None:
    sprite_dir = output / "sprites"
    sprite_dir.mkdir(parents=True, exist_ok=True)
    layers: list[dict] = []
    fitted: dict[str, tuple[Image.Image, int, int]] = {}

    def load(name: str) -> Image.Image:
        with Image.open(source / f"{name}.png") as item:
            return item.convert("RGBA")

    def save(sprite_id: str, image: Image.Image, *, lossless: bool = False) -> str:
        filename = f"sprites/{sprite_id}.webp"
        image.save(output / filename, "WEBP", quality=90, method=3, lossless=lossless)
        return filename

    def register(
        sprite_id: str,
        image: Image.Image,
        placement: tuple[int, int, int, int],
        depth: int,
        parent: str = "head",
        *,
        trim: bool = True,
        lossless: bool = False,
    ) -> None:
        x, y, width, height = placement
        if trim:
            image = _trim(image)
        image = image.resize((width, height), Image.Resampling.LANCZOS)
        fitted[sprite_id] = (image, x, y)
        layers.append({
            "id": sprite_id, "src": save(sprite_id, image, lossless=lossless), "x": x + PADDING, "y": y + PADDING,
            "width": width, "height": height, "z": depth, "parent": parent,
        })

    headphones = load("headphones-components")
    register("torso", load("torso"), (0, TORSO_Y, 1254, 975), 0, "stage")
    with Image.open(sprite_dir / "torso.webp") as torso:
        collar, placement = _front_collar(torso.convert("RGBA"))
    register("collar-front", collar, placement, 4, "stage", trim=False, lossless=True)
    register("headphone-band", headphones.crop((0, 0, 1448, 500)), (252, 120, 750, 300), 1)
    head = _trim(load("head-base")).resize((407, HEAD_HEIGHT), Image.Resampling.LANCZOS)
    register("head-base", _extend_neck(head), (423, HEAD_Y, 407, HEAD_HEIGHT + NECK_EXTENSION), 2, trim=False)
    mouths = load("mouth-sheet")
    for index, name in enumerate(MOUTHS):
        register(f"mouth-{name}", _mouth_patch(mouths, index), (522, 548, 210, 102), 3)
    register("hair", load("hair"), (310, 0, 635, 541), 5)
    register("visor", load("visor"), (414, 401, 430, 108), 6)
    eyes = load("eyes-sheet")
    for index, name in enumerate(EYES):
        left, top = (index % 3) * 724, (index // 3) * 362
        cell = _trim(eyes.crop((left, top, left + 724, top + 362)))
        # The base head already contains brows. Keep the eyes and eyelids only.
        cell = cell.crop((0, int(cell.height * 0.32), cell.width, cell.height))
        register(f"eyes-{name}", cell, (473, 417, 310, 53), 7)
    register("headphone-left", headphones.crop((0, 500, 724, 1086)), (228, 354, 230, 330), 8)
    register("headphone-right", headphones.crop((724, 500, 1448, 1086)), (796, 354, 230, 330), 9)

    lights = []
    for name, source_id, placement, parent in (
        ("ear-left", "headphone-left", (232, 437, 122, 210), "head"),
        ("ear-right", "headphone-right", (900, 437, 123, 210), "head"),
        ("visor-left", "visor", (438, 428, 127, 73), "head"),
        ("visor-right", "visor", (691, 428, 127, 73), "head"),
        ("equalizer", "torso", (532, TORSO_Y + 381, 199, 149), "stage"),
    ):
        image, source_x, source_y = fitted[source_id]
        x, y, width, height = placement
        offset_x, offset_y = x - source_x, y - source_y
        crop = image.crop((offset_x, offset_y, offset_x + width, offset_y + height))
        sprite_id = f"light-{name}"
        register(sprite_id, _neon(crop), placement, 10, parent, trim=False)
        lights.append(sprite_id)

    # Unplaced decorative FX remain available as separate transparent sprites.
    effect_sheet = load("fx-sheet")
    effects = [save(f"fx-{name}", _trim(effect_sheet.crop(box))) for name, box in EFFECTS.items()]
    manifest = {
        "version": 1,
        "stage": {"width": 1254 + PADDING * 2, "height": 1254 + PADDING},
        "neckPivot": {"x": 627 + PADDING, "y": 800 + PADDING},
        "sprites": layers,
        "expressions": {
            "eyes": {name: f"eyes-{name}" for name in EYES},
            "mouth": {name: f"mouth-{name}" for name in MOUTHS},
        },
        "lights": lights,
        "effects": effects,
    }
    (output / "franky-rig.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, help="Directory containing the original PNGs")
    parser.add_argument("--output", type=Path, required=True, help="Directory for the manifest and sprites")
    args = parser.parse_args()
    build(args.source, args.output)
