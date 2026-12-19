"""Tests of the vetting steps (docs/reports/p3-vetting.md, Part A). All data synthetic."""

import math

import numpy as np
import pandas as pd
import pytest

from golge.config import load_config
from golge.vetting import aliases, catalogues, neighbours, pixels, shape

CFG = dict(load_config("exploratory")["vetting"])


def star_image(shape_: tuple[int, int], col: float, row: float, flux: float) -> np.ndarray:
    """Return a synthetic Gaussian star of width 1 pixel."""
    rows, cols = np.indices(shape_)
    return np.asarray(flux * np.exp(-0.5 * ((cols - col) ** 2 + (rows - row) ** 2)))


def cube_with_dip(
    dimmed: tuple[float, float], other: tuple[float, float]
) -> tuple[np.ndarray, np.ndarray]:
    """Return a synthetic cube of two stars, the first at (7, 7); ``dimmed`` loses 5 % in event."""
    rng = np.random.default_rng(1)
    time = np.linspace(-1.0, 1.0, 400)
    base_a = star_image((15, 15), 7.0, 7.0, 1000.0)
    base_b = star_image((15, 15), *other, 1000.0)
    cube = np.repeat((base_a + base_b)[None], len(time), axis=0)
    inside = np.abs(time) <= 0.05
    dip = star_image((15, 15), *dimmed, 50.0)
    cube[inside] -= dip
    return cube + rng.normal(0.0, 0.5, cube.shape), time


def test_needed_depth_and_the_neighbour_verdict() -> None:
    gaia = pd.DataFrame(
        {
            "source_id": [1, 2, 3],
            "phot_g_mean_mag": [10.0, 15.0, 11.0],
            "separation_arcsec": [0.0, 30.0, 60.0],
        }
    )
    table = neighbours.neighbour_table(gaia, 1, 0.01, 1.0)
    assert list(table["source_id"]) == [2, 3]
    assert table.loc[0, "needed_depth"] == pytest.approx(0.01 * (1 + 100.0))
    assert bool(table.loc[0, "ruled_out"])
    assert not bool(table.loc[1, "ruled_out"])
    result, reason = neighbours.verdict(table)
    assert result == "INCONCLUSIVE"
    assert "Gaia DR3 3" in reason
    assert neighbours.verdict(table.iloc[:1])[0] == "PASS"


def test_the_target_must_be_in_the_cone() -> None:
    gaia = pd.DataFrame({"source_id": [2], "phot_g_mean_mag": [12.0], "separation_arcsec": [5.0]})
    with pytest.raises(ValueError, match="not among"):
        neighbours.neighbour_table(gaia, 1, 0.01, 1.0)


def test_a_dip_on_the_target_passes_t1() -> None:
    cube, time = cube_with_dip((7.0, 7.0), (11.0, 7.0))
    inside, outside = pixels.event_masks(time, np.ones(len(time), bool), 0.0, 0.25, CFG)
    found = pixels.difference(cube, inside, outside, seed=3)
    assert found.peak == (7, 7)
    distance, sigma = pixels.offset(found, (7.0, 7.0), 21.0)
    assert distance < 21.0
    assert pixels.verdict(found, distance, sigma, [], CFG)[0] == "PASS"


def test_a_dip_on_a_neighbour_fails_t1() -> None:
    cube, time = cube_with_dip((11.0, 7.0), (11.0, 7.0))
    inside, outside = pixels.event_masks(time, np.ones(len(time), bool), 0.0, 0.25, CFG)
    found = pixels.difference(cube, inside, outside, seed=3)
    assert found.centroid[0] == pytest.approx(11.0, abs=0.3)
    distance, sigma = pixels.offset(found, (7.0, 7.0), 21.0)
    assert distance == pytest.approx(84.0, abs=7.0)
    assert sigma > 3.0
    assert pixels.verdict(found, distance, sigma, ["Gaia DR3 2"], CFG)[0] == "FAIL"
    assert pixels.verdict(found, distance, sigma, [], CFG)[0] == "INCONCLUSIVE"


def test_a_weak_difference_image_is_inconclusive() -> None:
    rng = np.random.default_rng(2)
    cube = rng.normal(100.0, 1.0, (200, 15, 15))
    time = np.linspace(-1.0, 1.0, 200)
    inside, outside = pixels.event_masks(time, np.ones(200, bool), 0.0, 0.25, CFG)
    found = pixels.difference(cube, inside, outside, seed=1)
    if found.snr < CFG["diff_min_snr"]:
        assert pixels.verdict(found, 0.0, 0.0, [], CFG)[0] == "INCONCLUSIVE"


def test_the_density_gives_the_sun_earth_orbit() -> None:
    a = float(shape.a_over_rstar(1.0, 365.25))
    assert a == pytest.approx(215.0, rel=0.01)
    t14 = float(shape.implied_t14_days(1.0, np.array([365.25]), 0.009)[0])
    assert t14 * 24 == pytest.approx(13.0, abs=0.3)


def test_grazing_has_no_flat_part() -> None:
    t14, t23 = shape.durations(
        np.array([10.0]), np.array([20.0]), np.array([0.1]), np.array([0.95])
    )
    assert t14[0] > 0
    assert t23[0] == 0


def test_the_fit_finds_a_synthetic_transit() -> None:
    rho, period, k = 1.0, 30.0, 0.1
    a = float(shape.a_over_rstar(rho, period))
    truth = np.array([0.0, k, 0.2, period, rho, 0.4, 0.2])
    time = np.arange(-0.6, 0.6, 200.0 / 86400.0)
    clean = shape.Data(time, np.ones_like(time), 1e-3, 200.0 / 86400.0)
    model = shape._Model(clean, 0.0)  # noqa: SLF001 - the fit's own model makes the data
    flux = model.flux(truth)
    assert flux is not None
    assert a > 1
    rng = np.random.default_rng(5)
    data = shape.Data(time, flux + rng.normal(0.0, 1e-3, len(time)), 1e-3, 200.0 / 86400.0)
    star = shape.Star(rho, 0.1, 1.0, 0.05, 0.4, 0.2, 0.1)
    t14 = float(shape.implied_t14_days(rho, np.array([period]), k)[0])
    quick = {**CFG, "fit_nlive": 60, "fit_dlogz": 2.0}
    result = shape.fit(data, star, {"t0_btjd": 0.0, "duration_days": t14}, quick)
    assert result.percentiles["k"][1] == pytest.approx(k, abs=0.02)
    assert result.percentiles["k_squared"][1] == pytest.approx(k**2, abs=0.004)
    assert result.percentiles["radius_rjup"][1] == pytest.approx(k * 9.7318, rel=0.25)
    assert shape.verdict(result, CFG)[0] == "PASS"


def lightcurve(times: np.ndarray, dips: list[float], t14: float, depth: float) -> pd.DataFrame:
    """Return a synthetic points table with box dips at the given times."""
    rng = np.random.default_rng(4)
    flux = 1.0 + rng.normal(0.0, 5e-4, len(times))
    for t in dips:
        flux[np.abs(times - t) <= 0.5 * t14] -= depth
    return pd.DataFrame(
        {
            "time_btjd": times,
            "flux_norm": flux,
            "quality": np.zeros(len(times), int),
            "sector": (times // 27).astype(int),
        }
    )


def test_a_window_measures_the_dip() -> None:
    times = np.arange(0.0, 20.0, 1.0 / 144)
    series = aliases.Series.of(lightcurve(times, [10.0], 0.15, 0.008))
    found = aliases.window(series, 10.0, 0.15)
    assert found is not None
    assert found.depth == pytest.approx(0.008, abs=5e-4)
    assert found.coverage == pytest.approx(1.0, abs=0.05)
    assert aliases.window(series, 100.0, 0.15) is None


def test_flat_windows_exclude_a_period() -> None:
    t14, depth = 0.15, 0.008
    first, second = 10.0, 110.0
    # Data at the half period (60) are flat: P = 100 / 2 is excluded; P = 100 / 3
    # has its windows at 43.3 and 76.7, outside the data, and stays allowed.
    times = np.concatenate(
        [
            np.arange(5.0, 15.0, 1 / 144),
            np.arange(55.0, 65.0, 1 / 144),
            np.arange(105.0, 115.0, 1 / 144),
        ]
    )
    points = lightcurve(times, [first, second], t14, depth)
    cfg = {**CFG, "alias_min_days": 30.0}
    table = aliases.periods(points, first, second, t14, depth, 1.0, 0.09, cfg)
    by_n = table.set_index("n")
    assert list(by_n.index) == [1, 2, 3]
    assert not by_n.loc[1, "excluded"]
    assert by_n.loc[2, "excluded"]
    assert not by_n.loc[3, "excluded"]
    assert by_n.loc[2, "excluding_time"] == pytest.approx(60.0)
    assert by_n.loc[1, "secondary_windows"] == 1
    assert not by_n.loc[1, "secondary_detected"]
    assert aliases.verdict(True, table)[0] == "PASS"  # noqa: FBT003
    assert aliases.verdict(False, table)[0] == "FAIL"  # noqa: FBT003


def test_a_secondary_at_every_allowed_period_fails() -> None:
    t14, depth = 0.15, 0.008
    times = np.concatenate(
        [
            np.arange(5.0, 15.0, 1 / 144),
            np.arange(55.0, 65.0, 1 / 144),
            np.arange(105.0, 115.0, 1 / 144),
        ]
    )
    points = lightcurve(times, [10.0, 110.0], t14, depth)
    points.loc[(points["time_btjd"] - 60.0).abs() <= 0.5 * t14, "flux_norm"] -= 0.003
    table = aliases.periods(
        points, 10.0, 110.0, t14, depth, 1.0, 0.09, {**CFG, "alias_min_days": 60.0}
    )
    assert len(table) == 1
    assert bool(table.loc[0, "secondary_detected"])
    assert aliases.verdict(True, table)[0] == "FAIL"  # noqa: FBT003


def test_agreement() -> None:
    agree, apart = aliases.agreement((1.0, 0.1), (1.2, 0.1), 3.0)
    assert agree
    assert apart == pytest.approx(0.2 / math.hypot(0.1, 0.1))
    assert not aliases.agreement((1.0, 0.01), (1.2, 0.01), 3.0)[0]


def test_masks_and_apertures() -> None:
    mask = np.zeros((3, 3), bool)
    mask[1, 1] = True
    placed = neighbours.place_mask(mask, (100, 200), (15, 15), (95, 196))
    assert placed.sum() == 1
    assert placed[1 + 4, 1 + 5]
    circle = neighbours.circle_mask((15, 15), (7.0, 7.0), 1.0)
    assert circle.sum() == 5
    cube = np.ones((10, 15, 15))
    inside = np.zeros(10, bool)
    inside[:3] = True
    cube[inside] *= 0.99
    depth, _ = neighbours.aperture_depth(cube, circle, inside, ~inside)
    assert depth == pytest.approx(0.01)
    assert neighbours.nearest_star([("target", 7.0, 7.0), ("b", 9.0, 7.0)], (8.6, 7.0), 1.0) == "b"
    assert neighbours.nearest_star([("target", 7.0, 7.0)], (12.0, 7.0), 1.0) == "none"


def test_the_aperture_verdict() -> None:
    circles = {1.0: (0.010, 0.001), 3.0: (0.025, 0.002)}
    ok = ((0.0102, 0.001), (0.0100, 0.001), circles, (0.025, 0.002))
    assert neighbours.aperture_verdict(*ok, "target", CFG)[0] == "PASS"
    assert neighbours.aperture_verdict(*ok, "Gaia DR3 9", CFG)[0] == "FAIL"
    far = ((0.0102, 0.001), (0.0100, 0.001), circles, (0.060, 0.002))
    assert neighbours.aperture_verdict(*far, "target", CFG)[0] == "INCONCLUSIVE"


PATHS = {
    "EB*": "* > ** > EB*",
    "EB?": "* > ** > EB*",
    "RR*": "* > Ev* > HB* > RR*",
    "PM*": "* > PM*",
}


def test_catalogue_kinds() -> None:
    variable = CFG["simbad_variable_types"]
    assert catalogues.simbad_kind("EB?", PATHS, variable) == catalogues.ECLIPSING
    assert catalogues.simbad_kind("RR*", PATHS, variable) == catalogues.VARIABLE
    assert catalogues.simbad_kind("PM*", PATHS, variable) == catalogues.LISTED
    eclipsing = ["EA", "EB", "EW"]
    assert catalogues.vsx_kind("EA:", eclipsing) == catalogues.ECLIPSING
    assert catalogues.vsx_kind("DSCT|EA", eclipsing) == catalogues.ECLIPSING
    assert catalogues.vsx_kind("ROT", eclipsing) == catalogues.VARIABLE
    assert catalogues.gaia_kind(True) == catalogues.ECLIPSING  # noqa: FBT003
    assert catalogues.gaia_kind("false") == catalogues.VARIABLE
    stars = [(1, 10.0, 20.0), (2, 10.01, 20.0)]
    assert catalogues.nearest_is_target((10.001, 20.0), stars, 1)
    assert not catalogues.nearest_is_target((10.009, 20.0), stars, 1)


def entry(kind: str, on_target: bool) -> catalogues.Entry:  # noqa: FBT001
    """Return a synthetic catalogue entry."""
    return catalogues.Entry("SIMBAD", "x", kind, on_target, 5.0)


def test_the_catalogue_verdict() -> None:
    assert catalogues.verdict([], [])[0] == "PASS"
    assert catalogues.verdict([entry(catalogues.LISTED, True)], [])[0] == "PASS"  # noqa: FBT003
    assert catalogues.verdict([entry(catalogues.ECLIPSING, True)], [])[0] == "FAIL"  # noqa: FBT003
    assert catalogues.verdict([entry(catalogues.ECLIPSING, False)], [])[0] == "INCONCLUSIVE"  # noqa: FBT003
    assert catalogues.verdict([entry(catalogues.VARIABLE, True)], [])[0] == "INCONCLUSIVE"  # noqa: FBT003
    assert catalogues.verdict([entry(catalogues.VARIABLE, False)], [])[0] == "PASS"  # noqa: FBT003
    assert catalogues.verdict([], ["SIMBAD"])[0] == "INCONCLUSIVE"


def test_the_overall_verdict() -> None:
    passing = {"T1": "PASS", "T2": "PASS", "T3": "PASS", "T6": "PASS"}
    assert catalogues.overall(passing) == ("candidate", [])
    assert catalogues.overall({**passing, "T2": "INCONCLUSIVE"}) == ("candidate", [])
    assert catalogues.overall({**passing, "T1": "INCONCLUSIVE", "T2": "INCONCLUSIVE"}) == (
        "TCE, vetting inconclusive",
        ["T1", "T2"],
    )
    assert catalogues.overall({**passing, "T4": "FAIL"}) == ("not a candidate", ["T4"])
    assert catalogues.overall({**passing, "T5": "INCONCLUSIVE"}) == (
        "TCE, vetting inconclusive",
        ["T5"],
    )
