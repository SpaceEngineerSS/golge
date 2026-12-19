"""Phase 2 search modules on synthetic data built for these tests."""

import numpy as np
import pandas as pd
import pytest

from golge.campaign.benchmark import score_hawthorn, tces_at
from golge.config import load_config
from golge.detrend.biweight import detrend
from golge.detrend.masks import build_masks, orbit_ids
from golge.detrend.window import (
    semi_major_axis_rsun,
    t14_days,
    window_days,
    windows_by_duration,
)
from golge.search import single
from golge.search.aliases import enumerate_aliases, epoch_sigma, predicted_epochs
from golge.search.noise import red_noise, robust_sigma
from golge.search.pipeline import Detection, _single_row, promoted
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
    durations = single.duration_grid(cfg, 0.5)
    windows = {30: [1.0] * len(durations)}
    events = single.search(lc, [flux] * len(durations), durations, windows, cfg)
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
            "t0_err_days": 0.025,
            "duration_days": 0.2,
            "duration_err_days": 0.02,
            "depth": 2e-3,
            "depth_err": 1e-4,
        },
        {
            "t0_btjd": 310.0,
            "t0_err_days": 0.025,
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
            "orbit_id": [61, -1, -1, -1],
            "background": [1.0, 2.0, 3.0, 4.0],
        }
    )
    lc = stitch(points, segments, ["TESS-SPOC", "QLP", "TGLC"])
    assert lc.product.tolist() == ["TESS-SPOC", "TESS-SPOC", "TGLC"]
    assert lc.orbit_id is not None
    assert lc.orbit_id.tolist() == [-1, -1, -1]
    assert lc.background is not None
    assert lc.background.tolist() == [2.0, 3.0, 4.0]


def test_tce_rows_must_state_synthetic() -> None:
    with pytest.raises(ValueError, match="synthetic"):
        table([{"tce_id": "x", "tic_id": 1, "kind": "single"}])
    built = table([{"tce_id": "x", "tic_id": 1, "kind": "single", "synthetic": True}])
    assert built.column("synthetic").to_pylist() == [True]


def test_windows_follow_product_k_and_limits() -> None:
    cfg = {"k": {"QLP": 10.0, "TESS-SPOC": 4.0}, "floor_days": 0.5, "cap_days": 3.4}
    windows = windows_by_duration([0.05, 0.2, 1.0], {30: "QLP", 31: "TESS-SPOC"}, cfg)
    assert windows[30] == pytest.approx([0.5, 2.0, 3.4])
    assert windows[31] == pytest.approx([0.5, 0.8, 3.4])


def _long_transit() -> tuple[StarLightCurve, np.ndarray, float, float]:
    # A 30 h, 3e-3 deep box in white noise: a 3.4 d window removes part of it.
    t = np.arange(0, 27, 600 / 86400)
    flux = 1 + RNG.normal(0, 1e-3, t.size)
    t0, duration = 13.0, 30 / 24
    flux[np.abs(t - t0) < duration / 2] -= 3e-3
    return _lc(t, flux), flux, t0, duration


def test_excluding_the_event_from_the_trend_keeps_its_depth() -> None:
    lc, flux, t0, duration = _long_transit()
    good = np.ones(flux.size, dtype=bool)
    inside = np.abs(lc.time - t0) < duration / 2
    plain = detrend(lc.time, flux, good, lc.sector, 3.4)
    masked = detrend(lc.time, flux, good, lc.sector, 3.4, exclude=np.abs(lc.time - t0) < duration)
    assert 1 - np.mean(plain[inside]) < 0.8 * 3e-3
    assert 1 - np.mean(masked[inside]) == pytest.approx(3e-3, rel=0.1)


def test_refine_measures_the_masked_depth() -> None:
    lc, flux, t0, duration = _long_transit()
    cfg = load_config("search")["single"]
    masked_cfg = load_config("detrend")["masked"]
    durations = single.duration_grid(cfg, 1.5)
    trial = min(durations, key=lambda d: abs(d - duration))
    event = single.SingleEvent(
        t0_btjd=t0 + 0.05,
        duration_days=trial,
        depth=2e-3,
        depth_err=2e-4,
        snr=10.0,
        coverage=1.0,
        n_points=180,
        sector=30,
        product="QLP",
        sigma_w=1e-3,
        sigma_r=0.0,
        window_days=3.4,
    )
    half = 0.5 * float(masked_cfg["width_factor"]) * trial
    good = np.ones(flux.size, dtype=bool)
    masked = detrend(
        lc.time, flux, good, lc.sector, 3.4, exclude=np.abs(lc.time - event.t0_btjd) < half
    )
    found = single.refine((lc.time, masked, 600 / 86400), event, durations, (cfg, masked_cfg))
    assert found is not None
    assert found["depth"] == pytest.approx(3e-3, rel=0.15)
    assert found["t0_btjd"] == pytest.approx(t0, abs=0.1)
    assert abs(found["t0_btjd"] - event.t0_btjd) + found["duration_days"] / 2 <= half + 1e-9


def test_refine_returns_none_when_the_masked_flux_has_no_dip() -> None:
    # docs/reports/p3-masked-pass-sign.md: campaign 11, TIC 73243990 kept a
    # masked pass with SNR -2.8 next to a search pass with SNR 12.6.
    cfg = load_config("search")["single"]
    masked_cfg = load_config("detrend")["masked"]
    durations = single.duration_grid(cfg, 1.5)
    trial = min(durations, key=lambda d: abs(d - 30 / 24))
    t0 = 13.0
    time = np.arange(0.0, 27.0, 600 / 86400)
    flux = 1.0 + np.random.default_rng(5).normal(0.0, 1e-3, time.size)
    # What the search pass saw as a dip is, once the event is kept out of the
    # trend fit, a slight brightening: every box near the event has SNR < 0.
    half = 0.5 * float(masked_cfg["width_factor"]) * trial
    flux[np.abs(time - t0) < half] += 1.5e-3
    event = single.SingleEvent(
        t0_btjd=t0,
        duration_days=trial,
        depth=2e-3,
        depth_err=2e-4,
        snr=12.0,
        coverage=1.0,
        n_points=180,
        sector=30,
        product="TESS-SPOC",
        sigma_w=1e-3,
        sigma_r=0.0,
        window_days=3.4,
    )
    found = single.refine((time, flux, 600 / 86400), event, durations, (cfg, masked_cfg))
    assert found is None


def test_single_row_labels_both_passes() -> None:
    found = single.SingleEvent(13.0, 1.0, 2e-3, 2e-4, 10.0, 1.0, 144, 30, "QLP", 1e-3, 0.0, 3.4)
    better = single.SingleEvent(13.02, 1.25, 3e-3, 2e-4, 15.0, 1.0, 180, 30, "QLP", 1e-3, 0.0, 3.4)
    base = {"tic_id": 1, "variant": "observed", "synthetic": True}
    cfg = load_config("search")["single"]
    row = _single_row(Detection(found, better), base, cfg, (2.0, 1.0))
    assert row["snr"] == 10.0
    assert row["search_depth"] == 2e-3
    assert row["masked_depth"] == row["depth"] == 3e-3
    assert row["measurement_pass"] == "masked"  # noqa: S105 - a pass label, not a secret
    assert [m["pass"] for m in row["event_measurements"]] == ["search", "masked"]
    built = table([row])
    assert built.column("event_measurements").to_pylist()[0][1]["mask_width_days"] == 2.0
    assert built.column("synthetic").to_pylist() == [True]
    inflated = _single_row(Detection(found, better), base, cfg, (2.0, 3.0))
    assert inflated["t0_err_days"] == pytest.approx(3.0 * row["t0_err_days"])


def test_duo_is_promoted_only_when_each_event_passes_its_product_threshold() -> None:
    def row(snr_1: float, product_1: str, snr_2: float, product_2: str) -> dict[str, object]:
        return {
            "event_measurements": [
                {"pass": "search", "snr": snr_1, "product": product_1},
                {"pass": "masked", "snr": 99.0, "product": product_1},
                {"pass": "search", "snr": snr_2, "product": product_2},
            ]
        }

    thresholds = {"TESS-SPOC": 11.2, "QLP": 20.0, "TGLC": 20.0}
    assert promoted(row(12.0, "TESS-SPOC", 21.0, "QLP"), thresholds)
    assert not promoted(row(12.0, "TESS-SPOC", 19.0, "QLP"), thresholds)
    assert not promoted(row(11.0, "TESS-SPOC", 30.0, "TGLC"), thresholds)


def test_tces_at_rescores_events_and_duos_by_threshold() -> None:
    events = pd.DataFrame(
        {
            "t0_btjd": [10.0, 20.0, 30.0],
            "snr": [11.5, 15.0, 25.0],
            "product": ["TESS-SPOC", "QLP", "QLP"],
        }
    )
    duo = {
        "kind": "duo",
        "t0_btjd": 20.0,
        "t0_2_btjd": 420.0,
        "aliases": [],
        "event_measurements": [
            {"pass": "search", "snr": 15.0, "product": "QLP"},
            {"pass": "search", "snr": 25.0, "product": "QLP"},
        ],
    }
    tces = pd.DataFrame({"kind": ["periodic"], "t0_btjd": [5.0]})
    at_12 = tces_at(events, pd.DataFrame([duo]), tces, 12.0)
    assert sorted(at_12.loc[at_12.kind == "single", "t0_btjd"]) == [20.0, 30.0]
    assert (at_12.kind == "duo").sum() == 1
    assert (at_12.kind == "periodic").sum() == 1
    configured = tces_at(
        events, pd.DataFrame([duo]), tces, {"TESS-SPOC": 11.2, "QLP": 20.0, "TGLC": 20.0}
    )
    assert sorted(configured.loc[configured.kind == "single", "t0_btjd"]) == [10.0, 30.0]
    assert (configured.kind == "duo").sum() == 0


def test_hawthorn_score_uses_the_alias_nearest_the_marginal_period() -> None:
    # Tc2 - Tc1 = 300 d and P_marg = 30.2 d: the published alias is n = 10. N_alias = 13
    # is their number of allowed aliases and must not be read as an alias index.
    target = {
        "tc1_btjd": 1500.0,
        "tc2_btjd": 1800.0,
        "n_alias": 13,
        "period_marg_days": 30.2,
    }
    aliases = [{"n": n, "pruned": n not in (9, 10, 11)} for n in range(1, 14)]
    tces = pd.DataFrame(
        [{"kind": "duo", "t0_btjd": 1500.05, "t0_2_btjd": 1799.95, "aliases": aliases}]
    )
    cfg = load_config("search")["benchmark"]
    score = score_hawthorn(target, tces, cfg)
    assert score["published_alias_n"] == 10
    assert score["published_alias_in_set"]
    assert score["n_aliases_surviving"] == 3
    assert score["n_aliases_published"] == 13
    pruned = [{**a, "pruned": a["n"] != 13} for a in aliases]
    tces = pd.DataFrame([{**tces.iloc[0].to_dict(), "aliases": pruned}])
    assert not score_hawthorn(target, tces, cfg)["published_alias_in_set"]


def test_epoch_sigma_matches_a_monte_carlo() -> None:
    rng = np.random.default_rng(7)
    sigma_1, sigma_2, n = 0.02, 0.05, 12
    t1 = 100.0 + rng.normal(0, sigma_1, 200_000)
    t2 = 700.0 + rng.normal(0, sigma_2, 200_000)
    ms = np.array([-30, -5, 1, 6, 11, 13, 40])
    for m in ms:
        simulated = np.std(t1 + m * (t2 - t1) / n)
        assert epoch_sigma(np.array([m]), n, (sigma_1, sigma_2))[0] == pytest.approx(
            simulated, rel=0.01
        )


def _duo_events(err: float) -> tuple[dict[str, float], dict[str, float]]:
    base = {"duration_days": 0.2, "duration_err_days": 0.02, "depth": 2e-3, "depth_err": 1e-4}
    return (
        {**base, "t0_btjd": 10.0, "t0_err_days": err},
        {**base, "t0_btjd": 410.0, "t0_err_days": err},
    )


def _stellar() -> dict[str, float]:
    return {
        "radius_rsun": 1.0,
        "radius_min_rsun": 0.9,
        "radius_max_rsun": 1.1,
        "mass_msun": 1.0,
        "mass_min_msun": 0.9,
        "mass_max_msun": 1.1,
    }


def test_a_late_true_transit_does_not_prune_its_alias() -> None:
    # True period 40 d (n = 10). A later sector at 1000-1027 d holds the transit
    # at 1010 d, shifted by 2 sigma of the propagated ephemeris.
    err = 0.03
    sigma = float(epoch_sigma(np.array([25]), 10, (err, err))[0])
    t = np.concatenate(
        [np.arange(0, 27, 0.005), np.arange(400, 427, 0.005), np.arange(1000, 1027, 0.005)]
    )
    flux = 1 + RNG.normal(0, 2e-4, t.size)
    for centre in (10.0, 410.0, 1010.0 + 2 * sigma):
        flux[np.abs(t - centre) < 0.1] -= 2e-3
    coverage = {"time": t, "flux": flux, "cadence_days": np.full(t.size, 0.005)}
    cfg = load_config("search")["aliases"]
    by_n = {a.n: a for a in enumerate_aliases(_duo_events(err), coverage, [], _stellar(), cfg)}
    assert not by_n[10].pruned
    # The same shift tested only at the exact predicted time would have pruned it.
    exact = {**cfg, "timing_z": 0.0}
    assert {a.n: a for a in enumerate_aliases(_duo_events(err), coverage, [], _stellar(), exact)}[
        10
    ].pruned
    # n = 15 (26.67 d) predicts a transit at 1023.3 d, inside flat data: pruned.
    assert by_n[15].pruned


def test_a_partly_covered_window_never_prunes() -> None:
    # Data end 0.05 d after the epoch predicted by n = 20 at 1010 d.
    t = np.concatenate(
        [np.arange(0, 27, 0.005), np.arange(400, 427, 0.005), np.arange(1000, 1010.05, 0.005)]
    )
    flux = 1 + RNG.normal(0, 2e-4, t.size)
    for centre in (10.0, 410.0):
        flux[np.abs(t - centre) < 0.1] -= 2e-3
    coverage = {"time": t, "flux": flux, "cadence_days": np.full(t.size, 0.005)}
    cfg = {**load_config("search")["aliases"], "p_min_days": 39.0}
    by_n = {a.n: a for a in enumerate_aliases(_duo_events(0.03), coverage, [], _stellar(), cfg)}
    # n = 10 (40 d) predicts 1010 d: its window runs past the end of the data.
    assert by_n[10].n_partial >= 1
    assert not by_n[10].pruned
