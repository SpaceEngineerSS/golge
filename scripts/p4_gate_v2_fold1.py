"""Gate version 2 on fold 1, development data: a check that the code does what the proposal says.

Usage: python scripts/p4_gate_v2_fold1.py objects|fits|report

Step 3 of docs/reports/p4-gate-v2-proposal.md. Fold 1 was used by gate
attempt 2 and is development data; this check is reported, not scored, and
logs no gate attempt (``golge.validation.gate.log_attempt`` is not called).
It reads fold 1's searched stars and the sealed attempt 2 outputs, which were
already opened by its report, and writes only to ``<gate>/v2_dev/fold1/``.
Fold 2 is not read.

- ``objects``: the object table with the stage-1 and version 2 columns
  (``golge.validation.gate_run.object_row``), and the fit jobs of the
  version 2 matches.
- ``fits``: each fit job whose matched TCE is the one attempt 2 fitted for
  the same object reuses that fit; the others are fitted (``fit_job``,
  unchanged). Not to be run during a search (memory).
- ``report``: ``gate_run.v2_result`` with fold 0 as the earlier fold, and
  the injected-duo result of ``golge gate-duo-injection --fold 1`` when the
  duo test needs it; written to ``report.json``.
"""

import json
import pickle
import shutil
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd

from golge import cli
from golge.campaign.runner import run_jobs
from golge.config import load_config
from golge.search.stitch import load_star
from golge.validation.gate_run import fit_job, object_row, v2_result

FOLD = 1
LABEL = "exploratory, validation incomplete; fold 1 is development data (reported, not scored)"


def out_dir() -> Path:
    """Return ``<gate>/v2_dev/fold1`` (created)."""
    path = cli._gate_root() / "v2_dev" / f"fold{FOLD}"  # noqa: SLF001
    path.mkdir(parents=True, exist_ok=True)
    return path


def objects() -> None:
    """Write the fold's object table and its version 2 fit jobs."""
    root = cli._gate_root()  # noqa: SLF001
    rows = cli._frozen_fold(FOLD)  # noqa: SLF001
    jobs, _ = cli._validation_jobs(root)  # noqa: SLF001
    search_cfg, cfg = load_config("search"), load_config("validation")
    priority = list(search_cfg["stitch"]["priority"])
    searched = root / "search" / "observed"
    found = []
    for obj in rows.to_dict("records"):
        tic = int(obj["tic_id"])
        lc = load_star(root / "lightcurves", tic, priority)
        path = searched / f"tic{tic}_tces.parquet"
        tces = pd.read_parquet(path) if path.is_file() else pd.DataFrame()
        summary = json.loads((searched / f"tic{tic}_summary.json").read_text(encoding="utf-8"))
        found.append(
            object_row({str(k): v for k, v in obj.items()}, lc, tces, summary, (search_cfg, cfg))
        )
    table = pd.DataFrame([r for r, _ in found])
    fit_jobs, no_ld = cli._gate_fit_jobs(out_dir(), found, jobs)  # noqa: SLF001
    table.to_parquet(out_dir() / "objects.parquet", index=False)
    (out_dir() / "fit_jobs.pkl").write_bytes(pickle.dumps(fit_jobs))
    print(f"{len(table)} objects, {len(fit_jobs)} fit jobs, {no_ld} without limb darkening")


def fits() -> None:
    """Reuse attempt 2's fit where the matched TCE is the same; fit the rest."""
    root = cli._gate_root()  # noqa: SLF001
    jobs = pickle.loads((out_dir() / "fit_jobs.pkl").read_bytes())  # noqa: S301 - written above
    seal = root / "sealed" / "fold1_attempt2"
    old = pickle.loads((seal / "fit_jobs.pkl").read_bytes())  # noqa: S301 - written by gate-evaluate
    old_by_index = {str(j["variant"]): j for j in old}
    todo = []
    reused = 0
    for job in jobs:
        earlier = old_by_index.get(str(job["variant"]))
        same = earlier is not None and str(earlier["tce"].get("tce_id")) == str(
            job["tce"].get("tce_id")
        )
        source = Path(str(earlier["fit_path"])) if earlier is not None else None
        if same and source is not None and source.is_file():
            Path(job["fit_path"]).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, job["fit_path"])
            reused += 1
        elif not Path(job["fit_path"]).is_file():
            todo.append(job)
    print(f"{reused} fits reused from attempt 2, {len(todo)} to fit", flush=True)
    if todo:
        outcomes = run_jobs(fit_job, todo, out_dir() / "manifest.duckdb", cli._workers())  # noqa: SLF001
        print({str(o["status"]) for o in outcomes})


def report() -> None:
    """Score fold 1 by the version 2 rules (reported, not scored) and write report.json."""
    root = cli._gate_root()  # noqa: SLF001
    rows = cli._frozen_fold(FOLD)  # noqa: SLF001
    table = pd.read_parquet(out_dir() / "objects.parquet")
    jobs = pickle.loads((out_dir() / "fit_jobs.pkl").read_bytes())  # noqa: S301 - written above
    cfg = load_config("validation")
    _, z_by_object = cli._gate_z(rows, jobs, list(cfg["gate"]["parameters"]))  # noqa: SLF001
    status = [
        (
            int(str(j["variant"]).split("-")[1]),
            str(json.loads(Path(j["fit_path"]).read_text(encoding="utf-8"))["status"]),
        )
        for j in jobs
    ]
    earlier = {int(t) for t in cli._frozen_fold(0)["tic_id"]}  # noqa: SLF001
    shared = [int(t) in earlier for t in rows["tic_id"]]
    path = root / f"gate_fold{FOLD}_injected_duos.json"
    injected = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
    result: dict[str, Any] = {
        "label": LABEL,
        "written_utc": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    try:
        result |= v2_result(table, z_by_object, status, shared, injected, cfg["gate"])
    except ValueError as error:
        result["stopped"] = str(error)
    result["counts"] = {
        "objects": len(table),
        "v2_expected_detectable": int(table["v2_expected_detectable"].sum()),
        "stage1_expected_detectable": int(table["expected_detectable"].sum()),
        "duo_cases": int(table["duo_case"].sum()),
        "v2_duo_cases_counted": int(table["v2_duo_counted"].sum()),
        "fit_jobs": len(jobs),
        "shared_hosts": int(sum(shared)),
    }
    (out_dir() / "report.json").write_text(
        json.dumps(result, indent=2, default=float), encoding="utf-8"
    )
    print(json.dumps(result, indent=2, default=float))


COMMANDS = {"objects": objects, "fits": fits, "report": report}

if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in COMMANDS:  # noqa: PLR2004 - one command
        raise SystemExit(__doc__)
    COMMANDS[sys.argv[1]]()
