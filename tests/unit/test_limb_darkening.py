"""Per-star limb darkening shared by injections and fits, on grids made up here (not Claret's)."""

import numpy as np
import pandas as pd
import pytest

from golge.catalog import claret
from golge.config import load_config
from golge.validation import injection
from golge.validation.limb_darkening import (
    ClaretModel,
    Coefficients,
    GridModel,
    LimbDarkeningError,
    StarParameters,
    fit_prior,
    star_parameters,
)

CFG = load_config("validation")["limb_darkening"]


def _u1(t: float, g: float) -> float:
    return 0.6 - t / 20000 + 0.01 * g


def _grid(drop: tuple[float, float, float] | None = None) -> pd.DataFrame:
    rows = [
        {"teff": t, "logg": g, "feh": f, "u1": _u1(t, g), "u2": 0.1 + 0.02 * f}
        for t in (4000.0, 5000.0, 6000.0)
        for g in (4.0, 4.5)
        for f in (-0.5, 0.0, 0.5)
        if (t, g, f) != drop
    ]
    return pd.DataFrame(rows)


def _star(t: float, g: float, f: float) -> StarParameters:
    return StarParameters(t, g, f, feh_assumed=False)


def test_linear_interpolation_on_the_grids_own_axes() -> None:
    model = GridModel(_grid())
    exact = model.coefficients(_star(5000.0, 4.5, 0.0))
    assert exact == Coefficients(pytest.approx(_u1(5000, 4.5)), pytest.approx(0.1), "")
    mid = model.coefficients(_star(5500.0, 4.25, 0.25))
    assert mid.u1 == pytest.approx(_u1(5500, 4.25))
    assert mid.u2 == pytest.approx(0.105)
    assert mid.flag == ""


def test_outside_the_grid_takes_the_nearest_edge_and_is_flagged() -> None:
    model = GridModel(_grid())
    out = model.coefficients(_star(3300.0, 5.0, 0.0))
    edge = model.coefficients(_star(4000.0, 4.5, 0.0))
    assert (out.u1, out.u2) == pytest.approx((edge.u1, edge.u2))
    assert "outside the grid" in out.flag


def test_a_cell_without_a_model_takes_the_nearest_grid_point_and_is_flagged() -> None:
    model = GridModel(_grid(drop=(5000.0, 4.5, 0.0)))
    near = model.coefficients(_star(5050.0, 4.45, 0.05))
    assert "without a model" in near.flag
    assert np.isfinite(near.u1)


def test_missing_metallicity_is_assumed_solar_and_missing_gravity_refused() -> None:
    star = star_parameters({"ID": 1, "Teff": 5200.0, "logg": 4.4, "MH": np.nan}, CFG)
    assert star.feh == 0.0
    assert star.feh_assumed
    with pytest.raises(LimbDarkeningError):
        star_parameters({"ID": 2, "Teff": 5200.0, "logg": None, "MH": 0.1}, CFG)


def test_fit_priors_are_centred_on_the_coefficients_the_injections_use() -> None:
    coefficients = GridModel(_grid()).coefficients(_star(5000.0, 4.5, 0.0))
    prior = fit_prior(coefficients, CFG)
    assert prior["u1"] == (coefficients.u1, 0.1)
    assert prior["u2"] == (coefficients.u2, 0.1)
    star = injection.Star(1, np.linspace(0.0, 800.0, 4000), 1.4, (coefficients.u1, coefficients.u2))
    grid = injection.draw_grid(
        star,
        {**load_config("validation")["injection"], "periodic_per_star": 1, "duo_per_star": 0},
        np.random.default_rng(1),
    )
    assert (grid[0].u1, grid[0].u2) == (coefficients.u1, coefficients.u2)


# A reply of the VizieR ASU service in the layout documented for table25 (labels,
# units, rule, rows); the values are made up.
REPLY = """#
#   VizieR Astronomical Server
#Column\tlogg\t(F5.2)
logg\tTeff\tZ\txi\taLSM\tbLSM\taPCM\tbPCM\tMod
[cm/s2]\tK\t[Sun]\tkm/s\t \t \t \t \t
-----\t------\t----\t----\t--------\t--------\t--------\t--------\t-
4.50\t5000\t0.0\t2.0\t0.4000\t0.2000\t0.4100\t0.2100\tA
4.50\t5000\t0.0\t1.0\t0.3900\t0.2100\t0.4000\t0.2200\tA
4.50\t5250\t0.0\t2.0\t0.3800\t0.2200\t0.3900\t0.2300\tA
"""


def test_the_asu_reply_becomes_the_grid_of_the_configured_method_and_microturbulence() -> None:
    rows = claret.parse_tsv(REPLY)
    assert list(rows.columns) == ["logg", "Teff", "Z", "xi", "aLSM", "bLSM", "aPCM", "bPCM", "Mod"]
    grid = claret.grid_table(rows, CFG)
    assert len(grid) == 2
    assert grid.loc[0, "u1"] == pytest.approx(0.40)
    assert grid.loc[0, "u2"] == pytest.approx(0.20)
    pcm = claret.grid_table(rows, {**CFG, "coefficients": "PCM"})
    assert pcm.loc[0, "u1"] == pytest.approx(0.41)
    with pytest.raises(ValueError, match="no table"):
        claret.parse_tsv("#only comments\n")


def _phoenix() -> pd.DataFrame:
    rows = [
        {"teff": t, "logg": g, "u1": 0.2 + t / 50000, "u2": 0.4 - g / 100}
        for t in (2300.0, 2800.0, 3300.0, 3800.0, 4500.0, 5000.0, 6000.0)
        for g in (2.5, 4.0, 5.0, 6.0)
    ]
    return pd.DataFrame(rows)


def _claret() -> ClaretModel:
    cfg = {**CFG, "switch_teff_k": 4500.0, "phoenix_model": "PC", "phoenix_type": "q"}
    return ClaretModel(GridModel(_grid()), GridModel(_phoenix()), cfg)


@pytest.mark.parametrize("teff", [3300.0, 2800.0])
def test_m_dwarfs_get_phoenix_coefficients_unflagged(teff: float) -> None:
    got = _claret().coefficients(_star(teff, 5.0, 0.0))
    assert got.source == "PHOENIX-PC q"
    assert got.flag == ""
    assert got.u1 == pytest.approx(0.2 + teff / 50000)


def test_atlas_above_the_switch_and_phoenix_where_atlas_ends() -> None:
    model = _claret()
    sun_like = model.coefficients(_star(5000.0, 4.5, 0.0))
    assert sun_like.source == "ATLAS"
    assert sun_like.flag == ""
    high_gravity = model.coefficients(_star(5000.0, 5.5, 0.0))  # beyond the ATLAS grid here
    assert high_gravity.source == "PHOENIX-PC q"
    assert high_gravity.flag == ""


def test_only_stars_outside_both_grids_are_flagged() -> None:
    assert "outside the grid" in _claret().coefficients(_star(2000.0, 5.0, 0.0)).flag
    assert "outside the grid" in _claret().coefficients(_star(5000.0, 6.5, 0.0)).flag


@pytest.mark.network
def test_real_claret_tables_give_m_dwarfs_phoenix_coefficients() -> None:
    model = ClaretModel(GridModel(claret.load(CFG)), GridModel(claret.load_phoenix(CFG)), CFG)
    for teff in (3300.0, 2800.0):
        got = model.coefficients(_star(teff, 5.0, 0.0))
        assert got.source.startswith("PHOENIX")
        assert got.flag == ""
