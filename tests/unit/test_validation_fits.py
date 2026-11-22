"""Minimal transit fits (P3.3) on a synthetic transit; every light curve here is synthetic."""

import numpy as np
import pytest

from golge.config import load_config
from golge.validation.fits import Start, fit_transit, light_curve, t23_from_t14

TRUE = {"t0": 2000.3, "t14": 0.30, "k": 0.06, "b": 0.3, "u": (0.4, 0.2)}
LD_PRIOR = {"u1": (0.4, 0.1), "u2": (0.2, 0.1)}


def _data(seed: int, extra_t0: float | None = None) -> tuple[np.ndarray, ...]:
    rng = np.random.default_rng(seed)
    time = np.arange(2000.0, 2000.6, 600 / 86400)
    shape = (TRUE["t14"], TRUE["k"], TRUE["b"], *TRUE["u"])
    model = light_curve(time, TRUE["t0"], 1.0e4, shape)
    if extra_t0 is not None:
        time = np.concatenate([time, time + (extra_t0 - TRUE["t0"])])
        model = np.concatenate([model, model])
    sigma = 4e-4
    return time, model + rng.normal(0, sigma, time.size), np.full(time.size, sigma)


@pytest.mark.parametrize("kind", ["single", "duo"])
def test_fit_recovers_the_injected_transit_within_its_errors(kind: str) -> None:
    second = 2730.3 if kind == "duo" else None
    time, flux, err = _data(7, second)
    start = Start(kind=kind, t0=TRUE["t0"] + 0.02, t14=0.27, depth=0.0035, t0_2=second)
    cfg = {**load_config("validation")["fit"], "nlive": 60, "dlogz": 2.0}
    result = fit_transit((time, flux, err), start, LD_PRIOR, cfg)
    for name, true in (
        ("t0_btjd", TRUE["t0"]),
        ("radius_ratio", TRUE["k"]),
        ("duration_days", TRUE["t14"]),
    ):
        assert abs(result.values[name] - true) < 4 * result.errors[name] + 1e-9, name
    if kind == "duo":
        assert abs(result.values["t0_2_btjd"] - second) < 4 * result.errors["t0_2_btjd"] + 1e-9


def test_t23_is_shorter_and_undefined_for_grazing_transits() -> None:
    assert t23_from_t14(0.3, 0.1, 0.0) == pytest.approx(0.3 * np.sqrt(0.81 / 1.21))
    assert np.isnan(t23_from_t14(0.3, 0.1, 0.95))


def _budget_cfg(**budget: float) -> dict[str, object]:
    base = {k: v for k, v in load_config("validation")["fit"].items() if k not in budget}
    for key in ("maxcall", "wall_seconds"):
        base.pop(key, None)
    return {**base, "nlive": 60, "dlogz": 2.0, **budget}


def test_a_fit_within_its_budget_is_unchanged_by_it() -> None:
    time, flux, err = _data(7)
    start = Start(kind="single", t0=TRUE["t0"] + 0.02, t14=0.27, depth=0.0035)
    free = fit_transit((time, flux, err), start, LD_PRIOR, _budget_cfg())
    held = fit_transit(
        (time, flux, err), start, LD_PRIOR, _budget_cfg(maxcall=10**7, wall_seconds=3600)
    )
    assert held.converged
    assert held.values == free.values
    assert held.errors == free.errors
    assert held.ncall == free.ncall


@pytest.mark.parametrize("budget", [{"maxcall": 500}, {"wall_seconds": 0.0}])
def test_a_fit_past_its_budget_is_not_converged(budget: dict[str, float]) -> None:
    time, flux, err = _data(7)
    start = Start(kind="single", t0=TRUE["t0"] + 0.02, t14=0.27, depth=0.0035)
    result = fit_transit((time, flux, err), start, LD_PRIOR, _budget_cfg(**budget))
    assert not result.converged
    assert result.values == {}
