"""t0_err calibration check, on synthetic light curves and z values built here."""

import importlib.util
import sys
from pathlib import Path

import numpy as np
import pytest

from golge.config import load_config
from golge.search import single
from golge.search.pipeline import _t14_max, stellar_parameters
from golge.search.stitch import StarLightCurve
from golge.search.t0_calibration import _inject_one, perturbed_starts, transit_model

REPO = Path(__file__).resolve().parents[2]


def _report_module() -> object:
    spec = importlib.util.spec_from_file_location(
        "t0cal_report", REPO / "scripts" / "p3_t0_calibration_report.py"
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["t0cal_report"] = module
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("b", [0.0, 0.5, 0.8])
def test_transit_model_has_the_requested_total_duration(b: float) -> None:
    time = np.linspace(-1.0, 1.0, 200_001)
    flux = transit_model(time, 0.0, 0.5, 0.01, b)
    inside = time[flux < 1.0]
    assert inside.max() - inside.min() == pytest.approx(0.5, rel=0.01)
    assert flux.min() < 1.0 - 0.005


def test_perturbed_starts_move_one_parameter_at_a_time() -> None:
    starts = perturbed_starts((3000.0, 0.4, 0.002), 0.25, 1.25, [0.7, 1.3])
    assert len(starts) == 6
    for start in starts:
        assert sum(a != b for a, b in zip(start, (3000.0, 0.4, 0.002), strict=True)) == 1
    assert starts[0][0] == pytest.approx(3000.0 - 0.05)


def _sector(seed: int) -> StarLightCurve:
    rng = np.random.default_rng(seed)
    cadence = 200.0 / 86400
    time = np.concatenate([np.arange(3000.0, 3012.5, cadence), np.arange(3013.5, 3026.0, cadence)])
    n = time.size
    return StarLightCurve(
        tic_id=1,
        time=time,
        flux=1 + rng.normal(0, 1e-3, n),
        flux_err=np.full(n, 1e-3),
        quality=np.zeros(n, dtype=np.int64),
        flux_err_method=np.full(n, "product", dtype=object),
        sector=np.full(n, 70),
        product=np.full(n, "QLP", dtype=object),
        cadence_s=np.full(n, 200.0),
        photometry={"QLP": "TGLC"},
        synthetic=True,
    )


@pytest.mark.parametrize("seed", [1, 2])
def test_an_injected_event_goes_through_the_search_code_and_is_measured(seed: int) -> None:
    search_cfg, detrend_cfg = load_config("search"), load_config("detrend")
    stellar = stellar_parameters({}, detrend_cfg["fallback"])
    durations = single.duration_grid(search_cfg["single"], _t14_max(stellar, detrend_cfg["window"]))
    draw = {
        "sector": 70.0,
        "product": "QLP",
        "cadence_s": 200.0,
        "duration_hours": 6.0,
        "b": 0.3,
        "target_snr": 60.0,
        "depth": 4e-3,
        "t0_true_btjd": 3006.3,
    }
    job = {"veto": {}, "placements": {70: (4, 2)}}
    row = _inject_one(_sector(seed), job, durations, draw, (search_cfg, detrend_cfg))
    assert row["synthetic"]
    assert row["recovered"]
    # The drift guard inside passed: the refit reproduces the masked pass.
    assert row["t0_err_days"] >= row["t0_err_floor_days"]
    assert abs(row["z_used"]) < 5
    assert row["n_starts"] == 6


def test_coverage_flags_an_underestimate_and_its_inflation() -> None:
    report = _report_module()
    cfg = load_config("search")["t0_calibration"]
    rng = np.random.default_rng(3)
    calibrated = rng.normal(0, 1, 2000)
    assert not report.coverage(calibrated, cfg)["underestimated"]  # type: ignore[attr-defined]
    assert report.coverage(2 * calibrated, cfg)["underestimated"]  # type: ignore[attr-defined]
    factor = report.inflation(2 * calibrated, 1)["factor"]  # type: ignore[attr-defined]
    assert factor == pytest.approx(2.0, rel=0.08)
    lo, hi = report.clopper_pearson(683, 1000, 0.95)  # type: ignore[attr-defined]
    assert lo < 0.683 < hi
