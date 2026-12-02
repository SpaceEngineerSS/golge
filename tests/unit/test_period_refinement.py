"""Period refinement of periodic fits (post-mortem fix b1); every light curve and event is synthetic.

The case: a periodic transit seen in three seasons years apart, and a start
as the one-season periodic search gives it (period slightly off, error
wide). The present prior lets the sampler settle on a wrong period; the
prior centred on a linear fit of the per-epoch event times does not.
"""

from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from golge.config import load_config
from golge.validation import gate_run
from golge.validation.fits import Start, fit_transit, light_curve, prior_transform, refine_ephemeris

T0 = 2000.3
T14 = 0.2
SHAPE_REST = (0.3, 0.4, 0.2)  # impact parameter, u1, u2
LD_PRIOR = {"u1": (0.4, 0.1), "u2": (0.2, 0.1)}
MULTI_P = 21.49
MULTI_EPOCHS = (0, 1, 59, 60, 117, 118)  # about 1,250 and 2,500 days after the first
MULTI_K = 0.035  # about 9 SNR per transit at the noise below
STEP_FRACTION = float(load_config("search")["single"]["step_fraction"])


def _fit_cfg() -> dict[str, object]:
    """The configured fit, small enough for a unit test, without the run-time budget."""
    cfg = {
        k: v
        for k, v in load_config("validation")["fit"].items()
        if k not in {"maxcall", "wall_seconds"}
    }
    return {**cfg, "nlive": 60, "dlogz": 2.0}


def _multi_season_light_curve(seed: int = 3) -> pd.DataFrame:
    """A labelled synthetic periodic transit seen only around six epochs in three seasons."""
    rng = np.random.default_rng(seed)
    time = np.concatenate(
        [np.arange(-0.5, 0.5, 600 / 86400) + T0 + n * MULTI_P for n in MULTI_EPOCHS]
    )
    sigma = 4e-4
    flux = light_curve(time, T0, MULTI_P, (T14, MULTI_K, *SHAPE_REST))
    flux = flux + rng.normal(0, sigma, time.size)
    return pd.DataFrame(
        {"time": time, "flux": flux, "flux_err": np.full(time.size, sigma), "synthetic": True}
    )


def _multi_season_events(seed: int = 3) -> pd.DataFrame:
    """Labelled synthetic per-epoch event times as the search records them, plus two strays."""
    rng = np.random.default_rng(seed)
    n = np.asarray(MULTI_EPOCHS, dtype=float)
    times = T0 + n * MULTI_P + rng.normal(0, 0.01, n.size)
    stray = [T0 + 59 * MULTI_P + 2.0, T0 + 100 * MULTI_P + 8.0]
    return pd.DataFrame(
        {
            "t0_btjd": [*times, *stray],
            "t0_err_days": np.nan,  # search-pass events record no mid-time error
            "duration_days": 0.22,
            "snr": [9.0] * n.size + [6.0, 12.0],
            "synthetic": True,
        }
    )


def _one_season_start() -> Start:
    """A periodic start as the one-season search gives it: period off, error wide."""
    return Start(
        kind="periodic",
        t0=T0 + 0.003,
        t14=0.22,
        depth=MULTI_K**2,
        period=MULTI_P + 0.004,
        period_err=0.07,
    )


def _event_arrays(events: pd.DataFrame) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    errors = STEP_FRACTION * events["duration_days"].to_numpy() / np.sqrt(12.0)
    return events["t0_btjd"].to_numpy(), errors, events["snr"].to_numpy()


def test_refine_ephemeris_recovers_the_period_from_the_events_and_drops_strays() -> None:
    events = _multi_season_events()
    assert events["synthetic"].all()
    cfg = load_config("validation")["fit"]
    found = refine_ephemeris(_event_arrays(events), _one_season_start(), cfg, STEP_FRACTION)
    assert found is not None
    assert found.epochs == MULTI_EPOCHS  # the strays are not among them
    assert abs(found.period - MULTI_P) < 3 * found.period_err
    assert abs(found.t0 - T0) < 0.02
    assert found.half_width >= float(cfg["period_prior_sigmas"]) * found.period_err
    assert found.half_width < 0.01 * 5 * 0.07  # far narrower than the search's prior
    assert abs(found.period - MULTI_P) < found.half_width


def test_refine_ephemeris_needs_two_epochs_and_floors_the_width() -> None:
    cfg = load_config("validation")["fit"]
    start = _one_season_start()
    one = (np.array([T0]), np.array([0.01]), np.array([9.0]))
    assert refine_ephemeris(one, start, cfg, STEP_FRACTION) is None
    # Two events of the same epoch are one epoch.
    same = (np.array([T0, T0 + 0.01]), np.array([0.01, 0.01]), np.array([9.0, 8.0]))
    assert refine_ephemeris(same, start, cfg, STEP_FRACTION) is None
    # Two epochs with errors far below the grid: the floor sets the width.
    times = np.array([T0, T0 + 10 * MULTI_P])
    found = refine_ephemeris((times, np.full(2, 1e-9), np.full(2, 9.0)), start, cfg, STEP_FRACTION)
    assert found is not None
    floor = float(cfg["period_refine_floor_steps"]) * STEP_FRACTION * start.t14 / 10
    assert found.half_width == pytest.approx(floor)
    assert found.half_width > 0


def test_the_period_prior_takes_the_refined_half_width() -> None:
    start = _one_season_start()
    cube = np.full(6, 0.5)
    old = prior_transform(start, LD_PRIOR, 0, 4.0)
    assert old(np.r_[cube, 0.0])[6] == pytest.approx(MULTI_P + 0.004 - 5 * 0.07)
    narrow = replace(start, period=MULTI_P, period_half_width=2e-4)
    new = prior_transform(narrow, LD_PRIOR, 0, 4.0)
    assert new(np.r_[cube, 0.0])[6] == pytest.approx(MULTI_P - 2e-4)
    assert new(np.r_[cube, 1.0])[6] == pytest.approx(MULTI_P + 2e-4)


def _multi_season_fit(start: Start) -> dict[str, float]:
    lc = _multi_season_light_curve()
    assert lc["synthetic"].all()
    data = (lc["time"].to_numpy(), lc["flux"].to_numpy(), lc["flux_err"].to_numpy())
    result = fit_transit(data, start, LD_PRIOR, _fit_cfg())
    assert result.converged
    values = result.values  # noqa: PD011 - the fit's posterior medians, not a pandas object
    return {
        "period_z": (values["period_days"] - MULTI_P) / result.errors["period_days"],
        "t0_z": (values["t0_btjd"] - T0) / result.errors["t0_btjd"],
        "t14": values["duration_days"],
    }


def test_the_search_prior_walks_to_a_wrong_period_on_a_multi_season_transit() -> None:
    # The case the refinement fixes: the present prior, +-5 search errors.
    fit = _multi_season_fit(_one_season_start())
    assert abs(fit["period_z"]) > 5 or abs(fit["t0_z"]) > 5


def test_the_refined_prior_recovers_the_period_on_a_multi_season_transit() -> None:
    tce = {
        "kind": "periodic",
        "t0_btjd": T0 + 0.003,
        "duration_days": 0.22,
        "depth": MULTI_K**2,
        "period_days": MULTI_P + 0.004,
        "period_err_days": 0.07,
    }
    cfg = load_config("validation")["fit"]
    refined, record = gate_run.refine_tce(tce, _multi_season_events(), cfg, STEP_FRACTION)
    assert record["status"] == "refined"
    assert record["epochs"] == list(MULTI_EPOCHS)
    start = Start(
        kind="periodic",
        t0=float(refined["t0_btjd"]),
        t14=0.22,
        depth=MULTI_K**2,
        period=float(refined["period_days"]),
        period_err=0.07,
        period_half_width=float(record["prior_half_width_days"]),
    )
    fit = _multi_season_fit(start)
    assert abs(fit["period_z"]) < 3
    assert abs(fit["t0_z"]) < 3
    assert fit["t14"] == pytest.approx(T14, abs=0.03)


def test_refine_tce_keeps_the_search_prior_without_events_or_when_switched_off() -> None:
    tce = {"kind": "periodic", "t0_btjd": 1.0, "duration_days": 0.2, "period_days": 30.0}
    cfg = load_config("validation")["fit"]
    assert cfg["period_refine"] is True
    same, record = gate_run.refine_tce(tce, None, cfg, STEP_FRACTION)
    assert same == tce
    assert "kept" in record["status"]
    off, record = gate_run.refine_tce(
        tce, _multi_season_events(), {**cfg, "period_refine": False}, STEP_FRACTION
    )
    assert off == tce
    assert record["status"] == "not applied"
    _, record = gate_run.refine_tce({**tce, "kind": "duo"}, None, cfg, STEP_FRACTION)
    assert record["status"] == "not applied"
