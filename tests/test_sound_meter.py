"""Калибровка измерителя Sound Lab: спектр, пик и RMS в dBFS на известных сигналах."""

from __future__ import annotations

import math

import pytest

from neurowave.franky.levels import BAND_BINS, BANDS, RATE, WINDOW, band_edges_hz, dbfs, merge_bands


def _frames(signal, generation=3):
    """Прогнать (N, 2) отсчётов −1…1 через измеритель блоками по 20 мс."""
    np = pytest.importorskip("numpy")
    from neurowave.franky.meter import Meter

    meter = Meter(generation)
    pcm = np.clip(np.round(np.asarray(signal) * 32768), -32768, 32767).astype("<i2")
    out = [meter.push(pcm[i : i + 960].tobytes(), i / RATE) for i in range(0, len(pcm) - 959, 960)]
    return [f for f in out if f is not None]


def _sine(hz, left, right, seconds=1.0):
    np = pytest.importorskip("numpy")
    tone = np.sin(2 * np.pi * hz * np.arange(int(RATE * seconds)) / RATE)
    return np.column_stack((left * tone, right * tone))


def _band_of(hz, count):
    edges = band_edges_hz(count)
    return next(i for i in range(count) if edges[i] <= hz < edges[i + 1])


@pytest.mark.parametrize("hz", [60, 440, 997, 5000, 15000])
@pytest.mark.parametrize("count", [32, 64])
def test_sine_level_and_band(hz, count):
    frame = _frames(_sine(hz, 0.5, 0.5))[-1]
    assert frame.generation == 3
    assert frame.peak == pytest.approx((-6.02, -6.02), abs=0.1)
    assert frame.rms == pytest.approx((-9.03, -9.03), abs=0.05)
    bands = merge_bands(frame.bands, count)
    assert bands.index(max(bands)) == _band_of(hz, count)
    # Сумма мощностей полос равна RMS сигнала: шкала спектра и шкала индикатора одна.
    assert dbfs(sum(10 ** (v / 10) for v in bands)) == pytest.approx(-9.03, abs=0.1)


def test_full_scale_is_zero_peak_and_minus_three_rms():
    frame = _frames(_sine(997, 1.0, 1.0))[-1]
    assert frame.peak == pytest.approx((0, 0), abs=0.01)
    assert frame.rms == pytest.approx((-3.01, -3.01), abs=0.01)


def test_channels_are_independent():
    frame = _frames(_sine(1000, 1.0, 0.1))[-1]
    assert frame.peak == pytest.approx((0, -20), abs=0.05)
    assert frame.rms == pytest.approx((-3.01, -23.01), abs=0.05)


def test_silence_is_minus_infinity():
    np = pytest.importorskip("numpy")
    for frame in _frames(np.zeros((RATE, 2))):
        assert set(frame.bands) | set(frame.peak) | set(frame.rms) == {-math.inf}
    assert merge_bands((-math.inf,) * BANDS, 32) == (-math.inf,) * 32


def test_antiphase_is_not_cancelled():
    same, opposite = _frames(_sine(440, 0.5, 0.5))[-1], _frames(_sine(440, 0.5, -0.5))[-1]
    assert opposite.bands == pytest.approx(same.bands, abs=0.01)
    assert opposite.rms == pytest.approx((-9.03, -9.03), abs=0.05)


def test_right_channel_alone_is_in_the_spectrum():
    frame = _frames(_sine(1000, 0.0, 0.5))[-1]
    assert dbfs(sum(10 ** (v / 10) for v in frame.bands)) == pytest.approx(-12.04, abs=0.05)


def test_window_keeps_leakage_away_from_the_tone():
    frame = _frames(_sine(1003, 0.5, 0.5))[-1]
    centre = _band_of(1003, 64)
    far = [v for i, v in enumerate(frame.bands) if abs(i - centre) > 6]
    assert max(far) < -80


def test_pink_noise_has_no_false_bass_hole():
    """Полосы растут плавно: розовый шум не должен давать ступеньку больше 3,2 дБ."""
    np = pytest.importorskip("numpy")
    for count in (32, 64):
        edges = band_edges_hz(count)
        ideal = [10 * np.log10(np.log(b / a)) for a, b in zip(edges, edges[1:], strict=False)]
        assert max(abs(b - a) for a, b in zip(ideal, ideal[1:], strict=False)) < 3.2
    widths = [b - a for a, b in zip(BAND_BINS, BAND_BINS[1:], strict=False)]
    assert widths == sorted(widths)


@pytest.mark.parametrize("at", [24_100, 25_060])  # чётный и нечётный блок
def test_single_impulse_is_not_missed(at):
    np = pytest.importorskip("numpy")
    signal = np.zeros((RATE, 2))
    signal[at, 0] = -1.0
    frames = _frames(signal)
    hit = [f for f in frames if f.peak[0] > -math.inf]
    assert len(hit) == 1 and hit[0].peak == (0.0, -math.inf)
    # RMS импульса: один отсчёт на 300 мс.
    assert hit[0].rms[0] == pytest.approx(10 * math.log10(1 / (15 * 960)), abs=0.05)
    assert frames[-1].rms == (-math.inf, -math.inf)
    assert frames[-1].bands == (-math.inf,) * BANDS


def test_no_understated_levels_before_the_window_is_full():
    frames = _frames(_sine(1000, 0.5, 0.5, seconds=0.4))
    assert frames[0].captured_at * RATE + 960 >= WINDOW
    assert max(frames[0].bands) == pytest.approx(max(frames[-1].bands), abs=0.1)


def test_wrong_packet_is_rejected():
    pytest.importorskip("numpy")
    from neurowave.franky.meter import Meter

    with pytest.raises(ValueError):
        Meter(1).push(b"\0" * 100, 1.0)


def test_every_band_owns_real_bins():
    assert len(BAND_BINS) == BANDS + 1 and all(b > a for a, b in zip(BAND_BINS, BAND_BINS[1:], strict=False))
    for count in (32, 64):
        edges = band_edges_hz(count)
        assert len(edges) == count + 1 and 15 < edges[0] < 25 and 19_900 < edges[-1] < 20_100
        assert min(b - a for a, b in zip(edges, edges[1:], strict=False)) >= RATE / WINDOW - 1e-9
    with pytest.raises(ValueError):
        band_edges_hz(48)


def test_merge_adds_power_not_decibels():
    assert merge_bands((-10.0,) * BANDS, 32) == pytest.approx((-6.99,) * 32, abs=0.01)
    assert merge_bands((-10.0,) * BANDS, 64) == (-10.0,) * BANDS
