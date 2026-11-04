"""Stage 1 aggregation and stage 2 selection on synthetic study outputs."""

import json
from pathlib import Path

import numpy as np
import pandas as pd

from golge.cotrend.stage2 import find_stars, pilot_ccd_sectors, stage1_report

CFG = {
    "acceptance": {"min_measured_fraction": 0.8},
    "stage2": {"n_margin": 1.25, "max_stars": 300},
}
STUDY = {"max_retention_loss": 0.05}


def _write(directory: Path, index: int, method: str, k: int, minimum: int | None) -> None:
    summary = {
        "sector": 60 + index,
        "camera": 4,
        "ccd": 2,
        "method": method,
        "k_chosen": {"sysrem": k, "pca": k + 1},
        "minimum_stars": minimum,
        "max_retention_loss": 0.01,
    }
    (directory / f"ccd{index}_summary.json").write_text(json.dumps(summary))


def _retention(directory: Path, index: int, loss: float) -> None:
    rows = [
        {"arm": arm, "duration_hours": h, "retained": value, "synthetic": True}
        for h in (2.0, 24.0)
        for arm, value in (("none", 0.95), ("unmasked", 0.95 - loss), ("masked", 0.94))
    ]
    pd.DataFrame(rows).to_parquet(directory / f"ccd{index}_retention.parquet")


def test_stage1_report_applies_the_preregistered_rules(tmp_path: Path) -> None:
    for i, (method, k, minimum) in enumerate(
        [("sysrem", 2, 20), ("sysrem", 3, 40), ("pca", 4, 10), ("sysrem", 3, None), ("pca", 2, 20)]
    ):
        _write(tmp_path, i, method, k, minimum)
        _retention(tmp_path, i, 0.02)
    report = stage1_report(tmp_path, STUDY, CFG)
    assert report["method"] == "sysrem"
    assert report["k"] == 3  # median of 2, 3, 4, 3, 2 = 3 (sysrem k of every CCD-sector)
    assert report["n_stars_stage2"] == 50  # ceil(1.25 * 40)
    assert report["measured_fraction"] == 0.8
    assert report["accepted"]


def test_stage1_report_rejects_retention_loss(tmp_path: Path) -> None:
    for i in range(3):
        _write(tmp_path, i, "pca", 2, 20)
        _retention(tmp_path, i, 0.08)
    report = stage1_report(tmp_path, STUDY, CFG)
    assert report["method"] == "pca"
    assert not report["retention_ok"]
    assert not report["accepted"]


def test_pilot_ccd_sectors_keeps_only_qlp_sectors() -> None:
    stars = pd.DataFrame(
        {
            "tic_id": [1],
            "ra_deg": [10.0],
            "dec_deg": [20.0],
            "observed_ccds": [[np.array([17, 2, 4]), np.array([58, 2, 3])]],
        }
    )
    places = pilot_ccd_sectors(stars, {1: [58]})
    assert places[["sector", "camera", "ccd"]].to_numpy().tolist() == [[58, 2, 3]]


def test_find_stars_stops_when_enough_are_confirmed() -> None:
    candidates = pd.DataFrame(
        {
            "tic_id": np.arange(100),
            "ra_deg": 0.0,
            "dec_deg": 0.0,
            "sector": 58,
            "obsid": [str(i) for i in range(100)],
        }
    )
    looked: list[int] = []

    def lookup(batch: pd.DataFrame) -> pd.DataFrame:
        looked.extend(int(t) for t in batch["tic_id"])
        return pd.DataFrame(
            {"tic_id": batch["tic_id"], "sector": 58, "camera": 2, "ccd": batch["tic_id"] % 2 + 3}
        )

    chosen = find_stars(candidates, {(58, 2, 3): 10}, lookup, 1.5, 1)
    assert len(chosen) == 10
    assert set(chosen["tic_id"] % 2) == {0}
    assert len(looked) < 100
