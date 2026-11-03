"""Outlier cut, time-clustering veto and minimum trial length, on synthetic data."""

import numpy as np
import pandas as pd
import pytest

from golge.config import load_config
from golge.detrend.biweight import detrend
from golge.detrend.masks import in_intervals, isolated_outliers
from golge.search import single
from golge.search.flags import binned, sector_correlations, star_flags
from golge.search.pipeline import local_masked_flux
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


@pytest.mark.parametrize("t0", [0.3, 5.0, 11.9, 13.2, 25.8])
def test_local_masked_detrend_equals_the_full_sector_detrend(t0: float) -> None:
    # Two orbits with a gap, a slow trend, noise and a few bad cadences.
    time = np.concatenate([np.arange(0, 12, 200 / 86400), np.arange(13, 26, 200 / 86400)])
    flux = 1 + 2e-3 * np.sin(time / 3) + RNG.normal(0, 1e-3, time.size)
    flux[np.abs(time - t0) < 0.2] -= 4e-3
    ok = np.ones(time.size, dtype=bool)
    ok[::97] = False
    sector = np.full(time.size, 30)
    window, half_width = 2.0, 0.4
    full = detrend(time, flux, ok, sector, window, exclude=np.abs(time - t0) < half_width)
    search = detrend(time, flux, ok, sector, window)
    local = local_masked_flux((time, flux, ok, sector), search, (t0, half_width), window)
    assert np.array_equal(np.isnan(full), np.isnan(local))
    finite = np.isfinite(full)
    assert local[finite] == pytest.approx(full[finite], rel=0, abs=1e-12)


def test_cross_star_flag_marks_a_shared_signal_only() -> None:
    cfg = load_config("search")["cross_star"]
    time = np.arange(0, 27, 600 / 86400)
    shared = 3e-3 * np.sin(2 * np.pi * time / 2.3)
    series, placement = {}, {}
    for tic, signal in ((1, shared), (2, -shared), (3, 0.0)):
        resid = signal + RNG.normal(0, 5e-3, time.size)
        series[(tic, 30)] = binned(time, resid, float(cfg["bin_hours"]))
        placement[(tic, 30)] = (4, 2)
    correlations = sector_correlations(series, placement, int(cfg["min_common_bins"]))
    flags = star_flags(correlations, [1, 2, 3], cfg).set_index("tic_id")
    assert flags.loc[1, "cross_star_flag"]
    assert flags.loc[2, "cross_star_flag"]
    assert not flags.loc[3, "cross_star_flag"]


def test_a_segment_with_nonpositive_flux_is_dropped_whole() -> None:
    from golge.detrend.masks import build_masks  # noqa: PLC0415
    from golge.search.stitch import StarLightCurve  # noqa: PLC0415

    time = np.concatenate([np.arange(0, 27, CADENCE_1800), np.arange(30, 57, CADENCE_1800)])
    flux = 1 + RNG.normal(0, 1e-3, time.size)
    second = time >= 30
    flux[second & (time < 31)] = -0.2  # 1 of 27 days at or below zero flux
    n = time.size
    lc = StarLightCurve(
        tic_id=1,
        time=time,
        flux=flux,
        flux_err=np.full(n, 1e-3),
        quality=np.zeros(n, dtype=np.int64),
        flux_err_method=np.full(n, "product", dtype=object),
        sector=np.where(second, 18, 17),
        product=np.full(n, "TGLC", dtype=object),
        cadence_s=np.full(n, 1800.0),
        photometry={"TGLC": "TGLC"},
        synthetic=True,
    )
    result = build_masks(lc, load_config("detrend")["masks"])
    assert not result.good[second].any()
    assert result.good[~second].mean() > 0.9
    assert result.removed["segment_nonpositive"] == pytest.approx(second.mean())


def test_cotrend_sample_thinning_and_choice() -> None:
    from golge.cotrend.sample import choose, thin  # noqa: PLC0415

    rows = [
        {"tic_id": t, "ra_deg": 0.0, "dec_deg": 0.0, "sector": s, "obsid": f"{t}-{s}", "field": "f"}
        for t in range(1, 41)
        for s in (61, 62)
    ]
    candidates = pd.DataFrame(rows)
    thinned = thin(candidates, 30, exclude={1, 2, 3}, seed=1)
    assert thinned["tic_id"].nunique() == 30
    assert not set(thinned["tic_id"]) & {1, 2, 3}
    ccds = pd.DataFrame(
        [
            {"tic_id": t, "sector": s, "camera": 4, "ccd": 2 if t % 3 else 1}
            for t in range(1, 41)
            for s in (61, 62)
        ]
    )
    field = {"sectors": [61, 62], "second_ccd_sectors": [61]}
    picked = choose(thinned, ccds, field, cap=10, seed=1)
    per = picked.groupby(["sector", "camera", "ccd"]).size().to_dict()
    assert per[(61, 4, 2)] == 10
    assert per[(61, 4, 1)] <= 10
    assert (62, 4, 1) not in per
