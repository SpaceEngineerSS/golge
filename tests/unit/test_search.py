"""Phase 2 search modules on synthetic data built for these tests."""

import numpy as np
import pandas as pd
import pytest

from golge.config import load_config
from golge.detrend.masks import build_masks, orbit_ids
from golge.detrend.window import semi_major_axis_rsun, t14_days, window_days
from golge.search import single
from golge.search.aliases import enumerate_aliases, predicted_epochs
from golge.search.noise import red_noise, robust_sigma
from golge.search.stitch import StarLightCurve, choose_products, stitch
from golge.search.tce import table

RNG = np.random.default_rng(11)


def _lc(time: np.ndarray, flux: np.ndarray, quality: np.ndarray | None = None) -> StarLightCurve:
    n = time.size
    return StarLightCurve(
        tic_id=1,
        time=time,
        flux=flux,
        flux_err=np.full(n, 1e-3),
        quality=np.zeros(n, dtype=np.int64) if quality is None else quality,
        flux_err_method=np.full(n, "product", dtype=object),
        sector=np.full(n, 30),
        product=np.full(n, "QLP", dtype=object),
        cadence_s=np.full(n, 600.0),
        photometry={"QLP": "FIPHOT"},
        synthetic=True,
    )


def test_earth_sun_duration() -> None:
    # Earth's central transit of the Sun lasts about 13 hours.
    assert semi_major_axis_rsun(365.25, 1.0) == pytest.approx(215.0, rel=0.01)
    assert t14_days(365.25, 1.0, 1.0, 0.0092) * 24 == pytest.approx(13.0, rel=0.03)
    assert t14_days(365.25, 1.0, 1.0, 0.0092, b=0.9) < t14_days(365.25, 1.0, 1.0, 0.0092)
    assert t14_days(365.25, 1.0, 1.0, 0.0092, b=1.2) == 0.0


def test_window_is_clipped() -> None:
    assert window_days(0.5, 3.0, 0.5, 3.0) == pytest.approx(1.5)
    assert window_days(2.0, 3.0, 0.5, 3.0) == pytest.approx(3.0)
    assert window_days(0.05, 3.0, 0.5, 3.0) == pytest.approx(0.5)


def test_masks_report_what_they_remove() -> None:
    time = np.concatenate([np.arange(0, 10, 0.01), np.arange(11, 21, 0.01)])
    quality = np.zeros(time.size, dtype=np.int64)
    quality[100] = 32
    result = build_masks(_lc(time, np.ones(time.size), quality), load_config("detrend")["masks"])
    assert set(np.unique(orbit_ids(time, 0.5))) == {0, 1}
    assert result.removed["momentum_dump"] > 0
    assert result.removed["orbit_edge"] == pytest.approx(4 * 0.25 / 20, rel=0.1)
    assert not result.good[100]


def test_white_noise_snr_is_unit_normal() -> None:
    sigma = 1e-3
    residual = RNG.normal(0.0, sigma, 50000)
    t = np.arange(residual.size) * 0.01
    mean, n = single.box_statistics(t, residual, t[1000:-1000:50], 0.2)
    snr = -mean / (sigma / np.sqrt(n))
    assert np.std(snr) == pytest.approx(1.0, rel=0.1)
    assert robust_sigma(residual) == pytest.approx(sigma, rel=0.05)


def test_red_noise_is_recovered() -> None:
    t = np.arange(0, 30, 0.01)
    white = RNG.normal(0, 1e-3, t.size)
    red = 5e-4 * np.sin(2 * np.pi * t / 1.7)
    assert red_noise(t, white, 0.25, 1e-3) < 2e-4
    assert red_noise(t, white + red, 0.25, 1e-3) == pytest.approx(5e-4 / np.sqrt(2), rel=0.4)


def test_injected_single_event_is_found() -> None:
    t = np.arange(0, 27, 600 / 86400)
    flux = 1 + RNG.normal(0, 1e-3, t.size)
    flux[np.abs(t - 13.0) < 0.15] -= 3e-3
    lc = _lc(t, flux)
    cfg = load_config("search")["single"]
    events = single.search(lc, flux, single.duration_grid(cfg, 0.5), cfg)
    best = max(events, key=lambda e: e.snr)
    assert best.t0_btjd == pytest.approx(13.0, abs=0.1)
    assert best.depth == pytest.approx(3e-3, rel=0.2)
    # Expected about 3e-3 / (1e-3 / sqrt(43)) = 20 for an exact duration; the grid dilutes it.
    assert best.snr > 12


def test_alias_enumeration_pruning_and_unconstrained() -> None:
    # Events at t=10 and t=310 d; data from 0-40 and 290-317 d, flat apart from the events.
    t = np.concatenate([np.arange(0, 40, 0.01), np.arange(290, 317, 0.01)])
    flux = 1 + RNG.normal(0, 1e-4, t.size)
    flux[np.abs(t - 10.0) < 0.1] -= 2e-3
    flux[np.abs(t - 310.0) < 0.1] -= 2e-3
    events = (
        {
            "t0_btjd": 10.0,
            "duration_days": 0.2,
            "duration_err_days": 0.02,
            "depth": 2e-3,
            "depth_err": 1e-4,
        },
        {
            "t0_btjd": 310.0,
            "duration_days": 0.2,
            "duration_err_days": 0.02,
            "depth": 2e-3,
            "depth_err": 1e-4,
        },
    )
    coverage = {"time": t, "flux": flux, "cadence_days": np.full(t.size, 0.01)}
    stellar = {
        "radius_rsun": 1.0,
        "radius_min_rsun": 0.9,
        "radius_max_rsun": 1.1,
        "mass_msun": 1.0,
        "mass_min_msun": 0.9,
        "mass_max_msun": 1.1,
    }
    cfg = load_config("search")["aliases"]
    aliases = enumerate_aliases(events, coverage, [(150.0, 177.0)], stellar, cfg)
    assert [a.n for a in aliases] == list(range(1, 16))
    by_n = {a.n: a for a in aliases}
    assert not by_n[1].pruned
    # n=15 gives P=20 d and predicts a transit at 30 d, inside flat data: pruned.
    assert by_n[15].pruned
    assert by_n[2].n_unconstrained == 1
    assert sum(a.weight for a in aliases) == pytest.approx(1.0)
    assert predicted_epochs(10.0, 100.0, 0.0, 320.0).tolist() == [10.0, 110.0, 210.0, 310.0]


def test_one_product_per_sector() -> None:
    segments = pd.DataFrame(
        {"sector": [30, 30, 31], "source_product": ["QLP", "TESS-SPOC", "TGLC"]}
    )
    assert choose_products(segments, ["TESS-SPOC", "QLP", "TGLC"]) == {30: "TESS-SPOC", 31: "TGLC"}
    points = pd.DataFrame(
        {
            "tic_id": [1] * 4,
            "time_btjd": [1.0, 1.0, 2.0, 30.0],
            "flux_norm": [1.0] * 4,
            "flux_err": [1e-3] * 4,
            "flux_err_method": ["product"] * 4,
            "quality": [0] * 4,
            "sector": [30, 30, 30, 31],
            "source_product": ["QLP", "TESS-SPOC", "TESS-SPOC", "TGLC"],
            "cadence_s": [600.0] * 4,
            "photometry_method": ["FIPHOT", "SPOC PDCSAP", "SPOC PDCSAP", "TGLC aperture"],
        }
    )
    lc = stitch(points, segments, ["TESS-SPOC", "QLP", "TGLC"])
    assert lc.product.tolist() == ["TESS-SPOC", "TESS-SPOC", "TGLC"]


def test_tce_rows_must_state_synthetic() -> None:
    with pytest.raises(ValueError, match="synthetic"):
        table([{"tce_id": "x", "tic_id": 1, "kind": "single"}])
    built = table([{"tce_id": "x", "tic_id": 1, "kind": "single", "synthetic": True}])
    assert built.column("synthetic").to_pylist() == [True]
