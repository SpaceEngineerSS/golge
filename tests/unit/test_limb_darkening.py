"""Per-star limb darkening shared by injections and fits, on a grid made up here (not Claret's)."""

import numpy as np
import pandas as pd
import pytest

from golge.config import load_config
from golge.validation import injection
from golge.validation.limb_darkening import (
    GridModel,
    LimbDarkeningError,
    StarParameters,
    fit_prior,
    star_parameters,
)

CFG = load_config("validation")["limb_darkening"]


def _grid() -> pd.DataFrame:
    rows = [
        {"teff": t, "logg": g, "feh": f, "u1": 0.6 - t / 20000 + 0.01 * g, "u2": 0.1 + 0.02 * f}
        for t in (4000.0, 5000.0, 6000.0)
        for g in (4.0, 4.5)
        for f in (-0.5, 0.0, 0.5)
    ]
    return pd.DataFrame(rows)


def test_grid_points_are_returned_exactly_and_between_them_linearly() -> None:
    model = GridModel(_grid(), float(CFG["teff_scale"]))
    u1, u2 = model.coefficients(StarParameters(5000.0, 4.5, 0.0, feh_assumed=False))
    assert u1 == pytest.approx(0.6 - 0.25 + 0.045)
    assert u2 == pytest.approx(0.1)
    mid, _ = model.coefficients(StarParameters(5500.0, 4.5, 0.0, feh_assumed=False))
    assert mid == pytest.approx(0.6 - 5500 / 20000 + 0.045)


def test_stars_outside_the_grid_are_refused() -> None:
    model = GridModel(_grid(), float(CFG["teff_scale"]))
    with pytest.raises(LimbDarkeningError):
        model.coefficients(StarParameters(7000.0, 4.5, 0.0, feh_assumed=False))


def test_missing_metallicity_is_assumed_solar_and_missing_gravity_refused() -> None:
    star = star_parameters({"ID": 1, "Teff": 5200.0, "logg": 4.4, "MH": np.nan}, CFG)
    assert star.feh == 0.0
    assert star.feh_assumed
    with pytest.raises(LimbDarkeningError):
        star_parameters({"ID": 2, "Teff": 5200.0, "logg": None, "MH": 0.1}, CFG)


def test_fit_priors_are_centred_on_the_coefficients_the_injections_use() -> None:
    model = GridModel(_grid(), float(CFG["teff_scale"]))
    star = StarParameters(5000.0, 4.5, 0.0, feh_assumed=False)
    coefficients = model.coefficients(star)
    prior = fit_prior(model, star, CFG)
    assert (prior["u1"][0], prior["u2"][0]) == coefficients
    assert prior["u1"][1] == float(CFG["prior_sigma"])
    time = np.arange(0.0, 2.0, 0.001)
    grid = injection.draw_grid(
        injection.Star(1, np.linspace(0.0, 800.0, 4000), 1.4, coefficients),
        {**load_config("validation")["injection"], "periodic_per_star": 1, "duo_per_star": 0},
        np.random.default_rng(1),
    )
    assert (grid[0].u1, grid[0].u2) == coefficients
    centred = injection.Injection(1, "single", 100.0, 1.0, 0.1, 0.2, 0.2, (1.0,), *coefficients)
    dark = injection.Injection(1, "single", 100.0, 1.0, 0.1, 0.2, 0.2, (1.0,), 0.9, 0.0)
    a, b = injection.signal_model(time, centred), injection.signal_model(time, dark)
    assert a.min() < 1.0
    assert not np.allclose(a, b)
