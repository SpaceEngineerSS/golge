"""Gate version 2 on fold 2, the one scored run: its steps, one job at a time.

Usage: python scripts/p4_gate_v2_fold2.py STEP

Steps, in order (docs/reports/p4-gate-v2-proposal.md, section 9):
keep, prepare, fetch, freeze-bases, bases, check-bases, search, evaluate,
report, and duos followed by report again when report says (exit 6) that
fewer than duo_min_cases real duo cases count.

Every step but ``keep`` is a ``golge`` command, or the bases script, run
unchanged. This driver adds only operational limits, which is why it stays
outside ``src`` and ``configs`` and leaves the state hash of the attempt as
committed: one worker process instead of runtime.toml's two, and a wait until
``MIN_FREE_GB`` is free before a step, before every fit and before every
``CHUNK`` searches. Rerunning a step after an interruption resumes it from
its saved outputs.

``keep`` copies the fold-1 files that the run overwrites to
``<gate>/stages/fold1_kept`` once; it reads nothing of fold 2.
"""

import shutil
import subprocess
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from golge import cli
from golge.campaign.lock import LOCK_NAME, lock_state, read_lock
from golge.campaign.runner import WorkerPlan, free_memory_gb, run_jobs

FOLD = 2
# The largest gate fit of fold 1 took 2.2 GiB, the largest search 1.2 GiB
# (<gate>/manifest_memory.jsonl).
MIN_FREE_GB = 3.0
WAIT_S = 60.0
CHUNK = 50
KEPT = (
    "selection.parquet",
    "search_status.parquet",
    "fetch_log.parquet",
    "tic_params.parquet",
    "tglc_bulk_urls.json",
    "tglc_target_lists.parquet",
    "gate_record.json",
)
GOLGE_STEPS = {
    "prepare": ["gate-prepare", "--fold", str(FOLD)],
    "fetch": ["gate-fetch"],
    "bases": ["gate-bases"],
    "search": ["gate-search"],
    "evaluate": ["gate-evaluate", "--fold", str(FOLD)],
    "duos": ["gate-duo-injection", "--fold", str(FOLD)],
    "report": ["gate-report", "--fold", str(FOLD)],
}
BASES_STEPS = {"freeze-bases": "--freeze", "check-bases": "--check"}


def wait_for_memory() -> None:
    """Return once ``MIN_FREE_GB`` is free; say so while waiting."""
    said = False
    while (free := free_memory_gb()) < MIN_FREE_GB:
        if not said:
            print(f"{datetime.now(UTC):%H:%M:%SZ} {free:.1f} GiB free: waiting", flush=True)
            said = True
        time.sleep(WAIT_S)


def one_at_a_time(
    worker: Callable[[Mapping[str, Any]], dict[str, Any]],
    jobs: Sequence[Mapping[str, Any]],
    manifest: Path,
    workers: int | WorkerPlan,
    attempt_id: str | None = None,
) -> list[dict[str, Any]]:
    """Run ``run_jobs`` with one worker in small parts, waiting for memory before each."""
    del workers
    size = 1 if jobs and str(jobs[0]["step"]) == "gate-fit" else CHUNK
    outcomes: list[dict[str, Any]] = []
    for start in range(0, len(jobs), size):
        wait_for_memory()
        part = jobs[start : start + size]
        outcomes += run_jobs(worker, part, manifest, WorkerPlan(1), attempt_id)
        print(f"{datetime.now(UTC):%H:%M:%SZ} {start + len(part)} of {len(jobs)}", flush=True)
    return outcomes


def clear_stale_locks() -> None:
    """Move the run lock of a dead process aside, as the fold-1 chain did."""
    for directory in (cli._gate_root(), cli._gate_bases_root()):  # noqa: SLF001
        record = read_lock(directory)
        if record is not None and lock_state(record) == "stale":
            aside = directory / "stages" / "stale_locks"
            aside.mkdir(parents=True, exist_ok=True)
            stamp = f"{datetime.now(UTC):%Y%m%dT%H%M%SZ}"
            (directory / LOCK_NAME).replace(aside / f"{LOCK_NAME}.{stamp}")
            print(f"stale lock moved aside: {directory}", flush=True)


def keep() -> None:
    """Copy the fold-1 inputs, record and search outputs aside, once."""
    root = cli._gate_root()  # noqa: SLF001
    target = root / "stages" / "fold1_kept"
    if target.is_dir():
        print(f"already kept: {target}")
        return
    partial = target.with_name(target.name + ".partial")
    partial.mkdir(parents=True)
    for name in KEPT:
        shutil.copy2(root / name, partial / name)
    shutil.copytree(root / "search", partial / "search")
    partial.replace(target)
    print(f"kept: {target}")


def main() -> None:
    """Run one step."""
    step = sys.argv[1] if len(sys.argv) > 1 else ""
    if step == "keep":
        keep()
    elif step in BASES_STEPS:
        script = Path(__file__).with_name("p3_gate_fold1_bases.py")
        command = [sys.executable, str(script), "--fold", str(FOLD), BASES_STEPS[step]]
        raise SystemExit(subprocess.run(command, check=False).returncode)  # noqa: S603 - own script
    elif step in GOLGE_STEPS:
        clear_stale_locks()
        wait_for_memory()
        vars(cli)["run_jobs"] = one_at_a_time
        sys.argv = ["golge", *GOLGE_STEPS[step]]
        cli.app()
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
