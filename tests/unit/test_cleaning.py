"""Outlier cut, time-clustering veto and minimum trial length, on synthetic data."""

import numpy as np
import pandas as pd
import pytest

from golge.config import load_config
from golge.detrend.masks import in_intervals, isolated_outliers
from golge.search import single
from golge.search.veto import calibrate, flag_bins, intervals_for

RNG = np.random.default_rng(5)
CADENCE_1800 = 1800 / 86400


def _box_flux(time: np.ndarray, t0: float, duration: float, depth: float) -> np.ndarray:
    """Return a box transit integrated over each cadence (fractional coverage)."""
    half = CADENCE_1800 / 2
    lo = np.maximum(time - half, t0 - duration / 2)
    hi = np.minimum(time + half, t0 + duration / 2)
    covered = np.clip(hi - lo, 0, None) / CADENCE_1800
    return 1.0 - depth * covered


@pytest.mark.parametrize("phase", [0.0, 0.25, 0.5, 0.75])
@pytest.mark.parametrize("depth_sigma", [6.0, 12.0, 40.0])
def test_outlier_cut_keeps_a_one_hour_transit_at_1800_s(phase: float, depth_sigma: float) -> None:
    sigma = 1e-3
    time = np.arange(0, 27, CADENCE_1800)
    t0 = time[600] + phase * CADENCE_1800
    flux = _box_flux(time, t0, 1 / 24, depth_sigma * sigma) + RNG.normal(0, sigma, time.size)
    cut = isolated_outliers(
        flux,
        np.full(time.size, 30),
        np.ones(time.size, dtype=bool),
        load_config("detrend")["outliers"],
    )
    assert not cut[np.abs(time - t0) < 1 / 24].any()


def test_outlier_cut_removes_isolated_spikes_of_both_signs() -> None:
    sigma = 1e-3
    time = np.arange(0, 27, CADENCE_1800)
    flux = 1 + RNG.normal(0, sigma, time.size)
    flux[300] += 30 * sigma
    flux[900] -= 30 * sigma
    cut = isolated_outliers(
        flux,
        np.full(time.size, 30),
        np.ones(time.size, dtype=bool),
        load_config("detrend")["outliers"],
    )
    assert cut[300]
    assert cut[900]
    assert cut.sum() <= 4


def test_trials_shorter_than_two_cadences_are_skipped() -> None:
    cfg = load_config("search")["single"]
    time = np.arange(0, 10, CADENCE_1800)
    flux = 1 + RNG.normal(0, 1e-3, time.size)
    durations = [0.5 / 24, 1 / 24, 2 / 24]
    trials = single.search_sector(
        time, [flux] * 3, CADENCE_1800, durations, {**cfg, "record_snr": -1e9}
    )
    assert {t["duration_days"] for t in trials} == {1 / 24, 2 / 24}


def _events(n_stars: int, coincident: float | None) -> pd.DataFrame:
    rows = []
    for star in range(n_stars):
        times = list(RNG.uniform(0, 27, 3))
        if coincident is not None:
            times.append(coincident + RNG.uniform(-0.2, 0.2))
        rows.extend(
            {"tic_id": star, "sector": 30, "camera": 1, "ccd": 2, "t0_btjd": t} for t in times
        )
    return pd.DataFrame(rows)


def test_veto_flags_a_time_shared_by_many_stars() -> None:
    cfg = load_config("search")["veto"]
    spans = {30: (0.0, 27.0)}
    bins = flag_bins(_events(12, coincident=13.5), spans, cfg, 3.0)
    flagged = bins[bins["flagged"]]
    assert len(flagged) >= 1
    assert in_intervals(
        np.array([13.5]), list(zip(flagged.start_btjd, flagged.stop_btjd, strict=True))
    ).all()
    assert intervals_for(bins, [(30, 1, 2)])[30]
    assert intervals_for(bins, [(30, 1, 3)]) == {}


def test_veto_calibration_returns_a_grid_value() -> None:
    cfg = {**load_config("search")["veto"], "n_trials": 10}
    chosen, table = calibrate(_events(12, coincident=None), {30: (0.0, 27.0)}, cfg, 1)
    assert chosen in [float(v) for v in cfg["n_sigma_grid"]]
    assert table["null_flagged_fraction"].is_monotonic_decreasing
