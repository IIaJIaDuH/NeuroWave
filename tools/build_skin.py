"""Собрать детали интерфейса из макетов владельца.

    python tools/build_skin.py ПАПКА_С_МАКЕТАМИ

В папке лежат home, wave, library, now, franky, soundlab (webp или png, 1366×768).
Сами макеты в репозиторий не входят. Нужны numpy, scipy, opencv-python-headless
и Pillow: только для сборки, плееру они не требуются.

Из макетов берутся материалы: металл, винты, ручки, рамы, тумблеры, тонарм.
Подписи, стрелки и числа стираются: их рисует окно по настоящим данным.
"""

from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image
from scipy import ndimage as nd

OUT = Path(__file__).resolve().parents[1] / "src/neurowave/ui/skin"
Z = 2  # плотность спрайтов: 2 пикселя на логический
Arr = np.ndarray


class Kit:
    def __init__(self, folder: Path) -> None:
        self.src: dict[str, Arr] = {}
        for name in ("home", "wave", "library", "now", "franky", "soundlab"):
            path = next(p for p in folder.iterdir() if p.stem == name)
            self.src[name] = np.asarray(Image.open(path).convert("RGB"), dtype=np.float32)

    def cut(self, name: str, x0: float, y0: float, x1: float, y1: float) -> Arr:
        """Фрагмент с двойной плотностью и лёгкой резкостью после увеличения."""
        part = self.src[name][round(y0) : round(y1), round(x0) : round(x1)]
        big = cv2.resize(part, None, fx=Z, fy=Z, interpolation=cv2.INTER_LANCZOS4)
        return np.clip(big + 0.55 * (big - cv2.GaussianBlur(big, (0, 0), 1.6)), 0, 255)


def save(name: str, rgb: Arr, alpha: Arr | None = None, quality: int = 92) -> None:
    data = np.clip(rgb, 0, 255).astype(np.uint8)
    if alpha is not None:
        data = np.dstack([data, np.clip(alpha * 255, 0, 255).astype(np.uint8)])
    path = OUT / f"{name}.webp"
    Image.fromarray(data).save(path, quality=quality, method=6, alpha_quality=95)
    print(f"{name:12} {data.shape[1]}×{data.shape[0]}  {path.stat().st_size // 1024} КБ")


def axes(w: float, h: float) -> tuple[Arr, Arr]:
    """Логические координаты центров пикселей."""
    y, x = np.mgrid[0 : round(h * Z), 0 : round(w * Z)].astype(np.float32)
    return (x + 0.5) / Z, (y + 0.5) / Z


def step(d: Arr, soft: float) -> Arr:
    """1 внутри (d < 0), плавно 0 снаружи."""
    return np.clip(0.5 - d / soft, 0, 1)


def box(x: Arr, y: Arr, x0: float, y0: float, x1: float, y1: float, r: float) -> Arr:
    """Расстояние до скруглённого прямоугольника."""
    qx = np.abs(x - (x0 + x1) / 2) - (x1 - x0) / 2 + r
    qy = np.abs(y - (y0 + y1) / 2) - (y1 - y0) / 2 + r
    return np.hypot(np.maximum(qx, 0), np.maximum(qy, 0)) + np.minimum(np.maximum(qx, qy), 0) - r


def polygon(w: int, h: int, points: list[tuple[float, float]], ox: float, oy: float, soft: float = 0.8) -> Arr:
    big = np.zeros((h * Z * 4, w * Z * 4), np.uint8)
    pts = np.array([[(px - ox) * Z * 4, (py - oy) * Z * 4] for px, py in points], np.int32)
    cv2.fillPoly(big, [pts], 255, cv2.LINE_AA)
    mask = cv2.resize(big, (w * Z, h * Z), interpolation=cv2.INTER_AREA).astype(np.float32) / 255
    return cv2.GaussianBlur(mask, (0, 0), soft)


def heal(rgb: Arr, mask: Arr, radius: int = 5) -> Arr:
    return cv2.inpaint(np.clip(rgb, 0, 255).astype(np.uint8), (mask > 0).astype(np.uint8), radius, cv2.INPAINT_TELEA).astype(
        np.float32
    )


def strip(rgb: Arr, axis: int) -> Arr:
    """Полоса и её отражение: стыкуется сама с собой."""
    return np.concatenate([rgb, np.flip(rgb, axis)], axis)


# --- корпуса -------------------------------------------------------------
def nine(
    kit: Kit,
    name: str,
    source: str,
    bounds: tuple[int, int, int, int],
    corner: int,
    runs: tuple[tuple[int, int], tuple[int, int]],
    alpha,
    rim: int,
) -> None:
    """Рама из девяти частей: углы целиком, стороны полосами, середина пустая."""
    x0, y0, x1, y1 = bounds
    (hx0, hx1), (vy0, vy1) = runs
    w, h = 2 * (hx1 - hx0), 2 * (vy1 - vy0)
    c, r = corner * Z, rim * Z
    rgb = np.zeros((2 * c + h * Z, 2 * c + w * Z, 3), np.float32)
    rgb[:c, :c] = kit.cut(source, x0, y0, x0 + corner, y0 + corner)
    rgb[:c, -c:] = kit.cut(source, x1 - corner, y0, x1, y0 + corner)
    rgb[-c:, :c] = kit.cut(source, x0, y1 - corner, x0 + corner, y1)
    rgb[-c:, -c:] = kit.cut(source, x1 - corner, y1 - corner, x1, y1)
    rgb[:r, c:-c] = strip(kit.cut(source, hx0, y0, hx1, y0 + rim), 1)
    rgb[-r:, c:-c] = strip(kit.cut(source, hx0, y1 - rim, hx1, y1), 1)
    rgb[c:-c, :r] = strip(kit.cut(source, x0, vy0, x0 + rim, vy1), 0)
    rgb[c:-c, -r:] = strip(kit.cut(source, x1 - rim, vy0, x1, vy1), 0)
    W, H = w + 2 * corner, h + 2 * corner
    x, y = axes(W, H)
    save(name, rgb, alpha(x, y, W, H))


def solid_rim(full: float, fade: float, screw: float, radius: float):
    """Кромка и винты непрозрачны, дальше к середине деталь растворяется в общем металле."""

    def alpha(x: Arr, y: Arr, w: float, h: float) -> Arr:
        dx, dy = np.minimum(x, w - x), np.minimum(y, h - y)
        rim = np.clip((fade - np.minimum(dx, dy)) / (fade - full), 0, 1)
        bolts = step(np.hypot(dx - screw, dy - screw) - radius, 3) if radius else 0
        return np.maximum(rim, bolts)

    return alpha


def opening(left: float, top: float, right: float, bottom: float, radius: float, soft: float):
    def alpha(x: Arr, y: Arr, w: float, h: float) -> Arr:
        return 1 - step(box(x, y, left, top, w - right, h - bottom, radius), soft)

    return alpha


def cases(kit: Kit) -> None:
    nine(kit, "plate", "soundlab", (252, 91, 1129, 429), 32, ((460, 580), (180, 300)), solid_rim(7, 13, 15.5, 10.5), 13)
    nine(kit, "tag", "franky", (1117, 67, 1292, 104), 13, ((1150, 1240), (81, 90)), solid_rim(3, 6, 6.5, 4), 6)
    nine(kit, "frame", "soundlab", (1154, 125, 1341, 261), 28, ((1184, 1234), (153, 223)), opening(16, 15.5, 16, 28, 6, 1.6), 28)
    nine(kit, "bezel", "franky", (212, 62, 1042, 626), 66, ((330, 470), (210, 350)), opening(31, 27, 30, 28, 38, 3), 32)


def texture() -> None:
    """Шлифованный чёрный металл, бесшовный в обе стороны."""
    rng = np.random.default_rng(1931)
    n = 512
    brushed = nd.gaussian_filter(rng.normal(size=(n, n)), (0.7, 26), mode="wrap")
    grit = nd.gaussian_filter(rng.normal(size=(n, n)), 0.8, mode="wrap")
    stain = nd.gaussian_filter(rng.normal(size=(n, n)), 42, mode="wrap")
    mottled = nd.gaussian_filter(rng.normal(size=(n, n)), 9, mode="wrap")
    level = 18.5 + 2.1 * brushed / brushed.std() + 1.1 * grit / grit.std()
    level += 2.0 * stain / stain.std() + 0.9 * mottled / mottled.std()
    scratches = np.zeros((n, n), np.float32)
    for _ in range(70):
        x, y, length = rng.integers(n), rng.integers(n), rng.integers(8, 70)
        slope = rng.normal(0, 0.10)
        for i in range(length):
            scratches[round(y + slope * i) % n, (x + i) % n] += rng.uniform(1.5, 5) * np.sin(np.pi * i / length)
    level = level + scratches
    save("metal", np.dstack([level * 1.01, level * 1.0, level * 0.985]), quality=94)
    pit = nd.gaussian_filter(rng.normal(size=(n // 2, 2 * n)), (1.1, 2.6), mode="wrap")
    big = nd.gaussian_filter(rng.normal(size=(n // 2, 2 * n)), (10, 26), mode="wrap")
    wear = np.clip((pit / pit.std() + 0.9 * big / big.std() - 1.75) * 1.4, 0, 0.72)
    save("wear", np.zeros((n // 2, 2 * n, 3)), wear)


def paper() -> None:
    """Состаренная бумага стрелочного прибора."""
    rng = np.random.default_rng(7)
    x, y = axes(320, 180)
    u, v = x / 320 - 0.5, y / 180 - 0.5
    light = 1.03 - 0.52 * np.abs(u) ** 2.2 * 2.2 - 0.55 * np.clip(-v - 0.22, 0, 1) - 0.32 * np.clip(v, 0, 1)
    stain = nd.gaussian_filter(rng.normal(size=x.shape), 22)
    speck = nd.gaussian_filter(rng.normal(size=x.shape), 1.0)
    light += 0.012 * stain / stain.std() + 0.018 * speck / speck.std()
    save("paper", np.dstack([light * c for c in (197, 178, 134)]))


# --- органы управления -----------------------------------------------------
def disc(kit: Kit, name: str, source: str, cx: float, cy: float, r: float, wedge: float = 0) -> None:
    side = int(r + 3)
    rgb = kit.cut(source, cx - side, cy - side, cx + side, cy + side)
    x, y = axes(2 * side, 2 * side)
    dx, dy = x - side - (cx - round(cx)), y - side - (cy - round(cy))
    if wedge:  # стереть указатель: взять соседний сектор ободка
        turned = nd.shift(rgb, (0, 0, 0))
        for shift, sign in ((wedge * 2.2, 1), (-wedge * 2.2, -1)):
            m = cv2.getRotationMatrix2D((side * Z, side * Z), shift, 1)
            piece = cv2.warpAffine(rgb, m, (rgb.shape[1], rgb.shape[0]), flags=cv2.INTER_CUBIC)
            half = (dx * sign >= 0) & (dy < 0)
            turned[half] = piece[half]
        near = step(np.abs(np.degrees(np.arctan2(dx, -dy))) - wedge, 5) * (dy < 3)
        near = np.maximum(near, step(np.maximum(np.abs(dx) - 4, np.maximum(dy - 1, -dy - r)), 2))
        rgb = turned * near[..., None] + rgb * (1 - near[..., None])
        rgb = cv2.GaussianBlur(rgb, (0, 0), 0.6) * near[..., None] + rgb * (1 - near[..., None])
    save(name, rgb, step(np.hypot(dx, dy) - r + 0.6, 2.2))


def controls(kit: Kit) -> None:
    disc(kit, "knob", "wave", 304, 347, 27.5, wedge=13)
    disc(kit, "dial", "library", 1294, 697, 33)

    rgb = kit.cut("soundlab", 381, 210, 411, 262)
    x, y = axes(30, 52)
    save("fader", rgb, step(box(x, y, 2, 2.4, 28, 48.5, 3), 1.2))

    rgb = kit.cut("soundlab", 721, 478, 781, 548)
    x, y = axes(60, 70)
    alpha = np.maximum(step(np.hypot(x - 30, y - 38) - 27.5, 1.6), step(np.hypot(x - 30.4, y - 13.5) - 10.4, 1.4))
    ring = np.hypot(x - 30, y - 38) < 26
    green = np.clip(rgb[..., 1] - rgb[..., [0, 2]].max(-1), 0, 60) * ~ring
    rgb[..., 1] -= green
    save("toggle", rgb, alpha)

    for name, x0 in (("rocker-on", 1174), ("rocker-off", 1270)):
        rgb = kit.cut("franky", x0, 135, x0 + 66, 226)
        x, y = axes(66, 91)
        save(name, rgb, step(box(x, y, 5, 3, 60, 85, 11), 6))

    rgb = kit.cut("home", 476, 229, 536, 318)
    x, y = axes(60, 89)
    alpha = step(box(x, y, 1, 1, 58, 87, 6), 1.5)
    save("power-on", rgb, alpha)
    grey = rgb.mean(-1, keepdims=True) * np.array([1.0, 0.98, 0.95])
    lit = np.clip((rgb[..., 1:2] - rgb[..., 2:3]) / 50, 0, 1)
    save("power-off", rgb * (1 - lit) + grey * 0.24 * lit, alpha)


def skip(kit: Kit) -> None:
    x0, y0, w, h = 1066, 298, 298, 152
    rgb = kit.cut("wave", x0, y0, x0 + w, y0 + h)
    x, y = axes(w, h)
    lum = rgb.mean(-1)
    lcd = (x > 1178 - x0) & (x < 1318 - x0) & (y > 351 - y0) & (y < 396 - y0)
    base = cv2.GaussianBlur(cv2.dilate(rgb.astype(np.uint8), np.ones((25, 25))).astype(np.float32), (0, 0), 12).mean(-1)
    ink = lcd & (lum < base - 10)
    ink = cv2.dilate(ink.astype(np.uint8), np.ones((7, 7)))
    rgb = heal(rgb, ink, 9)
    soft = cv2.GaussianBlur(rgb, (0, 0), 7)
    m = cv2.GaussianBlur(lcd.astype(np.float32), (0, 0), 4)[..., None]
    rgb = rgb * (1 - m) + soft * m
    text = (x > 1128 - x0) & (x < 1294 - x0) & (y > 421 - y0) & (y < 440 - y0)
    rgb = heal(rgb, text, 4)
    grain = np.random.default_rng(3).normal(0, 1.3, rgb.shape[:2])
    rgb[text] += grain[text][:, None]
    alpha = step(box(x, y, 1.5, 1.5, w - 1.5, h - 1.5, 8), 2)
    save("skip-on", rgb, alpha)
    sat = np.clip((np.abs(rgb[..., 1] - rgb[..., 2]) - 12) / 40, 0, 1)
    red = np.clip((rgb[..., 0] - rgb[..., 1] - 12) / 40, 0, 1)
    lit = np.maximum(sat, red)[..., None]
    lit[: round(22 * Z)] *= 0.3
    save("skip-off", rgb * (1 - lit) + rgb.mean(-1, keepdims=True) * np.array([0.42, 0.44, 0.4]) * lit, alpha)


def gauge(kit: Kit) -> None:
    """Рама большого прибора с дугообразным окном. Окно пустое: шкалу рисует плеер."""
    x0, y0, w, h = 1066, 287, 278, 107
    rgb = kit.cut("franky", x0, y0, x0 + w, y0 + h)
    top = [(1080 + i, 344.5 - 42.5 * (1 - abs((i - 125.5) / 125.5) ** 2.05)) for i in range(0, 252, 3)]
    hole = polygon(w, h, [*top, (1331, 384), (1328, 387.6), (1083, 387.6), (1080, 384)], x0, y0, 1.1)
    # Огонёк стрелки задевает раму рядом с окном: берём отражение левой половины.
    x, y = axes(w, h)
    save("gauge", rgb, step(box(x, y, 0.8, 0.8, w - 1, h + 9, 7), 1.5) * (1 - hole))


# --- проигрыватель ----------------------------------------------------------
ARM = [
    (655.6, 372.4), (727.2, 322.2), (734.5, 326.5), (747, 318), (757, 307.2), (764, 306), (785, 296.6), (795.5, 288.5),
    (803.5, 278.5), (809, 266.5), (811.5, 250), (811.7, 228), (814.4, 211), (820.4, 198), (829, 185), (836, 172.5),
    (824, 170), (809.5, 164), (812, 136), (816.6, 112), (827.5, 104.2), (857, 115), (857, 106), (859, 97), (867, 87),
    (880, 79), (892, 77.8), (905, 82), (914.5, 93), (917.6, 107), (912.5, 122), (905, 132), (896, 136.5), (889, 137),
    (898.2, 152.5), (888.6, 163.6), (864, 156), (852, 177.5), (843, 190), (833.4, 204), (828.4, 220), (827.4, 241),
    (825, 262), (819.6, 278), (810.6, 291), (797, 302), (782, 311), (770.5, 317.5), (758, 328.5), (745, 338),
    (745.8, 341.6), (677, 392.6),
]  # fmt: skip
LIFT = [
    (862, 200), (874, 197), (886, 206), (881, 219), (873, 234), (884, 286), (890, 306), (893.5, 316), (889, 326),
    (878, 326), (873, 317), (877, 302), (865, 236), (861, 212),
]  # fmt: skip


def tonearm(kit: Kit) -> None:
    x0, y0, w, h = 648, 72, 276, 328
    save("arm", kit.cut("now", x0, y0, x0 + w, y0 + h), polygon(w, h, ARM, x0, y0))
    x0, y0, w, h = 766, 112, 172, 220
    rgb = kit.cut("now", x0, y0, x0 + w, y0 + h)
    x, y = axes(w, h)
    under = polygon(w, h, ARM, x0, y0, 3) > 0.02
    rgb = heal(rgb, under, 9)
    d = np.hypot((x + x0 - 851) / 80, (y + y0 - 183) / 63.5)
    alpha = np.maximum(step((d - 1) * 70, 2), polygon(w, h, LIFT, x0, y0))
    save("arm-base", rgb, alpha)


def platter() -> None:
    """Диск и опорный стол в наклоне макета. Этикетку рисует окно."""
    r = 273.0
    pad = 46
    side = 2 * (r + pad)
    x, y = axes(side, side)
    dx, dy = x - side / 2, y - side / 2
    rad = np.hypot(dx, dy)
    ang = np.degrees(np.arctan2(dy, dx)) % 360  # 0 справа, по часовой стрелке
    rng = np.random.default_rng(33)

    def beam(center: float, width: float) -> Arr:
        return np.exp(-(((ang - center + 180) % 360 - 180) / width) ** 2)

    rgb = np.zeros((*x.shape, 3), np.float32)
    # стол: тёмный металл с двумя рядами стробоскопических точек
    table = 24 + 34 * beam(205, 50) + 20 * beam(15, 40)
    rgb += table[..., None] * np.array([1, 0.97, 0.93])
    for ring, count, size in ((265.5, 232, 2.4), (257.5, 226, 2.4), (250, 218, 2.1)):
        phase = (ang / 360 * count) % 1 - 0.5
        spot = np.hypot(phase * 2 * np.pi * ring / count, rad - ring)
        rgb = rgb * (1 - 0.9 * step(spot - size, 1.3)[..., None])
    edge = np.exp(-(((rad - 271.4) / 1.1) ** 2)) + 0.5 * np.exp(-(((rad - 245.4) / 0.9) ** 2))
    rgb += (edge * (70 + 90 * beam(215, 60) + 60 * beam(330, 40)))[..., None] * np.array([1, 0.98, 0.95])
    # пластинка
    disc_r = 243.0
    radial = np.interp(rad, np.arange(0, 330, 0.5), nd.gaussian_filter1d(rng.normal(size=660), 0.75))
    fine = np.interp(rad, np.arange(0, 330, 0.25), rng.normal(size=1320))
    shine = 74 * beam(228, 20) + 46 * beam(205, 11) + 60 * beam(46, 19) + 24 * beam(68, 9) + 30 * beam(322, 16)
    shine += 20 * beam(150, 20) + 7
    vinyl = 9 + 1.45 * shine * (0.62 + 0.30 * radial + 0.15 * fine)
    for gap in (118, 137, 161, 190, 214, 232):
        vinyl *= 1 - 0.75 * np.exp(-(((rad - gap) / 1.0) ** 2))
    dead = (rad < 128) & (rad > 98)
    vinyl = np.where(dead, 8 + shine * 0.26 * (1 + 0.1 * radial), vinyl)
    tint = np.stack([1 - 0.12 * beam(322, 30), np.ones_like(rad) * 0.985, 0.97 + 0.30 * beam(322, 34)], -1)
    on = step(rad - disc_r, 1.2)[..., None]
    rgb = rgb * (1 - on) + vinyl[..., None] * tint * on
    rgb += (np.exp(-(((rad - 242) / 0.9) ** 2)) * (16 + shine))[..., None]
    rgb *= (1 - 0.8 * np.exp(-(((rad - 245.8) / 1.8) ** 2)))[..., None]
    hole = step(rad - 99, 1.2)[..., None]
    rgb = rgb * (1 - hole) + 10 * hole
    rgb += (np.exp(-(((rad - 100.5) / 0.8) ** 2)) * 40)[..., None]
    alpha = step(rad - r, 1.2)
    # неоновый контур: лайм слева, фиолетовый и голубой справа
    lime, cyan, violet = beam(178, 38), beam(38, 26) + 0.8 * beam(302, 14), beam(338, 26) + 0.55 * beam(78, 16)
    color = lime[..., None] * np.array([196, 247, 53.0]) + cyan[..., None] * np.array([48, 178, 255.0])
    color += violet[..., None] * np.array([150, 82, 255.0])
    line = np.exp(-(((rad - 272.4) / 1.35) ** 2))
    halo = 0.42 * np.exp(-np.abs(rad - 272) / 9) + 0.12 * np.exp(-np.abs(rad - 272) / 24)
    halo *= np.clip((side / 2 - rad) / 22, 0, 1)
    glow = (line + halo)[..., None] * color
    inside = alpha[..., None]
    out_a = np.clip(glow.max(-1) / 255, 0, 1) * (1 - alpha) + alpha
    out = np.where(inside > 0.5, rgb + glow * 0.9, glow / np.maximum(out_a, 1e-3)[..., None])
    size = (round(side * Z), round(side * Z * 0.83))
    rgba = np.dstack([np.clip(out, 0, 255), out_a * 255]).astype(np.float32)
    rgba[..., :3] *= rgba[..., 3:] / 255
    flat = cv2.resize(rgba, size, interpolation=cv2.INTER_AREA)
    a = np.maximum(flat[..., 3:] / 255, 1e-3)
    save("platter", flat[..., :3] / a, flat[..., 3] / 255)


# --- лаборатория ------------------------------------------------------------
def bolt_path(rng, a, b, rough: float, depth: int = 7) -> Arr:
    pts = np.array([a, b], np.float32)
    for _ in range(depth):
        mid = (pts[:-1] + pts[1:]) / 2
        seg = pts[1:] - pts[:-1]
        normal = np.stack([-seg[:, 1], seg[:, 0]], -1)
        mid += normal * rng.normal(0, rough, len(mid))[:, None]
        out = np.empty((len(pts) + len(mid), 2), np.float32)
        out[::2], out[1::2] = pts, mid
        pts = out
    return pts


def lightning(w: int, h: int, bolts, seed: int) -> tuple[Arr, Arr]:
    """Ветвистые разряды: белое ядро и цветное сияние."""
    rng = np.random.default_rng(seed)
    total = np.zeros((h * Z, w * Z, 3), np.float32)
    for a, b, color, width in bolts:
        layer = np.zeros((h * Z, w * Z), np.float32)
        main = bolt_path(rng, a, b, 0.17)
        paths = [(main, width)]
        for _ in range(7):
            i = rng.integers(len(main) // 8, len(main) - 8)
            tail = (main[-1] - main[i]) * rng.uniform(0.25, 0.7)
            turn = rng.uniform(0.35, 1.05) * rng.choice([-1, 1])
            tail = np.array([tail[0] * np.cos(turn) - tail[1] * np.sin(turn), tail[0] * np.sin(turn) + tail[1] * np.cos(turn)])
            paths.append((bolt_path(rng, main[i], main[i] + tail, 0.2, 6), width * 0.5))
        for pts, thick in paths:
            for i in range(len(pts) - 1):
                k = thick * (1 - 0.65 * i / len(pts))
                p, q = (tuple(np.round(v * Z * 8).astype(int).tolist()) for v in pts[i : i + 2])
                cv2.line(layer, p, q, float(min(1, 0.35 + k * 0.5)), max(1, round(k * Z * 0.72)), cv2.LINE_AA, 3)
        core = cv2.GaussianBlur(layer, (0, 0), 0.7 * Z)
        glow = cv2.GaussianBlur(layer, (0, 0), 3.2 * Z) * 1.9 + cv2.GaussianBlur(layer, (0, 0), 13 * Z) * 2.6
        tone = np.array(color, np.float32)
        total += core[..., None] * (tone * 0.5 + 150) * 1.15 + glow[..., None] * tone
    alpha = np.clip(total.max(-1) / 255, 0, 1)
    fade = np.minimum.reduce([*(np.clip(v / 14, 0, 1) for v in (lambda x, y: (x, y, w - x, h - y))(*axes(w, h)))])
    return total / np.maximum(alpha, 1e-3)[..., None], alpha * fade


VIOLET, BLUE, LIME, CYAN = (142, 62, 255), (40, 120, 255), (170, 240, 30), (40, 220, 235)


def laboratory(kit: Kit) -> None:
    x0, y0, w, h = 243, 89, 770, 509
    rgb = kit.cut("franky", x0, y0, x0 + w, y0 + h)
    x, y = axes(w, h)
    X, Y = x + x0, y + y0
    for bx0, by0, bx1, by1 in ((261, 107, 349, 133), (889, 106, 998, 149)):
        rgb = heal(rgb, (X > bx0) & (X < bx1) & (Y > by0) & (Y < by1), 7)
    # Персонаж макета не нужен: остаются только края лаборатории.
    left = np.interp(Y, [89, 270, 330, 420, 598], [486, 452, 384, 330, 300])
    right = np.interp(Y, [89, 300, 370, 440, 598], [768, 775, 862, 905, 950])
    keep = np.maximum(step(X - left + 26, 52), step(right + 26 - X, 52))
    keep = keep * np.where(X < 628, np.interp(Y, [385, 412], [1, 0]), np.interp(Y, [430, 505], [1, 0]))
    haze = np.zeros_like(rgb)
    for cx, cy, r, color in ((450, 250, 210, (30, 10, 66)), (800, 240, 220, (5, 26, 56)), (628, 330, 260, (12, 9, 28))):
        haze += np.exp(-(np.hypot(X - cx, (Y - cy) * 1.1) / r) ** 2)[..., None] * np.array(color)
    out = rgb * keep[..., None] + (haze + 4) * (1 - keep[..., None])
    vignette = np.clip(1.12 - 0.5 * np.hypot((X - 628) / 420, (Y - 330) / 330) ** 2.4, 0.2, 1)
    out *= (vignette * np.interp(Y, [430, 598], [1, 0.42]))[..., None]
    save("lab", out, quality=88)
    arcs, alpha = lightning(
        500, 260, [((120, -6), (196, 250), VIOLET, 2.0), ((30, 40), (170, 180), VIOLET, 1.3),
                   ((420, -6), (330, 236), BLUE, 1.9), ((488, 60), (352, 190), BLUE, 1.2)], 21)  # fmt: skip
    save("storm", arcs, alpha, quality=86)
    hub = (90, 70)
    for i, seed in enumerate((5, 14, 29)):
        rng = np.random.default_rng(seed + 100)
        rays = []
        for color, base in ((VIOLET, 165), (LIME, 55), (CYAN, 95), (VIOLET, 205), (CYAN, 250), (LIME, 295)):
            a = np.radians(base + rng.uniform(-22, 22))
            reach = rng.uniform(38, 64)
            rays.append((hub, (hub[0] + reach * np.cos(a) * 1.25, hub[1] + reach * np.sin(a)), color, 1.15))
        arcs, alpha = lightning(180, 140, rays, seed)
        sx, sy = axes(180, 140)
        core = np.exp(-(np.hypot(sx - hub[0], sy - hub[1]) / 9) ** 1.5)
        arcs = arcs * (1 - core[..., None]) + np.array([232, 214, 255]) * core[..., None]
        save(f"spark-{i}", arcs, np.maximum(alpha, core), quality=86)


def matte() -> None:
    """Силуэт Франки по его же рисунку: ровный фон вокруг становится прозрачным.

    Рисунок не меняется. Запас вокруг контура закрывает покачивание головы.
    """
    art = np.asarray(Image.open(OUT.parents[1] / "franky/art/Franky_v2.png").convert("RGB")).copy()
    n = art.shape[0]
    mask = np.zeros((n + 2, n + 2), np.uint8)
    flags = 4 | (255 << 8) | cv2.FLOODFILL_MASK_ONLY | cv2.FLOODFILL_FIXED_RANGE
    for seed in ((3, 3), (n - 4, 3), (n - 4, n // 2), (n - 4, 900), (3, 300)):
        cv2.floodFill(art, mask, seed, 0, (13,) * 3, (13,) * 3, flags)
    figure = (mask[1:-1, 1:-1] == 0).astype(np.uint8)
    figure = cv2.morphologyEx(figure, cv2.MORPH_OPEN, np.ones((5, 5)))
    figure = cv2.dilate(figure, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (17, 17)))
    soft = cv2.GaussianBlur(figure.astype(np.float32), (0, 0), 6)
    x = np.arange(n) / n
    soft *= np.clip(np.minimum(x / 0.055, (1 - x) / 0.04), 0, 1) ** 1.3
    save("matte", np.zeros((n // 2, n // 2, 3)), cv2.resize(soft, (n // 2, n // 2), interpolation=cv2.INTER_AREA))


def shelf(kit: Kit) -> None:
    rgb = kit.cut("library", 440, 388, 1200, 408)
    x, y = axes(760, 20)
    save("wood", strip(rgb, 1), np.tile(np.clip((20 - y) / 3, 0, 1), (1, 2)))


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    OUT.mkdir(parents=True, exist_ok=True)
    kit = Kit(Path(sys.argv[1]))
    cases(kit)
    texture()
    paper()
    controls(kit)
    skip(kit)
    gauge(kit)
    tonearm(kit)
    platter()
    laboratory(kit)
    shelf(kit)
    matte()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
