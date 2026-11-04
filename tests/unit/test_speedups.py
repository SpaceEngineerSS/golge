"""Speed-ups of 2026-11-04 reproduce the code they replaced exactly (synthetic data).

Each test keeps the replaced implementation verbatim as the reference and
asserts bit-identical outputs.
"""

from collections.abc import Mapping
from typing import Any

import numpy as np
import pytest

from golge.config import load_config
from golge.detrend.masks import orbit_ids
from golge.search import aliases, noise, null
from golge.search.single import box_statistics
from golge.search.stitch import StarLightCurve

RNG = np.random.default_rng(20261104)


# --- references: the code before the speed-ups, verbatim ---------------------


def old_scramble(lc: StarLightCurve, detrended: np.ndarray, seed: int, gap: float) -> np.ndarray:
    rng = np.random.default_rng(seed)
    out = np.full(detrended.shape, np.nan)
    for value in np.unique(lc.sector):
        idx = np.flatnonzero((lc.sector == value) & np.isfinite(detrended))
        if idx.size < 2:
            out[idx] = detrended[idx]
            continue
        orbit = orbit_ids(lc.time[idx], gap)
        blocks = [detrended[idx[orbit == o]] for o in np.unique(orbit)]
        rolled = [np.roll(b, int(rng.integers(0, b.size))) for b in blocks]
        order = rng.permutation(len(rolled))
        out[idx] = np.concatenate([rolled[i] for i in order])
    return out


def old_robust_sigma(values: np.ndarray) -> float:
    finite = values[np.isfinite(values)]
    if finite.size < 2:
        return float("nan")
    return float(1.4826 * np.median(np.abs(finite - np.median(finite))))


def old_red_noise(time: np.ndarray, residual: np.ndarray, d: float, sigma_w: float) -> float:
    finite = np.isfinite(residual)
    t, r = time[finite], residual[finite]
    if t.size < 4:
        return float("nan")
    index = np.floor((t - t.min()) / d).astype(int)
    counts = np.bincount(index)
    sums = np.bincount(index, weights=r)
    populated = counts >= max(2, int(np.median(counts[counts > 0]) // 2))
    if populated.sum() < 3:
        return 0.0
    means = sums[populated] / counts[populated]
    sigma_bin = old_robust_sigma(means)
    n = float(np.median(counts[populated]))
    excess = sigma_bin**2 - sigma_w**2 / n
    return float(np.sqrt(excess)) if excess > 0 else 0.0


def old_epoch_test(
    data: tuple[np.ndarray, np.ndarray, np.ndarray],
    epoch: tuple[float, float],
    event: tuple[float, float],
    noise_: tuple[float, float],
    cfg: Mapping[str, Any],
) -> str:
    t_good, residual, cadence = data
    centre, sigma_m = epoch
    duration, depth = event
    half = float(cfg["timing_z"]) * sigma_m
    lo, hi = centre - half - duration / 2, centre + half + duration / 2
    first, last = np.searchsorted(t_good, [lo, hi])
    if last <= first:
        return "none"
    covered = (last - first) * float(np.median(cadence[first:last])) / (hi - lo)
    if covered < float(cfg["prune_min_coverage"]):
        return "partial"
    step = max(duration * float(cfg["scan_step_fraction"]), 1e-4)
    centres = np.arange(centre - half, centre + half + step / 2, step)
    mean, count = box_statistics(t_good, residual, centres, duration)
    sigma_w, sigma_r = noise_
    sigma = np.sqrt(sigma_w**2 / np.maximum(count, 1) + sigma_r**2)
    usable = count * float(np.median(cadence[first:last])) / duration >= float(
        cfg["prune_min_coverage"]
    )
    if not usable.any():
        return "partial"
    reach = -mean[usable] + float(cfg["prune_n_sigma"]) * sigma[usable]
    needed = (1.0 - float(cfg["depth_tolerance"])) * depth
    return "allows" if bool(np.any(reach >= needed)) else "prunes"


def old_product_by_sector(lc: StarLightCurve) -> dict[int, str]:
    out: dict[int, str] = {}
    for sector, product in zip(lc.sector, lc.product, strict=True):
        out.setdefault(int(sector), str(product))
    return out


# --- synthetic light curves ----------------------------------------------------


def _lc(seed: int) -> StarLightCurve:
    rng = np.random.default_rng(seed)
    parts, sectors, products = [], [], []
    for k, sector in enumerate((61, 12, 62, 90)):  # not in time order on purpose
        start = 100.0 * k
        cadence = (200.0 if sector > 55 else 1800.0) / 86400
        orbit1 = np.arange(start, start + 12.0, cadence)
        orbit2 = np.arange(start + 13.2, start + 26.0, cadence)
        t = np.concatenate([orbit1, orbit2])
        parts.append(t)
        sectors.append(np.full(t.size, sector))
        products.append(np.full(t.size, "QLP" if k % 2 else "TESS-SPOC", dtype=object))
    time = np.concatenate(parts)
    n = time.size
    return StarLightCurve(
        tic_id=1,
        time=time,
        flux=1 + rng.normal(0, 1e-3, n),
        flux_err=np.full(n, 1e-3),
        quality=np.zeros(n, dtype=np.int64),
        flux_err_method=np.full(n, "product", dtype=object),
        sector=np.concatenate(sectors),
        product=np.concatenate(products),
        cadence_s=np.full(n, 200.0),
        photometry={"QLP": "TGLC", "TESS-SPOC": "SAP"},
        synthetic=True,
    )


def _detrended(lc: StarLightCurve, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    flux = 1 + rng.normal(0, 1e-3, lc.time.size) + 5e-4 * np.sin(lc.time)
    flux[rng.random(lc.time.size) < 0.05] = np.nan
    flux[(lc.sector == 90) & (lc.time > 313.0)] = np.nan  # a whole orbit masked
    return flux


@pytest.mark.parametrize("seed", range(6))
def test_scramble_with_a_shared_layout_is_bit_identical(seed: int) -> None:
    lc = _lc(seed)
    flux = _detrended(lc, seed)
    layout = null.scramble_layout(lc, np.isfinite(flux), 0.5)
    for r in range(4):
        expected = old_scramble(lc, flux, seed + 1_000_003 * r, 0.5)
        got = null.scramble(lc, flux, seed + 1_000_003 * r, 0.5, layout=layout)
        assert np.array_equal(got, expected, equal_nan=True)
        assert np.array_equal(
            null.scramble(lc, flux, seed + 1_000_003 * r, 0.5), expected, equal_nan=True
        )


def test_layouts_are_shared_only_between_equal_masks() -> None:
    lc = _lc(1)
    a, b = _detrended(lc, 1), _detrended(lc, 2)
    la, la2, lb = null._layouts(lc, [a, a.copy(), b], 0.5)  # noqa: SLF001
    assert la is la2
    assert lb is not la


@pytest.mark.parametrize("size", [2, 3, 4, 5, 10, 11, 1000, 1001])
def test_median_is_numpy_median_exactly(size: int) -> None:
    for _ in range(50):
        floats = RNG.normal(0, 1, size)
        floats[: size // 3] = floats[0]  # ties
        ints = RNG.integers(0, 50, size)
        assert noise.median(floats) == float(np.median(floats))
        assert noise.median(ints) == float(np.median(ints))


@pytest.mark.parametrize("seed", range(10))
def test_robust_sigma_and_red_noise_are_bit_identical(seed: int) -> None:
    rng = np.random.default_rng(seed)
    time = np.sort(rng.uniform(0, 27, 3000))
    residual = rng.normal(0, 1e-3, time.size) + 3e-4 * np.sin(time * 3)
    residual[rng.random(time.size) < 0.03] = np.nan
    sigma = noise.robust_sigma(residual)
    assert sigma == old_robust_sigma(residual)
    for d in (0.08, 0.3, 1.0, 2.5):
        assert noise.red_noise(time, residual, d, sigma) == old_red_noise(time, residual, d, sigma)


def _alias_data(seed: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Near-continuous synthetic coverage with holes, and dips on a 27 d period."""
    rng = np.random.default_rng(seed)
    time = np.arange(0.0, 425.0, 0.01)
    keep = np.ones(time.size, dtype=bool)
    for centre in rng.uniform(10, 415, 25):  # holes, some on predicted epochs
        keep &= np.abs(time - centre) > rng.uniform(0.2, 3.0)
    residual = rng.normal(0, 1e-3, time.size)
    for t_m in 5.0 + 27.0 * np.arange(16):  # the true period: 405 / 15
        residual[np.abs(time - t_m) < 0.15] -= 3e-3
    return time[keep], residual[keep], np.full(int(keep.sum()), 0.01)


@pytest.mark.parametrize("seed", range(4))
def test_epoch_outcomes_are_identical_to_the_per_epoch_tests(seed: int) -> None:
    cfg = load_config("search")["aliases"]
    data = _alias_data(seed)
    event_noise = ((0.3, 3e-3), (1e-3, 2e-4))
    seen: set[str] = set()
    for n in range(1, 31):
        timing = ((5.0, 410.0), (0.01 * (seed + 1), 0.02))
        got = aliases.epoch_outcomes(data, timing, n, event_noise, cfg)
        expected = [
            old_epoch_test(data, (t_m, s_m), event_noise[0], event_noise[1], cfg)
            for _, t_m, s_m, _ in got
        ]
        assert [row[3] for row in got] == expected
        seen.update(expected)
    assert {"prunes", "allows", "partial"} <= seen


def test_sector_helpers_are_exact_and_keep_first_appearance_order() -> None:
    lc = _lc(3)
    assert lc.product_by_sector() == old_product_by_sector(lc)
    assert list(lc.product_by_sector()) == list(old_product_by_sector(lc))
    assert lc.sectors() == sorted({int(s) for s in lc.sector})
