"""Minimal transit fits (P3.3) on a synthetic transit; every light curve here is synthetic."""

import numpy as np
import pytest

from golge.config import load_config
from golge.validation.fits import (
    Start,
    fit_transit,
    light_curve,
    measured_error,
    prior_transform,
    reference_epoch,
    t23_from_t14,
    wall_limit,
    window_durations,
)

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


def _periodic(epochs: range, seed: int = 11) -> tuple[np.ndarray, ...]:
    """A synthetic periodic transit (P = 30 d) observed only around the given epochs."""
    rng = np.random.default_rng(seed)
    period = 30.0
    time = np.concatenate(
        [np.arange(-0.6, 0.6, 600 / 86400) + TRUE["t0"] + n * period for n in epochs]
    )
    shape = (TRUE["t14"], TRUE["k"], TRUE["b"], *TRUE["u"])
    sigma = 4e-4
    flux = light_curve(time, TRUE["t0"], period, shape) + rng.normal(0, sigma, time.size)
    return time, flux, np.full(time.size, sigma)


def test_the_reference_epoch_is_the_mean_epoch_of_the_in_transit_points() -> None:
    start = Start(kind="periodic", t0=TRUE["t0"], t14=0.3, depth=0.0036, period=30.0)
    assert reference_epoch(_periodic(range(11))[0], start) == 5
    assert reference_epoch(_periodic(range(8, 11))[0], start) == 9
    single = Start(kind="single", t0=TRUE["t0"], t14=0.3, depth=0.0036)
    assert reference_epoch(_periodic(range(11))[0], single) == 0


def test_a_periodic_fit_at_the_reference_epoch_reports_the_start_epoch() -> None:
    time, flux, err = _periodic(range(12))
    start = Start(
        kind="periodic",
        t0=TRUE["t0"] + 0.02,
        t14=0.27,
        depth=0.0035,
        period=30.0005,
        period_err=0.002,
    )
    cfg = {**_budget_cfg(), "sample": "rslice", "reference_epoch": True}
    result = fit_transit((time, flux, err), start, LD_PRIOR, cfg)
    assert result.converged
    assert abs(result.values["t0_btjd"] - TRUE["t0"]) < 4 * result.errors["t0_btjd"]
    assert abs(result.values["period_days"] - 30.0) < 4 * result.errors["period_days"]
    assert abs(result.values["duration_days"] - TRUE["t14"]) < 4 * result.errors["duration_days"]


def test_the_t14_prior_spans_its_configured_factor_each_way() -> None:
    start = Start(kind="single", t0=TRUE["t0"], t14=0.3, depth=0.0036)
    factor = float(load_config("validation")["fit"]["t14_prior_factor"])
    transform = prior_transform(start, LD_PRIOR, 0, factor)
    low, high = (transform(np.array([0.5, c, 0.5, 0.5, 0.5, 0.5]))[1] for c in (0.0, 1.0))
    assert low == pytest.approx(0.3 / factor)
    assert high == pytest.approx(0.3 * factor)
    assert factor == 4.0


def test_the_fit_window_follows_the_t14_prior() -> None:
    cfg = load_config("validation")["fit"]
    assert window_durations(cfg) == pytest.approx(4.0)
    # At the longest allowed duration, baseline_durations of data remain each side.
    longest_half = 0.5 * float(cfg["t14_prior_factor"])
    assert window_durations(cfg) - longest_half == pytest.approx(cfg["baseline_durations"])
    assert window_durations({"t14_prior_factor": 2.0, "baseline_durations": 1.0}) == 2.0


def test_measured_error_is_the_scatter_for_white_noise() -> None:

    rng = np.random.default_rng(3)
    time = np.arange(0.0, 25.0, 600 / 86400)
    flux = 1.0 + rng.normal(0.0, 1e-3, time.size)
    noise = measured_error(
        time, flux, [12.0], duration_days=0.3, half_width_days=1.2, cadence_days=600 / 86400
    )
    assert noise is not None
    assert noise["sigma_w"] == pytest.approx(1e-3, rel=0.1)
    assert noise["beta"] < 1.5
    assert noise["error"] == pytest.approx(noise["sigma_w"] * noise["beta"])


def test_measured_error_grows_with_noise_correlated_at_the_duration() -> None:

    rng = np.random.default_rng(3)
    time = np.arange(0.0, 25.0, 600 / 86400)
    white = rng.normal(0.0, 1e-3, time.size)
    # Synthetic red noise: a slow wave of the transit's timescale.
    red = 1e-3 * np.sin(2 * np.pi * time / 0.9 + rng.uniform(0, 6.28))
    noise = measured_error(
        time,
        1.0 + white + red,
        [12.0],
        duration_days=0.3,
        half_width_days=1.2,
        cadence_days=600 / 86400,
    )
    plain = measured_error(
        time, 1.0 + white, [12.0], duration_days=0.3, half_width_days=1.2, cadence_days=600 / 86400
    )
    assert noise is not None
    assert plain is not None
    assert noise["beta"] > 2.0
    assert noise["error"] > 1.5 * plain["error"]


def test_measured_error_needs_points_outside_the_fit_window() -> None:

    time = np.arange(0.0, 2.0, 600 / 86400)
    flux = np.ones(time.size)
    assert (
        measured_error(
            time, flux, [1.0], duration_days=0.3, half_width_days=1.2, cadence_days=600 / 86400
        )
        is None
    )  # all inside
    assert (
        measured_error(
            time, flux, [1.0], duration_days=0.3, half_width_days=0.2, cadence_days=600 / 86400
        )
        is None
    )  # zero scatter


def test_the_wall_limit_grows_with_the_points_above_the_reference() -> None:
    cfg = {"wall_seconds": 100.0, "wall_reference_points": 1000}
    assert wall_limit(cfg, 10) == 100.0
    assert wall_limit(cfg, 1000) == 100.0
    assert wall_limit(cfg, 4000) == 400.0
    assert wall_limit({"wall_seconds": 100.0}, 4000) == 100.0
    assert wall_limit({}, 4000) == float("inf")
