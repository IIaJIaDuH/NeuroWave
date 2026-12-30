"""Шкала и полосы измерителя Sound Lab. Без NumPy и Qt: экран открывается и там, где анализа нет."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

RATE = 48000
#: Окно FFT: 171 мс, шаг бинов 5,86 Гц.
WINDOW = 8192
BANDS = 64
BAND_CHOICES = (32, 64)
LOW_HZ, HIGH_HZ = 20.0, 20000.0


@dataclass(frozen=True, slots=True)
class LevelFrame:
    """Один замер. Все уровни в dBFS, полная тишина равна −inf."""

    generation: int
    captured_at: float
    bands: tuple[float, ...]  # RMS каждой из 64 полос, среднее мощностей L и R
    peak: tuple[float, float]  # L, R по отсчётам
    rms: tuple[float, float]  # L, R


def dbfs(power: float) -> float:
    """Мощность относительно единичной амплитуды в dBFS."""
    return 10.0 * math.log10(power) if power > 0.0 else -math.inf


def _band_bins() -> tuple[int, ...]:
    """Границы 64 полос в бинах FFT.

    Шаг логарифмический там, где хватает разрешения. Внизу (до ~120 Гц) он уже
    бина, поэтому каждая полоса получает ровно один свой бин: значения не
    повторяются и не дорисовываются.
    """
    step = RATE / WINDOW
    ratio = (HIGH_HZ / LOW_HZ) ** (1.0 / BANDS)
    edges = [math.ceil(LOW_HZ / step)]
    for i in range(1, BANDS + 1):
        edges.append(max(edges[-1] + 1, round(LOW_HZ * ratio**i / step)))
    return tuple(edges)


BAND_BINS = _band_bins()


def band_edges_hz(count: int) -> tuple[float, ...]:
    """Настоящие границы полос на экране, ``count + 1`` число. Край лежит между соседними бинами."""
    if count not in BAND_CHOICES:
        raise ValueError("Число полос: 32 или 64")
    return tuple((edge - 0.5) * RATE / WINDOW for edge in BAND_BINS[:: BANDS // count])


def merge_bands(bands: Sequence[float], count: int) -> tuple[float, ...]:
    """64 полосы в ``count``: складываются мощности, а не децибелы."""
    size = len(bands) // count
    if size == 1:
        return tuple(bands)
    return tuple(dbfs(sum(10.0 ** (v / 10.0) for v in bands[i : i + size])) for i in range(0, len(bands), size))
