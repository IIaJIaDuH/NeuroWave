"""Расчётная АЧХ профиля Sound Lab (UI-03, часть A).

Это расчёт, а не измерение: кривая получается из коэффициентов биквадов по
формулам RBJ Audio EQ Cookbook для частоты дискретизации 48 000 Гц и не
снимается с реального выхода mpv или устройства. Измеренная FFT — отдельный
этап (UI-07). Лимитер в кривую не входит: он нелинейный, поэтому расчёт
показывает только линейную часть цепи (преамп и полосы).

Модуль чистый: только стандартная библиотека ``math`` и ``cmath``, без Qt,
потоков и ввода-вывода. Формулы совпадают с тем, что уходит в mpv через
``audio/dsp_graph.py``: ``width_type=q``, ``alpha = sin(w0) / (2·Q)``,
``A = 10^(gain/40)``.
"""

from __future__ import annotations

import cmath
import math
from collections.abc import Sequence

from neurowave.audio.dsp_profiles import (
    MAX_PREAMP_DB,
    MIN_PREAMP_DB,
    AudioProfile,
    DspMode,
    EqBand,
)

SAMPLE_RATE = 48_000

# Нижняя граница для логарифма: |H| = 0 означает -∞ дБ, а график должен
# оставаться конечным. -240 дБ ниже любого слышимого эффекта.
_MAG_FLOOR = 1e-12


def log_frequencies(count: int = 128, low: float = 20.0, high: float = 20_000.0) -> tuple[float, ...]:
    """Лог-равномерная сетка частот от ``low`` до ``high`` включительно."""
    if count < 2:
        raise ValueError(f"Сетке нужно не меньше двух точек, получено {count}")
    if not (math.isfinite(low) and math.isfinite(high)) or low <= 0 or high <= low:
        raise ValueError(f"Границы сетки должны быть конечными, 0 < low < high: {low!r}, {high!r}")
    ratio = high / low
    grid = [low * ratio ** (i / (count - 1)) for i in range(count)]
    grid[-1] = high  # точная верхняя граница без погрешности степени
    grid[0] = low
    return tuple(grid)


def _check_freqs(freqs: Sequence[float], rate: int) -> None:
    if rate <= 0:
        raise ValueError(f"Частота дискретизации должна быть положительной, получено {rate}")
    nyquist = rate / 2
    for f in freqs:
        # Строго меньше Найквиста: в точке Найквиста формулы дают 0/0 у шельфов.
        if not (math.isfinite(f) and 0.0 < f < nyquist):
            raise ValueError(f"Частота {f!r} Гц вне диапазона (0, {nyquist:g}) для rate={rate}")


def _biquad_coefficients(band: EqBand, rate: int) -> tuple[list[float], list[float]]:
    """Коэффициенты (b, a) биквада RBJ для полосы: b0, b1, b2 и a0, a1, a2."""
    w0 = 2.0 * math.pi * band.frequency_hz / rate
    cos_w0 = math.cos(w0)
    alpha = math.sin(w0) / (2.0 * band.q)
    big_a = 10.0 ** (band.gain_db / 40.0)
    sqrt_a = math.sqrt(big_a)

    if band.kind == "peaking":
        b = [1.0 + alpha * big_a, -2.0 * cos_w0, 1.0 - alpha * big_a]
        a = [1.0 + alpha / big_a, -2.0 * cos_w0, 1.0 - alpha / big_a]
    elif band.kind == "lowshelf":
        b = [
            big_a * ((big_a + 1.0) - (big_a - 1.0) * cos_w0 + 2.0 * sqrt_a * alpha),
            2.0 * big_a * ((big_a - 1.0) - (big_a + 1.0) * cos_w0),
            big_a * ((big_a + 1.0) - (big_a - 1.0) * cos_w0 - 2.0 * sqrt_a * alpha),
        ]
        a = [
            (big_a + 1.0) + (big_a - 1.0) * cos_w0 + 2.0 * sqrt_a * alpha,
            -2.0 * ((big_a - 1.0) + (big_a + 1.0) * cos_w0),
            (big_a + 1.0) + (big_a - 1.0) * cos_w0 - 2.0 * sqrt_a * alpha,
        ]
    elif band.kind == "highshelf":
        b = [
            big_a * ((big_a + 1.0) + (big_a - 1.0) * cos_w0 + 2.0 * sqrt_a * alpha),
            -2.0 * big_a * ((big_a - 1.0) + (big_a + 1.0) * cos_w0),
            big_a * ((big_a + 1.0) + (big_a - 1.0) * cos_w0 - 2.0 * sqrt_a * alpha),
        ]
        a = [
            (big_a + 1.0) - (big_a - 1.0) * cos_w0 + 2.0 * sqrt_a * alpha,
            2.0 * ((big_a - 1.0) - (big_a + 1.0) * cos_w0),
            (big_a + 1.0) - (big_a - 1.0) * cos_w0 - 2.0 * sqrt_a * alpha,
        ]
    else:  # EqBand уже проверяет тип; ветка для будущих типов
        raise ValueError(f"Тип полосы {band.kind!r} не поддержан расчётом АЧХ")
    return b, a


def band_response_db(band: EqBand, freqs: Sequence[float], rate: int = SAMPLE_RATE) -> tuple[float, ...]:
    """АЧХ одной полосы в дБ на каждой частоте из ``freqs``.

    Подставляем ``z = e^{j·2π·f/rate}`` в
    ``(b0 + b1·z⁻¹ + b2·z⁻²) / (a0 + a1·z⁻¹ + a2·z⁻²)`` и берём ``20·log10|H|``.
    Полоса с нулевым усилением возвращает нули без расчёта.
    """
    _check_freqs(freqs, rate)
    if band.gain_db == 0.0:
        return tuple(0.0 for _ in freqs)
    b, a = _biquad_coefficients(band, rate)
    result: list[float] = []
    for f in freqs:
        z_inv = cmath.exp(-1j * 2.0 * math.pi * f / rate)
        z_inv2 = z_inv * z_inv
        numerator = b[0] + b[1] * z_inv + b[2] * z_inv2
        denominator = a[0] + a[1] * z_inv + a[2] * z_inv2
        magnitude = abs(numerator / denominator)
        result.append(20.0 * math.log10(max(magnitude, _MAG_FLOOR)))
    return tuple(result)


def profile_response_db(profile: AudioProfile, freqs: Sequence[float], rate: int = SAMPLE_RATE) -> tuple[float, ...]:
    """АЧХ профиля в дБ: сумма полос плюс преамп.

    Для режима PURE и для профиля без эффекта (``is_bypass()``) возвращаются
    нули: наши фильтры в цепи не участвуют. Лимитер в кривую не входит.
    """
    _check_freqs(freqs, rate)
    if profile.mode is DspMode.PURE or profile.is_bypass():
        return tuple(0.0 for _ in freqs)
    total = [profile.preamp_db] * len(freqs)
    for band in profile.bands:
        band_curve = band_response_db(band, freqs, rate)
        for i, value in enumerate(band_curve):
            total[i] += value
    return tuple(total)


def peak_gain_db(curve: Sequence[float]) -> float:
    """Максимум кривой в дБ. Для пустой кривой — 0 дБ (усиления нет)."""
    return max(curve, default=0.0)


def level_match_preamp(a: AudioProfile, b: AudioProfile, freqs: Sequence[float]) -> float:
    """Преамп для B, при котором расчётный пик B равен расчётному пику A.

    Оценка по расчёту, а не гарантия отсутствия клиппинга: лимитер и
    нелинейности не учитываются. Результат ограничен ``MIN_PREAMP_DB`` …
    ``MAX_PREAMP_DB``. Если B в режиме PURE или без эффекта, преамп на кривую
    не влияет, и функция возвращает его текущее значение без изменений.
    """
    if b.mode is DspMode.PURE:
        return b.preamp_db
    target = peak_gain_db(profile_response_db(a, freqs))
    # Пик B без его преампа: преамп добавляется ко всей кривой одной константой.
    # Для B без эффекта (is_bypass при преампе 0) база — нули, и пик B = 0 дБ.
    base_peak = peak_gain_db(profile_response_db(b.with_changes(preamp_db=0.0), freqs))
    required = target - base_peak
    return min(max(required, MIN_PREAMP_DB), MAX_PREAMP_DB)
