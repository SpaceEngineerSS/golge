"""Gate version 2 on fold 2 on a Google Colab machine: the steps of p4_gate_v2_fold2.py.

Usage: python scripts/p4_gate_v2_fold2_colab.py STEP [golge options of the step]

The steps and the golge commands are those of ``p4_gate_v2_fold2.py``, run
unchanged. This driver changes operational limits only, which are outside
``src`` and ``configs`` and so outside the state hash of the attempt:

- workers: one per core (``GOLGE_EXAM_WORKERS``) instead of one, and one pool
  per step instead of one per fit or per 50 searches;
- order: the stars with the most sectors are searched first;
- waits: a MAST request that fails transiently is tried again after 5 to 60 s,
  not 30 to 1200 s, within the same 2 h budget.
- bases: only the CCD-sectors that a fold 2 star needs (``only_fold2``);
- product lists: those that p4_fold2_ahead.py already asked MAST for are read
  from disk (``GOLGE_EXAM_PRODUCTS``), the others are asked as before;
- fold hash: computed with the line ending of the machine that froze the folds
  (scripts/p4_fold_hash.py).

``search`` and every later step refuse to start until the amendment of
2026-12-28 is on the project's public main branch.
"""

import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import p4_fold2_ahead  # noqa: E402
import p4_fold_hash  # noqa: E402
import p4_gate_v2_fold2 as base  # noqa: E402

from golge import cli, net  # noqa: E402
from golge.campaign.runner import WorkerPlan, run_jobs  # noqa: E402
from golge.cotrend import sample  # noqa: E402
from golge.cotrend.stream_bases import key_name  # noqa: E402
from golge.data import cache, mast  # noqa: E402

WORKERS = int(os.environ.get("GOLGE_EXAM_WORKERS", os.cpu_count() or 1))
AFTER_AMENDMENT = {"search", "evaluate", "duos", "report"}
REPORT = "docs/reports/p4-gate-v2-proposal.md"
MARK = "Amendment, 2026-12-28"


def in_parallel(worker, jobs, manifest, workers, attempt_id=None):
    """Run ``run_jobs`` with one worker per core, the longest stars first."""
    del workers
    base.wait_for_memory()
    first = sorted(jobs, key=lambda j: -len(j.get("observed_sectors", [])))
    print(f"{len(jobs)} jobs, {WORKERS} workers", flush=True)
    return run_jobs(worker, first, manifest, WorkerPlan(WORKERS), attempt_id)


def needed_by_fold2(needs) -> set:
    """Return the CCD-sectors in which a star of the current selection (fold 2) is searched."""
    stars = {int(t) for t in cli._selected(cli._gate_root())["tic_id"]}  # noqa: SLF001
    return {k for k, tics in needs.items() if stars & {int(t) for t in tics}}


def only_fold2(build):
    """Restrict the build list of ``gate-bases`` to what fold 2 needs (proposal, section 9).

    The needs are counted over every star with light curves here, fold 0 and 1
    included, so the list also holds CCD-sectors of earlier addenda that were
    never decided and that no fold 2 star needs. Those have no star position in
    the current selection, and the command would stop at the first of them.
    """

    def wrapped(work, needs):
        chosen, min_stars = build(work, needs)
        kept = chosen & needed_by_fold2(needs)
        ready = os.environ.get("GOLGE_EXAM_READY")
        if ready:  # those that p4_fold2_ahead.py has prepared; the rest at the next call
            kept = {k for k in kept if (Path(ready) / key_name(k)).is_file()}
        return kept, min_stars

    return wrapped


def amended() -> bool:
    """Return whether origin/main carries the amendment."""
    repo = Path(__file__).resolve().parents[1]
    subprocess.run(["git", "fetch", "-q", "origin", "main"], cwd=repo, check=True)
    text = subprocess.run(
        ["git", "show", f"FETCH_HEAD:{REPORT}"], cwd=repo, check=True, capture_output=True
    ).stdout.decode("utf-8")
    return MARK in text


if __name__ == "__main__":
    step = sys.argv[1] if len(sys.argv) > 1 else ""
    if step in AFTER_AMENDMENT and not amended():
        raise SystemExit(f"refused: '{MARK}' is not in {REPORT} on origin/main yet")
    waits = net.Backoff(7200.0, 5.0, 60.0)
    for module in (cache, mast, sample):
        vars(module)["network_backoff"] = lambda: waits
    base.one_at_a_time = in_parallel
    if os.environ.get("GOLGE_EXAM_PRODUCTS"):
        vars(sample)["_products"] = p4_fold2_ahead.memo(vars(sample)["_products"])
    p4_fold_hash.install()
    vars(cli)["_bases_build"] = only_fold2(cli._bases_build)  # noqa: SLF001
    if step in base.GOLGE_STEPS:
        base.GOLGE_STEPS[step] = [*base.GOLGE_STEPS[step], *sys.argv[2:]]
    assert vars(cli)["run_jobs"] is run_jobs
    base.main()
