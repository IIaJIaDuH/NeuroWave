"""Расчётная АЧХ Sound Lab (UI-03, часть A): чистая математика без Qt и IO."""

from __future__ import annotations

import ast
import inspect
from pathlib import Path

import pytest

from neurowave.audio.dsp_profiles import (
    MAX_PREAMP_DB,
    MIN_PREAMP_DB,
    AudioProfile,
    DspMode,
    EqBand,
    Limiter,
)
from neurowave.ui.data import eq_curve
from neurowave.ui.data.eq_curve import (
    SAMPLE_RATE,
    band_response_db,
    log_frequencies,
    level_match_preamp,
    peak_gain_db,
    profile_response_db,
)

ROOT = Path(__file__).resolve().parent.parent
EQ_CURVE_SRC = ROOT / "src" / "neurowave" / "ui" / "data" / "eq_curve.py"

GRID = log_frequencies()


def _profile(
    *,
    pid: str = "p",
    preamp_db: float = 0.0,
    bands: tuple[EqBand, ...] = (),
    mode: DspMode = DspMode.ENHANCED,
    limiter: Limiter | None = None,
) -> AudioProfile:
    return AudioProfile(
        id=pid,
        name=f"Профиль {pid}",
        mode=mode,
        preamp_db=preamp_db,
        bands=bands,
        limiter=limiter or Limiter(),
    )


# --- сигнатуры и константы -----------------------------------------------------


def test_sample_rate_is_48k() -> None:
    assert SAMPLE_RATE == 48_000


def test_public_signatures_match_plan() -> None:
    params = {name: p.default for name, p in inspect.signature(log_frequencies).parameters.items()}
    assert params == {"count": 128, "low": 20.0, "high": 20_000.0}

    params = {name: p.default for name, p in inspect.signature(band_response_db).parameters.items()}
    assert list(params) == ["band", "freqs", "rate"]
    assert params["rate"] == SAMPLE_RATE

    params = {name: p.default for name, p in inspect.signature(profile_response_db).parameters.items()}
    assert list(params) == ["profile", "freqs", "rate"]
    assert params["rate"] == SAMPLE_RATE

    assert list(inspect.signature(peak_gain_db).parameters) == ["curve"]
    assert list(inspect.signature(level_match_preamp).parameters) == ["a", "b", "freqs"]


def test_public_functions_have_full_annotations() -> None:
    funcs = [log_frequencies, band_response_db, profile_response_db, peak_gain_db, level_match_preamp]
    for func in funcs:
        sig = inspect.signature(func)
        for name, param in sig.parameters.items():
            assert param.annotation is not inspect.Parameter.empty, f"{func.__name__}.{name}"
        assert sig.return_annotation is not inspect.Signature.empty, func.__name__


# --- log_frequencies -------------------------------------------------------------


def test_log_frequencies_default_length_and_ends() -> None:
    grid = log_frequencies()
    assert isinstance(grid, tuple)
    assert len(grid) == 128
    assert grid[0] == pytest.approx(20.0, abs=1e-9)
    assert grid[-1] == pytest.approx(20_000.0, abs=1e-6)


def test_log_frequencies_strictly_increasing() -> None:
    grid = log_frequencies()
    assert all(a < b for a, b in zip(grid, grid[1:], strict=False))


def test_log_frequencies_is_geometric() -> None:
    grid = log_frequencies(count=10, low=100.0, high=10_000.0)
    ratios = [b / a for a, b in zip(grid, grid[1:], strict=False)]
    assert max(ratios) - min(ratios) < 1e-9
    assert ratios[0] == pytest.approx(10 ** (2 / 9), rel=1e-9)


def test_log_frequencies_custom_bounds() -> None:
    grid = log_frequencies(count=5, low=50.0, high=5_000.0)
    assert len(grid) == 5
    assert grid[0] == pytest.approx(50.0)
    assert grid[-1] == pytest.approx(5_000.0)


@pytest.mark.parametrize(
    "kwargs",
    [{"count": 1}, {"count": 0}, {"low": 0.0}, {"low": -5.0}, {"low": 1000.0, "high": 500.0}],
)
def test_log_frequencies_rejects_bad_arguments(kwargs: dict[str, float]) -> None:
    with pytest.raises(ValueError):
        log_frequencies(**kwargs)  # type: ignore[arg-type]


# --- band_response_db: формулы RBJ -----------------------------------------------


def test_peaking_at_center_equals_gain() -> None:
    band = EqBand("peaking", 1000.0, gain_db=6.0, q=1.0)
    curve = band_response_db(band, (1000.0,))
    assert curve[0] == pytest.approx(6.0, abs=0.05)


def test_peaking_negative_gain_at_center() -> None:
    band = EqBand("peaking", 2000.0, gain_db=-9.0, q=2.0)
    curve = band_response_db(band, (2000.0,))
    assert curve[0] == pytest.approx(-9.0, abs=0.05)


def test_peaking_three_octaves_away_at_q1_is_small() -> None:
    band = EqBand("peaking", 1000.0, gain_db=6.0, q=1.0)
    freqs = (125.0, 8000.0)  # три октавы вниз и вверх
    curve = band_response_db(band, freqs)
    assert all(abs(value) < 0.5 for value in curve)


def test_lowshelf_dc_gain_equals_gain() -> None:
    band = EqBand("lowshelf", 200.0, gain_db=6.0)
    curve = band_response_db(band, (1e-6,))
    assert curve[0] == pytest.approx(6.0, abs=1e-3)


def test_lowshelf_plus6_at_20hz_and_zero_at_20khz() -> None:
    band = EqBand("lowshelf", 200.0, gain_db=6.0)
    low, high = band_response_db(band, (20.0, 20_000.0))
    assert low == pytest.approx(6.0, abs=0.5)
    assert abs(high) < 0.05


def test_highshelf_plus6_at_20khz_and_zero_at_20hz() -> None:
    band = EqBand("highshelf", 5000.0, gain_db=6.0)
    low, high = band_response_db(band, (20.0, 20_000.0))
    assert abs(low) < 0.05
    assert high == pytest.approx(6.0, abs=0.5)


def test_highshelf_is_mirror_of_lowshelf() -> None:
    low_shelf = band_response_db(EqBand("lowshelf", 300.0, gain_db=4.0), GRID)
    high_shelf = band_response_db(EqBand("highshelf", 300.0, gain_db=4.0), GRID)
    # Зеркальность: highshelf(f) ≈ gain - lowshelf(f) при том же f0 и усилении.
    for lo, hi in zip(low_shelf, high_shelf, strict=True):
        assert hi == pytest.approx(4.0 - lo, abs=0.05)


@pytest.mark.parametrize("kind", ["peaking", "lowshelf", "highshelf"])
def test_zero_gain_gives_zeros(kind: str) -> None:
    band = EqBand(kind, 1000.0, gain_db=0.0, q=1.0)
    assert all(value == 0.0 for value in band_response_db(band, GRID))


def test_band_response_returns_tuple_of_requested_length() -> None:
    curve = band_response_db(EqBand("peaking", 1000.0, gain_db=3.0), (100.0, 1000.0, 10_000.0))
    assert isinstance(curve, tuple)
    assert len(curve) == 3


@pytest.mark.parametrize("bad", [0.0, -10.0, SAMPLE_RATE / 2, SAMPLE_RATE])
def test_band_response_rejects_frequencies_outside_0_nyquist(bad: float) -> None:
    with pytest.raises(ValueError):
        band_response_db(EqBand("peaking", 1000.0, gain_db=3.0), (bad,))


def test_band_response_rejects_non_positive_rate() -> None:
    with pytest.raises(ValueError):
        band_response_db(EqBand("peaking", 1000.0, gain_db=3.0), (1000.0,), rate=0)


# --- profile_response_db ---------------------------------------------------------


def test_profile_sums_bands_and_preamp() -> None:
    bands = (EqBand("peaking", 1000.0, gain_db=4.0, q=1.0), EqBand("peaking", 4000.0, gain_db=-3.0, q=1.5))
    base = profile_response_db(_profile(bands=bands), GRID)
    parts = [band_response_db(b, GRID) for b in bands]
    actual = profile_response_db(_profile(bands=bands, preamp_db=2.5), GRID)
    for i in range(len(GRID)):
        assert actual[i] == pytest.approx(parts[0][i] + parts[1][i] + 2.5, abs=1e-9)
        assert base[i] == pytest.approx(parts[0][i] + parts[1][i], abs=1e-9)


def test_profile_sum_equals_sum_of_band_responses() -> None:
    bands = (EqBand("lowshelf", 150.0, gain_db=3.0), EqBand("peaking", 2000.0, gain_db=-4.0, q=2.0))
    profile = _profile(bands=bands)
    total = profile_response_db(profile, GRID)
    parts = [band_response_db(b, GRID) for b in bands]
    for i, value in enumerate(total):
        assert value == pytest.approx(parts[0][i] + parts[1][i], abs=1e-9)


def test_preamp_shifts_whole_curve() -> None:
    bands = (EqBand("highshelf", 6000.0, gain_db=5.0),)
    without = profile_response_db(_profile(bands=bands), GRID)
    with_preamp = profile_response_db(_profile(bands=bands, preamp_db=-4.0), GRID)
    assert all(b - a == pytest.approx(-4.0, abs=1e-9) for a, b in zip(without, with_preamp, strict=True))


def test_flat_enhanced_profile_is_zeros() -> None:
    assert all(value == 0.0 for value in profile_response_db(_profile(), GRID))


def test_pure_mode_is_zeros_even_with_bands_and_preamp() -> None:
    profile = _profile(
        preamp_db=-6.0,
        bands=(EqBand("peaking", 1000.0, gain_db=12.0, q=1.0),),
        mode=DspMode.PURE,
    )
    assert all(value == 0.0 for value in profile_response_db(profile, GRID))


def test_bypass_profile_is_zeros() -> None:
    profile = _profile()
    assert profile.is_bypass()
    assert all(value == 0.0 for value in profile_response_db(profile, GRID))


def test_limiter_is_not_in_curve() -> None:
    bands = (EqBand("peaking", 1000.0, gain_db=3.0, q=1.0),)
    plain = profile_response_db(_profile(bands=bands), GRID)
    limited = profile_response_db(
        _profile(bands=bands, limiter=Limiter(enabled=True, ceiling_dbfs=-6.0)), GRID
    )
    assert plain == limited


# --- peak_gain_db ----------------------------------------------------------------


def test_peak_gain_is_max() -> None:
    assert peak_gain_db((-3.0, 1.5, 0.2)) == 1.5


def test_peak_gain_of_cut_only_curve_is_negative_max() -> None:
    assert peak_gain_db((-6.0, -2.0, -4.0)) == -2.0


def test_peak_gain_of_empty_curve_is_zero() -> None:
    assert peak_gain_db(()) == 0.0


# --- level_match_preamp ----------------------------------------------------------


def test_level_match_makes_peaks_equal_within_range() -> None:
    a = _profile(pid="a", bands=(EqBand("peaking", 1000.0, gain_db=6.0, q=1.0),))
    b = _profile(pid="b", bands=(EqBand("peaking", 1000.0, gain_db=3.0, q=1.0),))
    new_preamp = level_match_preamp(a, b, GRID)
    assert MIN_PREAMP_DB <= new_preamp <= MAX_PREAMP_DB
    matched = b.with_changes(preamp_db=new_preamp)
    peak_a = peak_gain_db(profile_response_db(a, GRID))
    peak_b = peak_gain_db(profile_response_db(matched, GRID))
    assert peak_b == pytest.approx(peak_a, abs=0.05)


def test_level_match_ignores_existing_preamp_of_b() -> None:
    a = _profile(pid="a", bands=(EqBand("peaking", 1000.0, gain_db=6.0, q=1.0),))
    b_plain = _profile(pid="b", bands=(EqBand("peaking", 1000.0, gain_db=3.0, q=1.0),))
    b_hot = b_plain.with_changes(preamp_db=5.0)
    assert level_match_preamp(a, b_plain, GRID) == pytest.approx(level_match_preamp(a, b_hot, GRID), abs=1e-9)


def test_level_match_clamps_to_max_preamp() -> None:
    a = _profile(pid="a", bands=(EqBand("peaking", 1000.0, gain_db=20.0, q=1.0),))
    b = _profile(pid="b")  # плоский профиль: пик 0 дБ
    assert level_match_preamp(a, b, GRID) == MAX_PREAMP_DB


def test_level_match_clamps_to_min_preamp() -> None:
    a = _profile(pid="a", preamp_db=-10.0)  # пик -10 дБ
    b = _profile(pid="b", bands=(EqBand("peaking", 1000.0, gain_db=24.0, q=1.0),))
    assert level_match_preamp(a, b, GRID) == MIN_PREAMP_DB


def test_level_match_pure_b_keeps_its_preamp() -> None:
    # PURE не применяет наши фильтры и преамп: подбирать нечего.
    a = _profile(pid="a", bands=(EqBand("peaking", 1000.0, gain_db=6.0, q=1.0),))
    b = _profile(pid="b", preamp_db=-2.0, mode=DspMode.PURE)
    assert level_match_preamp(a, b, GRID) == -2.0


def test_level_match_pure_a_targets_zero_peak() -> None:
    a = _profile(pid="a", mode=DspMode.PURE, bands=(EqBand("peaking", 1000.0, gain_db=9.0, q=1.0),))
    b = _profile(pid="b", bands=(EqBand("peaking", 1000.0, gain_db=4.0, q=1.0),))
    new_preamp = level_match_preamp(a, b, GRID)
    matched = b.with_changes(preamp_db=new_preamp)
    assert peak_gain_db(profile_response_db(matched, GRID)) == pytest.approx(0.0, abs=0.05)


# --- модуль: без Qt, потоков и IO ------------------------------------------------

FORBIDDEN_IMPORTS = {
    "PySide6",
    "PyQt5",
    "PyQt6",
    "threading",
    "socket",
    "os",
    "pathlib",
    "subprocess",
    "numpy",
}


def test_module_imports_no_qt_threads_or_io() -> None:
    tree = ast.parse(EQ_CURVE_SRC.read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
            imported.add(node.module.split(".")[0])
    assert not imported & FORBIDDEN_IMPORTS, imported & FORBIDDEN_IMPORTS


def test_module_does_not_call_open_or_print() -> None:
    tree = ast.parse(EQ_CURVE_SRC.read_text(encoding="utf-8"))
    calls = {
        node.func.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    }
    assert not calls & {"open", "print", "input", "exec", "eval"}


def test_module_only_uses_stdlib_math_and_cmath() -> None:
    tree = ast.parse(EQ_CURVE_SRC.read_text(encoding="utf-8"))
    stdlib_ok = {"__future__", "math", "cmath", "collections", "typing", "neurowave"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name.split(".")[0] in stdlib_ok, alias.name
        elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
            assert node.module.split(".")[0] in stdlib_ok, node.module


def test_module_imports_types_from_dsp_profiles() -> None:
    assert eq_curve.AudioProfile is AudioProfile
    assert eq_curve.EqBand is EqBand
    assert eq_curve.DspMode is DspMode
    assert eq_curve.MIN_PREAMP_DB == MIN_PREAMP_DB
    assert eq_curve.MAX_PREAMP_DB == MAX_PREAMP_DB

