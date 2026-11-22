"""The tiled TIC cone (2026-11-22); the catalogue is synthetic, made up here."""

from pathlib import Path

import numpy as np
import pytest
from astropy import units as u
from astropy.coordinates import SkyCoord
from astropy.table import Table

from golge.catalog.tic import TICv82, tic_from_config

RNG = np.random.default_rng(7)
CENTRE = SkyCoord(270.0, 66.56, unit="deg")
OFFSETS = RNG.uniform(-1.6, 1.6, size=(3000, 2))
STARS = CENTRE.spherical_offsets_by(OFFSETS[:, 0] * u.deg, OFFSETS[:, 1] * u.deg)
IDS = RNG.permutation(np.arange(100000, 103000))


def test_tiled_cone_returns_exactly_the_stars_within_the_radius_sorted(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    tic = tic_from_config()
    calls = []

    def region(_self: TICv82, ra: float, dec: float, radius: float) -> Table:
        calls.append(radius)
        inside = STARS.separation(SkyCoord(ra, dec, unit="deg")).deg <= radius
        return Table({"ID": IDS[inside], "ra": STARS.ra.deg[inside], "dec": STARS.dec.deg[inside]})

    monkeypatch.setattr(TICv82, "region", region)
    monkeypatch.setenv("GOLGE_DATA_DIR", str(tmp_path / "data"))
    got = tic.region_tiled(270.0, 66.56, 1.0, 0.2)
    want = np.sort(IDS[STARS.separation(CENTRE).deg <= 1.0])
    assert np.array_equal(np.asarray(got["ID"]), want)
    assert all(r == 0.2 for r in calls)
    # A second run reads the kept tiles and queries nothing.
    first = len(calls)
    again = tic.region_tiled(270.0, 66.56, 1.0, 0.2)
    assert len(calls) == first
    assert np.array_equal(np.asarray(again["ID"]), want)
