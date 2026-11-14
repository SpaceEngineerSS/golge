"""Field rule of the ADR 0005 confirmatory test, on positions and sector lists made up here."""

import astropy.units as u
import numpy as np
import pandas as pd
from astropy.coordinates import BarycentricMeanEcliptic, SkyCoord

from golge.config import load_config
from golge.cotrend.confirm import (
    Key,
    band_centre,
    cone_rows,
    cvz_ccd_sectors,
    draw_fields,
    far_from,
    field_ccd_sectors,
    preferred,
    tile_centres,
)


def test_band_centres_stay_in_the_ecliptic_latitude_band() -> None:
    rng = np.random.default_rng(1)
    for _ in range(200):
        ra, dec = band_centre(rng, 15.0, 60.0)
        lat = SkyCoord(ra * u.deg, dec * u.deg).transform_to(BarycentricMeanEcliptic).lat.deg
        assert 15.0 - 1e-6 <= abs(lat) <= 60.0 + 1e-6


def test_far_from_uses_the_angular_separation() -> None:
    assert far_from(10.0, 0.0, [(16.0, 0.0)], 5.0)
    assert not far_from(10.0, 0.0, [(14.0, 0.0)], 5.0)
    assert far_from(10.0, 0.0, [], 5.0)


def test_preferred_takes_unused_ccd_sectors_first_and_the_pilot_ones_last() -> None:
    pilot, study = {(1, 1, 1), (2, 1, 1)}, {(2, 1, 1), (3, 1, 1)}
    keys = [(1, 1, 1), (2, 1, 1), (3, 1, 1), (4, 1, 1)]
    rng = np.random.default_rng(0)
    assert preferred(keys, [pilot, study], 1, rng) == [(4, 1, 1)]
    assert preferred(keys, [pilot, study], 2, rng) == [(3, 1, 1), (4, 1, 1)]
    assert preferred(keys, [pilot, study], 3, rng) == [(1, 1, 1), (3, 1, 1), (4, 1, 1)]
    assert len(preferred(keys, [pilot, study], 9, rng)) == 4


def test_cvz_ccd_sectors_come_from_the_earliest_and_latest_year_on_the_ccd() -> None:
    placements: list[Key] = [(s, 4, 2) for s in (61, 62, 63, 64, 87, 88, 89, 90)] + [(74, 3, 2)]
    year_of = {
        61: 2023,
        62: 2023,
        63: 2023,
        64: 2023,
        74: 2024,
        87: 2025,
        88: 2025,
        89: 2025,
        90: 2025,
    }
    cfg = {"cvz_camera": 4, "cvz_ccd": 2, "cvz_per_year": 3}
    keys = cvz_ccd_sectors(placements, cfg, year_of, [set(), set()], np.random.default_rng(3))
    assert len(keys) == 6
    assert {year_of[k[0]] for k in keys} == {2023, 2025}
    assert all((k[1], k[2]) == (4, 2) for k in keys)


def test_a_field_needs_a_sector_in_each_era() -> None:
    rng = np.random.default_rng(0)
    assert field_ccd_sectors([(60, 1, 1), (70, 1, 2)], 56, [set()], rng) is None
    keys = field_ccd_sectors([(10, 1, 1), (60, 2, 3), (70, 1, 2)], 56, [set()], rng)
    assert keys is not None
    assert keys[0] == (10, 1, 1)
    assert keys[1][0] >= 56


def test_draw_fields_is_reproducible_and_applies_every_condition() -> None:
    cfg = {**load_config("cotrend")["confirm"], "n_fields": 3, "max_field_draws": 50}

    def placements(ra: float, _dec: float) -> list[Key]:
        return [(5, 1, 1), (70, 2, 2)] if ra < 300 else [(70, 2, 2)]

    def count(_ra: float, dec: float, _sector: int) -> int:
        return 5000 if dec > -50 else 10

    first, log = draw_fields(cfg, [(0.0, 0.0)], [set()], placements, count)
    again, _ = draw_fields(cfg, [(0.0, 0.0)], [set()], placements, count)
    assert first == again
    assert len(first) == 3
    reasons = {entry.get("rejected") for entry in log}
    assert None in reasons
    for field in first:
        assert field["ra_deg"] < 300
        assert field["dec_deg"] > -50
        assert field["ccd_sectors"] == [(5, 1, 1), (70, 2, 2)]
    positions = [(f["ra_deg"], f["dec_deg"]) for f in first]
    for i, (ra, dec) in enumerate(positions):
        assert far_from(ra, dec, [*positions[:i], (0.0, 0.0)], float(cfg["min_separation_deg"]))


def test_tiles_cover_the_whole_cone() -> None:
    rng = np.random.default_rng(4)
    for ra, dec in ((90.0, -66.6), (20.0, 50.0), (200.0, 0.0)):
        tiles = tile_centres(ra, dec, 2.0, 0.5)
        centre = SkyCoord(ra * u.deg, dec * u.deg)
        points = centre.directional_offset_by(
            rng.uniform(0, 360, 400) * u.deg, np.sqrt(rng.uniform(0, 1, 400)) * 2.0 * u.deg
        )
        grid = SkyCoord([t[0] for t in tiles] * u.deg, [t[1] for t in tiles] * u.deg)
        _, gap, _ = points.match_to_catalog_sky(grid)
        assert gap.deg.max() <= 0.5 + 1e-6


def test_cone_rows_equal_the_full_cone_and_stop_early_on_request() -> None:
    rng = np.random.default_rng(5)
    centre = SkyCoord(30.0 * u.deg, 40.0 * u.deg)
    stars = centre.directional_offset_by(
        rng.uniform(0, 360, 3000) * u.deg, np.sqrt(rng.uniform(0, 1, 3000)) * 2.6 * u.deg
    )
    sky = pd.DataFrame(
        {
            "tic_id": np.arange(3000),
            "ra_deg": stars.ra.deg,
            "dec_deg": stars.dec.deg,
            "sector": 58,
            "obsid": [f"o{i}" for i in range(3000)],
        }
    )
    calls: list[float] = []

    def query(ra: float, dec: float, radius: float) -> pd.DataFrame:
        calls.append(radius)
        here = SkyCoord(ra * u.deg, dec * u.deg).separation(stars).deg <= radius
        return sky[here]

    rows = cone_rows((30.0, 40.0), 2.0, 0.5, query)
    full = sky[centre.separation(stars).deg <= 2.0]
    assert set(rows["obsid"]) == set(full["obsid"])
    assert not rows["obsid"].duplicated().any()
    assert set(calls) == {0.5}
    few = cone_rows((30.0, 40.0), 2.0, 0.5, query, stop_at=100)
    assert few["tic_id"].nunique() >= 100
    assert len(few) < len(rows)


def test_concurrent_tiles_give_the_same_rows_in_the_same_order() -> None:
    import time  # noqa: PLC0415

    rng = np.random.default_rng(6)
    centre = SkyCoord(60.0 * u.deg, -30.0 * u.deg)
    stars = centre.directional_offset_by(
        rng.uniform(0, 360, 1500) * u.deg, np.sqrt(rng.uniform(0, 1, 1500)) * 2.6 * u.deg
    )
    sky = pd.DataFrame(
        {
            "tic_id": np.arange(1500),
            "ra_deg": stars.ra.deg,
            "dec_deg": stars.dec.deg,
            "sector": 61,
            "obsid": [f"o{i}" for i in range(1500)],
        }
    )
    delays = iter(rng.uniform(0.0, 0.02, 1000))

    def query(ra: float, dec: float, radius: float) -> pd.DataFrame:
        time.sleep(next(delays))
        here = SkyCoord(ra * u.deg, dec * u.deg).separation(stars).deg <= radius
        return sky[here]

    one = cone_rows((60.0, -30.0), 2.0, 0.5, query)
    three = cone_rows((60.0, -30.0), 2.0, 0.5, query, threads=3)
    pd.testing.assert_frame_equal(one, three)
