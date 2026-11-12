"""Orbit boundaries from the product's orbit identifier, and the background-ramp mask.

Every light curve here is synthetic, built for these tests.
"""

import numpy as np
import pandas as pd
import pytest

from golge.config import load_config
from golge.data.schema import MISSING_ORBIT
from golge.detrend.masks import background_excursions, build_masks, orbit_ids, orbit_numbers
from golge.search.stitch import StarLightCurve, stitch

CADENCE_D = 200 / 86400


def _lc(
    time: np.ndarray,
    sector: np.ndarray,
    orbit: np.ndarray | None,
    background: np.ndarray | None = None,
    product: str = "QLP",
) -> StarLightCurve:
    n = time.size
    return StarLightCurve(
        tic_id=1,
        time=time,
        flux=np.ones(n),
        flux_err=np.full(n, 1e-3),
        quality=np.zeros(n, dtype=np.int64),
        flux_err_method=np.full(n, "product", dtype=object),
        sector=sector,
        product=np.full(n, product, dtype=object),
        cadence_s=np.full(n, 200.0),
        photometry={product: "test"},
        synthetic=True,
        orbit_id=orbit,
        background=background,
    )


def _continuous_qlp() -> StarLightCurve:
    """One QLP sector, 200 s cadences without any gap, ORBITID as from Sector 27 on.

    The first orbit carries its number, one cadence the next number, then the
    second orbit is 0: the pattern of the pilot's QLP files.
    """
    time = 3000.0 + np.arange(int(26.0 / CADENCE_D)) * CADENCE_D
    orbit = np.zeros(time.size, dtype=np.int64)
    half = time.size // 2
    orbit[:half] = 129
    orbit[half] = 130
    return _lc(time, np.full(time.size, 93), orbit)


def test_a_continuous_qlp_sector_gets_its_orbit_boundary_from_orbitid() -> None:
    lc = _continuous_qlp()
    gap = float(load_config("detrend")["masks"]["orbit_gap_days"])
    assert np.unique(orbit_ids(lc.time, gap)).size == 1  # the gap rule sees one orbit
    orbits = orbit_numbers(lc.time, lc.sector, lc.orbit_id, gap)
    assert np.unique(orbits).size == 3
    boundary = lc.time[lc.time.size // 2]
    cfg = {**load_config("detrend")["masks"], "background_mask": False}
    good = build_masks(lc, cfg).good
    trim = float(cfg["edge_trim_hours"]["QLP"]) / 24
    near = np.abs(lc.time - boundary) < trim - CADENCE_D
    assert not good[near].any()
    away = np.abs(lc.time - boundary) > trim + CADENCE_D
    middle = (lc.time > lc.time[0] + 1.0) & (lc.time < lc.time[-1] - 1.0)
    assert good[away & middle].all()


def test_without_an_orbit_identifier_the_gap_rule_applies() -> None:
    time = np.concatenate([np.arange(0, 10, CADENCE_D), np.arange(11, 20, CADENCE_D)])
    missing = np.full(time.size, MISSING_ORBIT, dtype=np.int64)
    sector = np.full(time.size, 5)
    for orbit in (missing, None):
        assert np.unique(orbit_numbers(time, sector, orbit, 0.5)).size == 2


def test_a_sector_change_starts_an_orbit_without_a_gap() -> None:
    time = np.arange(0, 2, CADENCE_D)
    sector = np.where(time < 1, 1, 2)
    assert np.unique(orbit_numbers(time, sector, None, 0.5)).size == 2


def _ramp_background(time: np.ndarray, scale: float) -> np.ndarray:
    rng = np.random.default_rng(3)
    quiet = rng.normal(0, 30, time.size)
    ramp = 1e5 * np.exp(-((time - time[0]) / 0.3))
    return scale * (16_000 + quiet + ramp)


@pytest.mark.parametrize("scale", [1.0, 1e-3])
def test_background_mask_takes_the_ramp_relative_to_its_segment(scale: float) -> None:
    time = 3000.0 + np.arange(int(12 / CADENCE_D)) * CADENCE_D
    lc = _lc(time, np.full(time.size, 94), None, _ramp_background(time, scale))
    masked = background_excursions(lc, np.ones(time.size, dtype=bool), 30.0)
    assert masked[time < time[0] + 0.5].all()
    assert not masked[time > time[0] + 3.0].any()


def test_background_mask_skips_products_without_background_and_flat_segments() -> None:
    time = np.arange(0, 5, CADENCE_D)
    usable = np.ones(time.size, dtype=bool)
    sector = np.full(time.size, 8)
    no_column = _lc(time, sector, None, np.full(time.size, np.nan), "TESS-SPOC")
    assert not background_excursions(no_column, usable, 10.0).any()
    flat = _lc(time, sector, None, np.full(time.size, 5.0))
    assert not background_excursions(flat, usable, 10.0).any()
    unknown = _lc(time, sector, None, None)
    assert not background_excursions(unknown, usable, 10.0).any()


def test_build_masks_reports_the_background_mask_when_it_is_on() -> None:
    time = 3000.0 + np.arange(int(12 / CADENCE_D)) * CADENCE_D
    lc = _lc(time, np.full(time.size, 94), None, _ramp_background(time, 1.0))
    cfg = dict(load_config("detrend")["masks"])
    on = build_masks(lc, {**cfg, "background_mask": True, "background_k": 30.0})
    assert cfg["background_margin_hours"] == 6.0
    off = build_masks(lc, {**cfg, "background_mask": False})
    assert on.removed["background"] > 0
    assert off.removed["background"] == 0
    assert on.good.sum() < off.good.sum()


def test_stitch_refuses_points_tables_from_before_the_new_columns() -> None:
    points = pd.DataFrame(
        {
            "tic_id": [1],
            "time_btjd": [3000.0],
            "flux_norm": [1.0],
            "flux_err": [1e-3],
            "flux_err_method": ["product"],
            "quality": [0],
            "sector": [93],
            "source_product": ["QLP"],
            "cadence_s": [200.0],
            "photometry_method": ["test"],
        }
    )
    segments = pd.DataFrame({"sector": [93], "source_product": ["QLP"]})
    with pytest.raises(ValueError, match="reingest"):
        stitch(points, segments, ["QLP"])


def test_a_gap_inside_one_orbit_identifier_still_starts_an_orbit() -> None:
    time = np.concatenate([np.arange(0, 5, CADENCE_D), np.arange(6, 10, CADENCE_D)])
    orbit = np.full(time.size, 129, dtype=np.int64)
    assert np.unique(orbit_numbers(time, np.full(time.size, 61), orbit, 0.5)).size == 2


def test_background_margin_widens_each_excursion_inside_its_segment() -> None:
    time = 3000.0 + np.arange(int(12 / CADENCE_D)) * CADENCE_D
    lc = _lc(time, np.full(time.size, 94), None, _ramp_background(time, 1.0))
    usable = np.ones(time.size, dtype=bool)
    plain = background_excursions(lc, usable, 30.0)
    wide = background_excursions(lc, usable, 30.0, 0.25)
    last = time[plain].max()
    assert wide[(time > last) & (time <= last + 0.25 - CADENCE_D)].all()
    assert not wide[time > last + 0.25 + CADENCE_D].any()
    assert (wide >= plain).all()
