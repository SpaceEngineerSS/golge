"""Gate evaluation of a fold (P3.3); light curves, TCEs and objects are synthetic, made up here."""

import numpy as np
import pandas as pd
import pytest

from golge.config import load_config
from golge.search.stitch import StarLightCurve
from golge.validation import gate, gate_run

SEARCH = load_config("search")
VALIDATION = load_config("validation")


def _lc(product: str = "QLP", depth: float = 0.0) -> StarLightCurve:
    time = np.concatenate([np.arange(0, 27, 600 / 86400), np.arange(730, 757, 600 / 86400)])
    n = time.size
    rng = np.random.default_rng(3)
    flux = 1 + rng.normal(0, 1e-3, n)
    for mid in (10.0, 740.0):
        flux[np.abs(time - mid) < 0.125] -= depth
    return StarLightCurve(
        tic_id=7,
        time=time,
        flux=flux,
        flux_err=np.full(n, 1e-3),
        quality=np.zeros(n, dtype=np.int64),
        flux_err_method=np.full(n, "product", dtype=object),
        sector=np.where(time < 100, 30, 60),
        product=np.full(n, product, dtype=object),
        cadence_s=np.full(n, 600.0),
        photometry={product: "test"},
        synthetic=True,
    )


def _obj(**extra: object) -> dict[str, object]:
    return {
        "tic_id": 7,
        "name": "synthetic b",
        "component": "a",
        "duo_case": True,
        "t0_btjd": 10.0,
        "period_days": 730.0,
        "duration_hours": 6.0,
        "depth": 0.004,
        **extra,
    }


def _duo_tce() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "tce_id": "t1",
                "kind": "duo",
                "t0_btjd": 10.01,
                "t0_2_btjd": 740.0,
                "promotion": "duo, promoted",
                "aliases": [{"period_days": 730.0, "pruned": False}],
            }
        ]
    )


def test_object_row_counts_matches_and_containment() -> None:
    row, matched = gate_run.object_row(
        _obj(), _lc(depth=0.004), _duo_tce(), {"uncotrended_sectors": []}, (SEARCH, VALIDATION)
    )
    assert row["n_covered"] == 2
    assert row["product"] == "QLP"
    assert row["qlp_category"] == "QLP cotrended"
    assert row["threshold"] == 15.4
    assert row["expected_snr"] == pytest.approx(0.004 / 1e-3 * np.sqrt(36), rel=0.15)
    assert row["expected_detectable"]
    assert row["recovered"]
    assert row["duo_contained"]
    assert matched is not None
    assert matched["tce_id"] == "t1"


def test_uncotrended_sectors_raise_the_expected_threshold() -> None:
    row, _ = gate_run.object_row(
        _obj(),
        _lc(depth=0.004),
        _duo_tce(),
        {"uncotrended_sectors": [30, 60]},
        (SEARCH, VALIDATION),
    )
    assert row["qlp_category"] == "QLP uncotrended"
    assert row["threshold"] == 57.3
    assert not row["expected_detectable"]  # about 24 < 57.3
    mixed, _ = gate_run.object_row(
        _obj(), _lc(depth=0.004), _duo_tce(), {"uncotrended_sectors": [60]}, (SEARCH, VALIDATION)
    )
    assert mixed["qlp_category"] == "QLP mixed"
    assert mixed["threshold"] == 15.4
    other, _ = gate_run.object_row(
        _obj(), _lc("TESS-SPOC"), pd.DataFrame(), {"uncotrended_sectors": []}, (SEARCH, VALIDATION)
    )
    assert other["qlp_category"] == "no QLP"
    assert not other["recovered"]
    assert not other["duo_contained"]


def test_fit_events_cover_each_epoch_in_the_data() -> None:
    time = np.arange(0.0, 100.0, 0.1)
    assert gate_run.fit_events({"kind": "periodic", "t0_btjd": 5.0, "period_days": 30.0}, time) == [
        5.0,
        35.0,
        65.0,
        95.0,
    ]
    assert gate_run.fit_events({"kind": "duo", "t0_btjd": 5.0, "t0_2_btjd": 80.0}, time) == [
        5.0,
        80.0,
    ]
    assert gate_run.fit_events({"kind": "single", "t0_btjd": 5.0, "t0_2_btjd": None}, time) == [5.0]


def test_split_statistics_by_category_is_detection_only() -> None:
    rows = pd.DataFrame(
        {
            "qlp_category": ["no QLP", "no QLP", "QLP cotrended", "QLP uncotrended"],
            "expected_detectable": [True, True, True, False],
            "recovered": [True, False, True, False],
        }
    )
    split = gate_run.split_statistics(rows, gate.detection, VALIDATION["gate"])
    assert split["no QLP"]["detection"]["fraction"] == 0.5
    assert split["QLP cotrended"]["detection"]["n"] == 1
    assert split["QLP uncotrended"]["detection"]["n"] == 0


def test_split_gate_gives_every_statistic_per_category() -> None:
    rows = pd.DataFrame(
        {
            "qlp_category": ["no QLP", "no QLP", "QLP cotrended", "QLP mixed"],
            "expected_detectable": [True, True, True, False],
            "recovered": [True, False, True, False],
            "duo_case": [False, True, True, False],
            "duo_contained": [False, True, False, False],
        }
    )
    cfg = VALIDATION["gate"]
    parameter = next(iter(cfg["parameters"]))
    split = gate_run.split_gate(rows, {0: {parameter: 0.5}, 2: {parameter: -3.0}}, cfg)
    assert set(split) == {"no QLP", "QLP cotrended", "QLP mixed"}
    assert split["no QLP"]["detection"]["fraction"] == 0.5
    assert split["no QLP"]["n_fitted"] == 1
    assert split["no QLP"]["coverage"][parameter]["n"] == 1
    assert split["no QLP"]["duo_containment"]["fraction"] == 1.0
    assert split["QLP cotrended"]["coverage"][parameter]["mean_z"] == -3.0
    assert split["QLP mixed"]["detection"]["n"] == 0
    assert split["QLP mixed"]["coverage"][parameter]["n"] == 0
