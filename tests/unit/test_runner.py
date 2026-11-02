from collections.abc import Mapping
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest

from golge.campaign.runner import done_jobs, run_jobs
from golge.detrend.benchmark import summarise, transit_model
from golge.search.far import choose_threshold, far_curve


def square(job: Mapping[str, Any]) -> dict[str, Any]:
    if job["tic_id"] == 3:
        message = "deliberate failure"
        raise RuntimeError(message)
    return {"value": int(job["tic_id"]) ** 2}


def _jobs(tmp_path: Path, digest: str) -> list[dict[str, Any]]:
    return [
        {
            "tic_id": t,
            "step": "test",
            "variant": "observed",
            "config_hash": digest,
            "log_dir": str(tmp_path / "logs"),
        }
        for t in (1, 2, 3)
    ]


def test_runner_records_failures_and_resumes(tmp_path: Path) -> None:
    manifest = tmp_path / "manifest.duckdb"
    outcomes = run_jobs(square, _jobs(tmp_path, "h1"), manifest, workers=2)
    status = {o["tic_id"]: o["status"] for o in outcomes}
    assert status == {1: "done", 2: "done", 3: "failed"}
    assert (
        (tmp_path / "logs" / "tic3_test_observed.log")
        .read_text(encoding="utf-8")
        .count("deliberate failure")
    )
    assert done_jobs(manifest, "test", "h1") == {(1, "observed"), (2, "observed")}
    rerun = run_jobs(square, _jobs(tmp_path, "h1"), manifest, workers=2)
    assert [o["tic_id"] for o in rerun] == [3]
    changed = run_jobs(square, _jobs(tmp_path, "h2"), manifest, workers=2)
    assert len(changed) == 3


def test_far_curve_adopts_the_larger_variant() -> None:
    values = pd.DataFrame(
        {"variant": ["inverted"] * 3 + ["orbit_shift"] * 5, "snr": [5, 6, 9, 5, 6, 7, 8, 12]}
    )
    curve = far_curve(
        values, "snr", np.array([5.0, 8.0, 10.0, 13.0]), {"inverted": 100, "orbit_shift": 100}
    )
    assert curve["adopted"].tolist() == [0.05, 0.02, 0.01, 0.0]
    assert choose_threshold(curve, 0.01) == 10.0


def test_benchmark_summary_picks_smallest_passing_k() -> None:
    rows = pd.DataFrame(
        {
            "product": ["QLP"] * 4,
            "k": [2.0, 2.0, 3.0, 3.0],
            "duration_hours": [4.0, 20.0, 4.0, 20.0],
            "retained": [0.95, 0.80, 0.97, 0.93],
        }
    )
    _, chosen = summarise(rows, 0.9)
    assert chosen == {"QLP": 3.0}


def test_benchmark_model_has_requested_duration_and_depth() -> None:
    t = np.linspace(-1, 1, 20001)
    model = transit_model(t, 0.0, 0.5, 0.005)
    in_transit = t[model < 1.0]
    assert in_transit.max() - in_transit.min() == pytest.approx(0.5, rel=0.02)
    assert 1 - model.min() == pytest.approx(0.005, rel=0.3)
