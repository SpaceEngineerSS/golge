"""Sealed gate outputs (operator decision 2026-11-23): no gate result is read before the report.

``gate-evaluate`` writes the per-object table, the fit jobs and the fits of an
attempt only into its sealed directory, ``<gate>/sealed/fold<F>_attempt<N>``,
and marks the directory complete when every fit job has ended (fitted, not
converged or failed). ``open_sealed`` is the only reader of those files, and
it refuses before the mark, so the report step (``gate-report``) is the only
command that sees a result, and only once the attempt is complete.

Supervision counts fit jobs with ``progress``, which reads the job manifest
(status per job), never a result table.
"""

import json
import pickle
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd

COMPLETE = "complete.json"


class SealedError(RuntimeError):
    """A sealed attempt was opened before it was complete."""


def sealed_dir(root: Path, fold: int, attempt: int) -> Path:
    """Return the sealed directory of one attempt on one fold."""
    return root / "sealed" / f"fold{fold}_attempt{attempt}"


def write_inputs(
    directory: Path, table: pd.DataFrame, fit_jobs: Sequence[Mapping[str, Any]]
) -> None:
    """Write the object table and the fit jobs (with their matched TCEs) into the seal."""
    directory.mkdir(parents=True, exist_ok=True)
    table.to_parquet(directory / "objects.parquet", index=False)
    (directory / "fit_jobs.pkl").write_bytes(pickle.dumps([dict(j) for j in fit_jobs]))


def mark_complete(directory: Path, outcomes: Sequence[Mapping[str, Any]], n_jobs: int) -> None:
    """Mark the attempt complete: every fit job has ended. Records job statuses only."""
    statuses = Counter(str(o["status"]) for o in outcomes)
    (directory / COMPLETE).write_text(
        json.dumps({"fit_jobs": n_jobs, "job_status": dict(statuses)}, indent=2),
        encoding="utf-8",
    )


def open_sealed(directory: Path) -> tuple[pd.DataFrame, list[dict[str, Any]]]:
    """Return the object table and fit jobs of a complete attempt; refuse before that."""
    if not (directory / COMPLETE).is_file():
        msg = f"{directory} is sealed until every fit job of the attempt has ended"
        raise SealedError(msg)
    table = pd.read_parquet(directory / "objects.parquet")
    jobs = pickle.loads((directory / "fit_jobs.pkl").read_bytes())  # noqa: S301 - written by us
    return table, list(jobs)


def progress(manifest: Path, step: str = "gate-fit") -> dict[str, int]:
    """Count one step's jobs by status from the job manifest (no result is read)."""
    if not manifest.is_file():
        return {}
    with duckdb.connect(str(manifest), read_only=True) as connection:
        rows = connection.execute(
            "SELECT status, count(*) FROM manifest WHERE step = ? GROUP BY status", [step]
        ).fetchall()
        latest = connection.execute(
            "SELECT a.jobs FROM run_attempts a JOIN runs r ON a.run_id = r.run_id "
            "WHERE r.step = ? ORDER BY a.started DESC LIMIT 1",
            [step],
        ).fetchone()
    out = {str(status): int(n) for status, n in rows}
    if latest is not None:
        out["jobs_in_latest_run"] = int(latest[0])
    return out
