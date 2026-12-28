"""The Colab machine against the development machine, on development data (fold 1), before fold 2 is searched.

Usage (GOLGE_DATA_DIR = a copy of the data made for this test only):
  python scripts/p4_fold2_colab_test.py fits

Refits the fit jobs of the fold-1 check (scripts/p4_gate_v2_fold1.py, v2_dev)
and compares them with the stored fits. The limits were fixed before the
first run: the same status, every parameter's median within 0.2 of the stored
sigma, and sigma within 20 %. The search is compared by
scripts/p3_platform_equivalence.py, with the limits of configs/equivalence.toml.
"""
import json, os, pickle, shutil, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import p4_fold_hash  # noqa: E402
import p4_gate_v2_fold1 as fold1  # noqa: E402

import pandas as pd  # noqa: E402

from golge import cli  # noqa: E402
from golge.campaign.runner import WorkerPlan, run_jobs  # noqa: E402
from golge.validation.gate_run import fit_job  # noqa: E402

SHIFT, WIDTH = 0.2, 0.2


def numbers(fit):
    """Return {parameter: (value, error)} of a stored fit."""
    values, errors = fit.get("values") or {}, fit.get("errors") or {}
    return {n: (float(v), float(errors[n])) for n, v in values.items() if n in errors}


def fits():
    root = cli._gate_root()  # noqa: SLF001
    kept = root / "stages" / "fold1_kept"
    for item in kept.iterdir():  # fold 1's own selection and search, in this copy only
        if item.is_dir():
            shutil.copytree(item, root / item.name, dirs_exist_ok=True)
        elif item.name != "gate_record.json":
            shutil.copy2(item, root / item.name)
    stored = root / "v2_dev" / "fold1" / "fits"
    first = root.parents[2] / "data" / "campaigns" / "gate" / "v2_dev" / "fold1" / "objects.parquet"
    before = pd.read_parquet(first)  # the development machine's table
    fold1.objects()
    after = pd.read_parquet(root / "v2_dev" / "fold1" / "objects.parquet")
    # "product" is max(set(...)) over the products of the covered epochs: with a tie it
    # follows Python's per-process string hash, on every machine. It sets "threshold" and
    # the stage-1 "expected_detectable"; no version 2 column reads any of the three.
    label = ["product", "threshold", "expected_detectable"]
    print("rows whose stage-1 label differs (ties):", int((before["product"].astype(str) != after["product"].astype(str)).sum()))
    pd.testing.assert_frame_equal(before.drop(columns=label), after.drop(columns=label), rtol=1e-6, atol=1e-9)
    print(f"object table: {len(after)} rows, {len(after.columns) - 3} other columns, equal within 1e-6")
    jobs = pickle.loads((fold1.out_dir() / "fit_jobs.pkl").read_bytes())
    new = root / "v2_dev" / "fold1_colab"
    new.mkdir(parents=True, exist_ok=True)
    todo = [{**j, "fit_path": str(new / Path(j["fit_path"]).name)} for j in jobs]
    run_jobs(fit_job, todo, new / "manifest.duckdb", WorkerPlan(os.cpu_count() or 1))
    bad = compared = 0
    for job in todo:
        name = Path(job["fit_path"]).name
        old = json.loads((stored / name).read_text(encoding="utf-8"))
        now = json.loads((new / name).read_text(encoding="utf-8"))
        a, b = numbers(old), numbers(now)
        worst = max((abs(b[n][0] - m) / s for n, (m, s) in a.items() if s > 0 and n in b), default=float("nan"))
        width = max((abs(b[n][1] / s - 1.0) for n, (_, s) in a.items() if s > 0 and n in b), default=float("nan"))
        ok = old["status"] == now["status"] and set(a) == set(b) and (not a or (worst <= SHIFT and width <= WIDTH))
        compared += len(a)
        bad += not ok
        print(f"{name}: {old['status']}/{now['status']}, {len(a)} parameters, largest shift {worst:.3f} sigma, sigma changed by at most {width:.1%}: {'ok' if ok else 'DIFFERS'}")
    if not compared:
        raise SystemExit("no parameter was compared")
    print(f"FITS TEST {'PASSED' if not bad else 'FAILED'}: {len(todo)} fits, {bad} differ")
    raise SystemExit(1 if bad else 0)


if __name__ == "__main__":
    if sys.argv[1:] != ["fits"]:
        raise SystemExit(__doc__)
    p4_fold_hash.install()
    fits()
