from collections.abc import Mapping
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pandas as pd
import pytest

from golge.campaign import runner
from golge.campaign.runner import WorkerPlan, done_jobs, run_jobs, worker_plan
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


HIGH = {"enabled": True, "workers": 4, "start_min_free_gb": 8.0, "floor_free_gb": 3.0}


def test_worker_plan_uses_more_workers_only_with_free_memory(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(runner, "free_memory_gb", lambda: 10.0)
    assert worker_plan({"workers": 2, "night_mode": HIGH}) == (4, (2, 3.0))
    assert worker_plan({"workers": 2, "night_mode": {**HIGH, "enabled": False}}) == (2, None)
    assert worker_plan({"workers": 2}) == (2, None)
    monkeypatch.setattr(runner, "free_memory_gb", lambda: 7.9)
    assert worker_plan({"workers": 2, "night_mode": HIGH}) == (2, None)


def test_runner_falls_back_below_the_memory_floor_and_finishes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(runner, "free_memory_gb", lambda: 1.0)
    jobs = [
        {**j, "tic_id": t} for t, j in zip(range(10, 18), _jobs(tmp_path, "h3") * 3, strict=False)
    ]
    with caplog.at_level("WARNING"):
        outcomes = run_jobs(square, jobs, tmp_path / "m.duckdb", WorkerPlan(4, (2, 3.0)))
    assert sorted(o["tic_id"] for o in outcomes) == list(range(10, 18))
    assert all(o["status"] == "done" for o in outcomes)
    assert any("then 2 workers" in r.getMessage() for r in caplog.records)


def report_priority(job: Mapping[str, Any]) -> dict[str, Any]:
    import os  # noqa: PLC0415

    import psutil  # noqa: PLC0415

    return {
        "tic": int(job["tic_id"]),
        "nice": int(psutil.Process().nice()),
        "blas": os.environ.get("OPENBLAS_NUM_THREADS"),
    }


def test_workers_run_at_background_priority_with_one_blas_thread(tmp_path: Path) -> None:

    from golge.config import load_config  # noqa: PLC0415
    from golge.process import _priority_value  # noqa: PLC0415

    cfg = load_config("runtime")["process"]
    outcomes = run_jobs(report_priority, _jobs(tmp_path, "h4")[:2], tmp_path / "p.duckdb", 2)
    expected = _priority_value(str(cfg["priority"]))
    assert {o["summary"]["nice"] for o in outcomes} == {expected}
    assert {o["summary"]["blas"] for o in outcomes} == {str(cfg["blas_threads"])}


def test_background_lowers_and_reports_this_process() -> None:
    import psutil  # noqa: PLC0415

    from golge.process import _priority_value, background, is_background  # noqa: PLC0415

    before = psutil.Process().nice()
    try:
        background({"priority": "below_normal", "io_priority": "low", "blas_threads": 1})
        assert is_background({"priority": "below_normal"})
        assert psutil.Process().nice() == _priority_value("below_normal")
    finally:
        psutil.Process().nice(before)


def test_manifest_open_waits_for_another_holder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real, calls = duckdb.connect, []

    def flaky(path: str) -> duckdb.DuckDBPyConnection:
        calls.append(path)
        if len(calls) < 3:
            message = "Cannot open file: used by another process"
            raise duckdb.IOException(message)
        return real(path)

    monkeypatch.setattr(runner.duckdb, "connect", flaky)
    monkeypatch.setattr(runner, "MANIFEST_RETRY_S", 0.0)
    runner.open_manifest(tmp_path / "m.duckdb", 5.0).close()
    assert len(calls) == 3
    calls.clear()
    with pytest.raises(duckdb.IOException):
        runner.open_manifest(tmp_path / "held.duckdb", 0.0)
