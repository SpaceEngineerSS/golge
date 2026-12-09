"""Parallel, resumable execution of per-star jobs with a DuckDB manifest.

Workers run in a spawn-based process pool, so every worker is a top-level
function. The manifest records one row per (tic_id, step, variant) with its
status, timing, error and configuration hash; a job already done under the
same configuration hash is skipped, so an interrupted campaign resumes where
it stopped. Each job logs to its own file under ``logs/``.

A run ID names one logical run: a step under one configuration hash. The
first attempt creates it (table ``runs``); an attempt that resumes the same
step and hash reuses it, so outputs written before and after an interruption
carry the same run ID. Every attempt is recorded with its lock ID, process and
start time (table ``run_attempts``).

Workers run at the low priority and thread limit of ``runtime.toml
[process]`` (``golge.process.background``).

Worker count: ``worker_plan`` reads ``runtime.toml [campaign]``. The base
count is the day default. When night mode is enabled (only on the operator's
explicit request) and free memory at the start is at least its threshold,
the run starts with more workers and a memory floor; if free memory falls
below the floor during the run, no new jobs are submitted until
the running ones finish, and the run continues with the base worker count.
Running jobs are never killed.

Night mode may start with ``max_workers`` instead of ``workers`` when a
chain passes the measured peak memory of one worker (``WORKER_PEAK_ENV``, in
GiB) and ``max_workers`` times that peak plus the floor fits in the free
memory at the start. Each job's peak working set is appended to
``<manifest>_memory.jsonl`` so the next step can be given that number.
"""

import logging
import multiprocessing
import os
import time
import traceback
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import FIRST_COMPLETED, Future, ProcessPoolExecutor, wait
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NamedTuple

import duckdb
import psutil

from golge.campaign.lock import new_run_id
from golge.config import load_config
from golge.process import background

_LOG = logging.getLogger(__name__)
MEMORY_POLL_S = 30.0
GIB = 2**30
# Set to "1" by a chain the operator runs in night mode: enables night mode
# for that process only (configs/runtime.toml [campaign.night_mode]).
NIGHT_MODE_ENV = "GOLGE_NIGHT_MODE"
# Measured peak memory of one worker in GiB, set by a chain for a night-mode
# step (module docstring).
WORKER_PEAK_ENV = "GOLGE_WORKER_PEAK_GB"


CGROUP_ROOT = Path("/sys/fs/cgroup")
# A cgroup v1 limit at or above this is "no limit" (the kernel writes a
# number near 2**63 rounded to the page size).
NO_LIMIT_BYTES = 2**60


def _number(path: Path) -> int | None:
    try:
        text = path.read_text(encoding="ascii").strip()
    except OSError:
        return None
    return int(text) if text.isdigit() else None


def _inactive_file(path: Path) -> int:
    try:
        lines = path.read_text(encoding="ascii").splitlines()
    except OSError:
        return 0
    for line in lines:
        name, _, value = line.partition(" ")
        if name in {"inactive_file", "total_inactive_file"} and value.strip().isdigit():
            return int(value)
    return 0


def container_free_bytes(root: Path = CGROUP_ROOT) -> int | None:
    """Return the memory a container may still take, or None without a memory limit.

    In a container ``psutil.virtual_memory`` describes the node, not the
    container: a 15 GiB JupyterHub server on a 64 GiB node would be planned
    as if it had the node's memory and then be killed at its own limit. The
    limit and the use are read from the control group, version 2
    (``memory.max``, ``memory.current``) or version 1
    (``memory/memory.limit_in_bytes``, ``memory/memory.usage_in_bytes``).
    Page cache the kernel can drop (``inactive_file`` of ``memory.stat``) is
    not counted as use, as in the working-set figure of container runtimes.
    """
    for limit_path, used_path, stat_path in (
        (root / "memory.max", root / "memory.current", root / "memory.stat"),
        (
            root / "memory" / "memory.limit_in_bytes",
            root / "memory" / "memory.usage_in_bytes",
            root / "memory" / "memory.stat",
        ),
    ):
        limit, used = _number(limit_path), _number(used_path)
        if limit is None or used is None or limit >= NO_LIMIT_BYTES:
            continue
        return max(0, limit - max(0, used - _inactive_file(stat_path)))
    return None


def free_memory_gb() -> float:
    """Return the memory available to this process in GiB.

    The available physical memory, or what the container's memory limit
    leaves when that is less (``container_free_bytes``).
    """
    free = float(psutil.virtual_memory().available)
    inside = container_free_bytes()
    if inside is not None:
        free = min(free, float(inside))
    return free / GIB


class WorkerPlan(NamedTuple):
    """Workers to start with, and the (fallback workers, GiB) floor or None."""

    workers: int
    floor: tuple[int, float] | None = None


def worker_plan(cfg: Mapping[str, Any]) -> WorkerPlan:
    """Return the worker plan from ``runtime.toml [campaign]`` (module docstring)."""
    base = int(cfg["workers"])
    high = cfg.get("night_mode", {})
    enabled = bool(high.get("enabled", False)) or os.environ.get(NIGHT_MODE_ENV) == "1"
    if not high or not enabled:
        return WorkerPlan(base)
    free = free_memory_gb()
    if free < float(high["start_min_free_gb"]):
        _LOG.info("%.1f GiB free at start: %d workers", free, base)
        return WorkerPlan(base)
    workers = int(high["workers"])
    peak = os.environ.get(WORKER_PEAK_ENV)
    most = int(high.get("max_workers", workers))
    if peak and most > workers and most * float(peak) + float(high["floor_free_gb"]) <= free:
        workers = most
    _LOG.info(
        "%.1f GiB free at start: %d workers, %d below %.1f GiB",
        free,
        workers,
        base,
        float(high["floor_free_gb"]),
    )
    return WorkerPlan(workers, (base, float(high["floor_free_gb"])))


# Pause between attempts to open a manifest another process holds.
MANIFEST_RETRY_S = 0.5

_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS manifest ("
    "tic_id BIGINT, step VARCHAR, variant VARCHAR, status VARCHAR, started VARCHAR, "
    "finished VARCHAR, seconds DOUBLE, error VARCHAR, config_hash VARCHAR)"
)


_RUNS = (
    "CREATE TABLE IF NOT EXISTS runs ("
    "run_id VARCHAR, step VARCHAR, config_hash VARCHAR, created VARCHAR)"
)
_ATTEMPTS = (
    "CREATE TABLE IF NOT EXISTS run_attempts ("
    "run_id VARCHAR, attempt_id VARCHAR, pid BIGINT, started VARCHAR, jobs BIGINT, pending BIGINT)"
)


def open_manifest(path: Path, wait_s: float) -> duckdb.DuckDBPyConnection:
    """Open the manifest, waiting while another process holds the file.

    On Windows a second process that has the file open (a progress count, a
    report) makes the open fail; the runner then waits up to ``wait_s``
    instead of ending the run with finished jobs unrecorded.
    """
    deadline = time.monotonic() + wait_s
    while True:
        try:
            return duckdb.connect(str(path))
        except duckdb.IOException:
            if time.monotonic() >= deadline:
                raise
            time.sleep(MANIFEST_RETRY_S)


def _connect(path: Path) -> duckdb.DuckDBPyConnection:
    wait_s = float(load_config("runtime")["campaign"]["manifest_open_wait_s"])
    connection = open_manifest(path, wait_s)
    connection.execute(_SCHEMA)
    connection.execute(_RUNS)
    connection.execute(_ATTEMPTS)
    return connection


def logical_run(path: Path, step: str, config_hash: str, attempt_id: str) -> str:
    """Return the run ID of (step, configuration hash), creating it on the first attempt.

    ``attempt_id`` (the lock's run ID) names the new run when none exists.
    """
    with _connect(path) as connection:
        row = connection.execute(
            "SELECT run_id FROM runs WHERE step = ? AND config_hash = ? ORDER BY created LIMIT 1",
            [step, config_hash],
        ).fetchone()
        if row is not None:
            return str(row[0])
        created = datetime.now(UTC).isoformat(timespec="seconds")
        connection.execute(
            "INSERT INTO runs VALUES (?, ?, ?, ?)", [attempt_id, step, config_hash, created]
        )
    return attempt_id


def _record_attempt(path: Path, run_id: str, attempt_id: str, counts: tuple[int, int]) -> None:
    with _connect(path) as connection:
        connection.execute(
            "INSERT INTO run_attempts VALUES (?, ?, ?, ?, ?, ?)",
            [
                run_id,
                attempt_id,
                os.getpid(),
                datetime.now(UTC).isoformat(timespec="seconds"),
                counts[0],
                counts[1],
            ],
        )


def done_jobs(path: Path, step: str, config_hash: str) -> set[tuple[int, str]]:
    """Return (tic_id, variant) pairs already completed under a configuration hash."""
    with _connect(path) as connection:
        rows = connection.execute(
            "SELECT tic_id, variant FROM manifest "
            "WHERE step = ? AND status = 'done' AND config_hash = ?",
            [step, config_hash],
        ).fetchall()
    return {(int(tic), str(variant)) for tic, variant in rows}


def _record(path: Path, row: Mapping[str, Any]) -> None:
    with _connect(path) as connection:
        connection.execute(
            "DELETE FROM manifest WHERE tic_id = ? AND step = ? AND variant = ?",
            [row["tic_id"], row["step"], row["variant"]],
        )
        connection.execute(
            "INSERT INTO manifest VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                row["tic_id"],
                row["step"],
                row["variant"],
                row["status"],
                row["started"],
                row["finished"],
                row["seconds"],
                row["error"],
                row["config_hash"],
            ],
        )


def peak_memory_gb() -> float:
    """Return the peak memory of this process so far in GiB (peak working set on Windows)."""
    info = psutil.Process().memory_info()
    return float(getattr(info, "peak_wset", info.rss)) / GIB


def _record_memory(manifest: Path, outcome: Mapping[str, Any]) -> None:
    import json  # noqa: PLC0415

    line = {k: outcome[k] for k in ("tic_id", "step", "variant", "peak_gb", "finished")}
    with manifest.with_name(f"{manifest.stem}_memory.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(line) + "\n")


def run_logged(
    worker: Callable[[Mapping[str, Any]], dict[str, Any]], job: Mapping[str, Any]
) -> dict[str, Any]:
    """Run one job with a per-target log file; return its outcome, never raise."""
    log_path = Path(job["log_dir"]) / f"tic{job['tic_id']}_{job['step']}_{job['variant']}.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(log_path, mode="w", encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    started = datetime.now(UTC).isoformat(timespec="seconds")
    clock = time.perf_counter()
    try:
        summary = worker(job)
    except Exception:
        error = traceback.format_exc()
        logging.getLogger(__name__).exception("job failed")
        status, summary = "failed", {}
    else:
        status, error = "done", ""
    finally:
        root.removeHandler(handler)
        handler.close()
    return {
        "peak_gb": peak_memory_gb(),
        "tic_id": int(job["tic_id"]),
        "step": str(job["step"]),
        "variant": str(job["variant"]),
        "status": status,
        "started": started,
        "finished": datetime.now(UTC).isoformat(timespec="seconds"),
        "seconds": time.perf_counter() - clock,
        "error": error,
        "config_hash": str(job["config_hash"]),
        "summary": summary,
    }


def run_jobs(
    worker: Callable[[Mapping[str, Any]], dict[str, Any]],
    jobs: Sequence[Mapping[str, Any]],
    manifest: Path,
    workers: int | WorkerPlan,
    attempt_id: str | None = None,
) -> list[dict[str, Any]]:
    """Run jobs in a spawn process pool, skipping those already done; return outcomes.

    Every job needs ``tic_id``, ``step``, ``variant``, ``config_hash`` and
    ``log_dir``, and all jobs must share step and hash. Each job is given the
    logical ``run_id`` (see the module docstring); ``attempt_id`` is the lock's
    run ID and defaults to a new one. A ``WorkerPlan`` floor lowers the worker
    count when free memory falls below it (module docstring).
    Outcomes are written to the manifest as each job finishes.
    """
    if not jobs:
        return []
    step, digest = str(jobs[0]["step"]), str(jobs[0]["config_hash"])
    mixed = {(str(j["step"]), str(j["config_hash"])) for j in jobs}
    if len(mixed) > 1:
        msg = f"jobs of one run must share step and configuration hash, got {sorted(mixed)}"
        raise ValueError(msg)
    attempt = attempt_id or new_run_id()
    run_id = logical_run(manifest, step, digest, attempt)
    skip = done_jobs(manifest, step, digest)
    pending = [
        {**j, "run_id": run_id} for j in jobs if (int(j["tic_id"]), str(j["variant"])) not in skip
    ]
    _record_attempt(manifest, run_id, attempt, (len(jobs), len(pending)))
    _LOG.info(
        "%d jobs, %d already done, %d to run", len(jobs), len(jobs) - len(pending), len(pending)
    )
    plan = workers if isinstance(workers, WorkerPlan) else WorkerPlan(int(workers))
    return _run_pending(worker, deque(pending), manifest, plan)


def _run_pending(
    worker: Callable[[Mapping[str, Any]], dict[str, Any]],
    queue: deque[dict[str, Any]],
    manifest: Path,
    plan: WorkerPlan,
) -> list[dict[str, Any]]:
    """Run queued jobs in a pool of ``plan.workers``, falling back below the floor."""
    outcomes: list[dict[str, Any]] = []
    context = multiprocessing.get_context("spawn")
    limit, memory_floor = plan
    while queue:
        dropped = False
        with ProcessPoolExecutor(
            max_workers=limit,
            mp_context=context,
            initializer=background,
            initargs=(dict(load_config("runtime")["process"]),),
        ) as pool:
            running: set[Future[dict[str, Any]]] = set()
            while queue or running:
                while queue and not dropped and len(running) < limit:
                    running.add(pool.submit(run_logged, worker, queue.popleft()))
                if not running:
                    break
                done, running = wait(running, timeout=MEMORY_POLL_S, return_when=FIRST_COMPLETED)
                for future in done:
                    outcome = future.result()
                    _record(manifest, outcome)
                    _record_memory(manifest, outcome)
                    outcomes.append(outcome)
                if memory_floor and not dropped and limit > memory_floor[0]:
                    free = free_memory_gb()
                    if free < memory_floor[1]:
                        _LOG.warning(
                            "%.1f GiB free, below %.1f: finishing %d running jobs, then %d workers",
                            free,
                            memory_floor[1],
                            len(running),
                            memory_floor[0],
                        )
                        dropped = True
        if dropped and memory_floor:
            limit = memory_floor[0]
    return outcomes
