"""Null realizations and false-alarm statistics, on synthetic data."""

import numpy as np
import pandas as pd
import pytest

from golge.config import load_config
from golge.search.far import duo_pairs, poisson_interval, product_targets, rate_curve
from golge.search.null import null_flux, scramble
from golge.search.stitch import StarLightCurve

RNG = np.random.default_rng(3)


def _lc() -> StarLightCurve:
    time = np.concatenate([np.arange(0, 12, 0.01), np.arange(13, 26, 0.01)])
    n = time.size
    return StarLightCurve(
        tic_id=1,
        time=time,
        flux=np.ones(n),
        flux_err=np.full(n, 1e-3),
        quality=np.zeros(n, dtype=np.int64),
        flux_err_method=np.full(n, "product", dtype=object),
        sector=np.full(n, 30),
        product=np.full(n, "QLP", dtype=object),
        cadence_s=np.full(n, 864.0),
        photometry={"QLP": "FIPHOT"},
        synthetic=True,
    )


def test_scramble_keeps_the_values_and_moves_a_dip() -> None:
    lc = _lc()
    flux = 1 + RNG.normal(0, 1e-3, lc.time.size)
    flux[np.abs(lc.time - 5.0) < 0.1] -= 1e-2
    flux[100] = np.nan
    out = scramble(lc, flux, seed=7, gap_days=0.5)
    finite = np.isfinite(flux)
    assert np.isnan(out[100])
    assert np.sort(out[finite]) == pytest.approx(np.sort(flux[finite]))
    assert np.min(out[np.abs(lc.time - 5.0) < 0.1]) > 1 - 5e-3
    assert null_flux(lc, flux, "inverted", 7, 0.5)[finite] == pytest.approx(2 - out[finite])


def test_scramble_depends_on_the_seed() -> None:
    lc = _lc()
    flux = 1 + RNG.normal(0, 1e-3, lc.time.size)
    assert not np.allclose(scramble(lc, flux, 1, 0.5), scramble(lc, flux, 2, 0.5))


def test_poisson_interval_matches_known_values() -> None:
    lower, upper = poisson_interval(np.array([0.0, 10.0]))
    assert lower[0] == 0.0
    assert upper[0] == pytest.approx(3.689, abs=1e-3)
    assert lower[1] == pytest.approx(4.795, abs=1e-3)
    assert upper[1] == pytest.approx(18.390, abs=1e-3)


def test_product_targets_share_the_rate() -> None:
    assert product_targets({1: ["QLP"], 2: ["QLP", "TGLC"]}, 0.01) == pytest.approx(0.01 / 1.5)


def test_rate_curve_counts_per_star_equivalent() -> None:
    values = pd.DataFrame({"tic_id": [1, 1, 2], "value": [6.0, 9.0, 12.0]})
    exposure = pd.Series({1: 10.0, 2: 10.0, 3: 10.0})
    curve = rate_curve(values, exposure, np.array([5.0, 10.0, 13.0]), n_boot=50, seed=1)
    assert curve["rate"].tolist() == pytest.approx([0.1, 1 / 30, 0.0])
    assert (curve["poisson_lo"] <= curve["rate"]).all()
    assert (curve["poisson_hi"] >= curve["rate"]).all()
    assert curve["star_equivalents"].iloc[0] == 30.0


def test_duo_pairs_accepts_float_realizations() -> None:
    def event(t0: float, sector: int) -> dict[str, object]:
        values = {
            "t0_btjd": t0,
            "duration_days": 0.3,
            "depth": 2e-3,
            "depth_err": 2e-4,
            "snr": 10.0,
            "coverage": 1.0,
            "n_points": 50,
            "sector": sector,
            "product": "QLP",
            "sigma_w": 1e-3,
            "sigma_r": 0.0,
            "window_days": 3.0,
        }
        return {**{f"masked_{k}": v for k, v in values.items()}, "search_snr": 9.0}

    detections = pd.DataFrame([event(100.0, 30), event(500.0, 45)])
    detections["tic_id"] = 1
    detections["realization"] = 0.0
    cfg = load_config("search")
    pairs = duo_pairs(detections, {1: {30: 0, 45: 1}}, cfg["single"], cfg["duo"])
    assert pairs["realization"].tolist() == [0]
    assert pairs["value"].tolist() == [9.0]
