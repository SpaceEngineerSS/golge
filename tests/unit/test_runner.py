import multiprocessing
import sys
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


def _lowered(queue: "multiprocessing.Queue[tuple[bool, int, int]]") -> None:
    import psutil  # noqa: PLC0415

    from golge.process import _priority_value, background, is_background  # noqa: PLC0415

    cfg = {"priority": "below_normal", "io_priority": "low", "blas_threads": 1}
    background(cfg)
    queue.put((is_background(cfg), int(psutil.Process().nice()), _priority_value("below_normal")))


def test_background_lowers_and_reports_this_process() -> None:
    # In a child process: outside Windows a process without privileges cannot
    # raise its priority again, so the test must not lower its own (on a
    # JupyterHub the restore failed with psutil.AccessDenied, 2026-12-09).
    context = multiprocessing.get_context("spawn")
    queue = context.Queue()
    child = context.Process(target=_lowered, args=(queue,))
    child.start()
    reported, nice, wanted = queue.get(timeout=120)
    child.join(timeout=60)
    assert reported
    # Outside Windows a process already lower than wanted is left alone
    # (lower_priority; on GitHub's Linux runner the child reported nice 19).
    if sys.platform == "win32":
        assert nice == wanted
    else:
        assert nice >= wanted


def test_priority_is_left_alone_when_the_process_is_already_lower(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import psutil  # noqa: PLC0415

    from golge import process  # noqa: PLC0415

    class Reniced:
        """A process at nice 19 that may not raise its priority (synthetic)."""

        def __init__(self) -> None:
            self.calls: list[int] = []

        def nice(self, value: int | None = None) -> int:
            if value is None:
                return 19
            self.calls.append(value)
            raise psutil.AccessDenied

    # As outside Windows: no priority classes, nice values.
    for name in process.WINDOWS_CLASSES.values():
        monkeypatch.delattr(psutil, name, raising=False)
    fake = Reniced()
    assert process.lower_priority(fake, "below_normal")  # type: ignore[arg-type]
    assert fake.calls == []


def test_a_refused_priority_change_is_reported_and_not_fatal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import psutil  # noqa: PLC0415

    from golge import process  # noqa: PLC0415

    class Refused:
        """A process at nice 0 on a host that forbids any change (synthetic)."""

        def nice(self, value: int | None = None) -> int:
            if value is None:
                return 0
            raise psutil.AccessDenied

    for name in process.WINDOWS_CLASSES.values():
        monkeypatch.delattr(psutil, name, raising=False)
    assert not process.lower_priority(Refused(), "idle")  # type: ignore[arg-type]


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


def _cgroup(root: Path, files: Mapping[str, str]) -> Path:
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="ascii")
    return root


def test_container_memory_limit_version_2(tmp_path: Path) -> None:
    gib = 2**30
    root = _cgroup(
        tmp_path,
        {
            "memory.max": f"{15 * gib}\n",
            "memory.current": f"{6 * gib}\n",
            "memory.stat": f"anon 1\ninactive_file {2 * gib}\nactive_file 5\n",
        },
    )
    # 15 GiB allowed, 6 in use of which 2 are droppable page cache: 11 left.
    assert runner.container_free_bytes(root) == 11 * gib


def test_container_memory_limit_version_1_and_no_limit(tmp_path: Path) -> None:
    gib = 2**30
    one = _cgroup(
        tmp_path / "v1",
        {
            "memory/memory.limit_in_bytes": f"{8 * gib}\n",
            "memory/memory.usage_in_bytes": f"{3 * gib}\n",
        },
    )
    assert runner.container_free_bytes(one) == 5 * gib
    unlimited = _cgroup(
        tmp_path / "none", {"memory.max": "max\n", "memory.current": f"{3 * gib}\n"}
    )
    assert runner.container_free_bytes(unlimited) is None
    huge = _cgroup(
        tmp_path / "huge",
        {
            "memory/memory.limit_in_bytes": "9223372036854771712\n",
            "memory/memory.usage_in_bytes": "1\n",
        },
    )
    assert runner.container_free_bytes(huge) is None
    assert runner.container_free_bytes(tmp_path / "absent") is None


def test_free_memory_is_the_smaller_of_the_host_and_the_container(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import psutil  # noqa: PLC0415

    class Host:
        available = 60 * 2**30

    monkeypatch.setattr(psutil, "virtual_memory", Host)
    monkeypatch.setattr(runner, "container_free_bytes", lambda: 11 * 2**30)
    assert runner.free_memory_gb() == pytest.approx(11.0)
    monkeypatch.setattr(runner, "container_free_bytes", lambda: None)
    assert runner.free_memory_gb() == pytest.approx(60.0)
