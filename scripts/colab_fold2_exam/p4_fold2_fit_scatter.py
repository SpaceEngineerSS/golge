"""How much the fold-1 fits move with the sampler's seed alone, on one machine.

Written after ``p4_fold2_colab_test.py fits`` failed its limits (4 of 17 fits,
2026-12-28), to tell whether the machine or the sampler's own scatter moved
them. Repeats the same 17 fits on this machine with two other seeds and
compares three kinds of pairs with the same measure (shift of each parameter's
value in units of the first fit's sigma): machine (same seed, development
machine and this one), and seed (this machine, two seeds). The limits and the
verdict of that test stay as they are. Development data only (fold 1).

Usage (GOLGE_DATA_DIR = the test copy): python scripts/p4_fold2_fit_scatter.py
"""
import json, os, pickle, sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import p4_gate_v2_fold1 as fold1  # noqa: E402
from p4_fold2_colab_test import numbers  # noqa: E402

from golge import cli  # noqa: E402
from golge.campaign.runner import WorkerPlan, run_jobs  # noqa: E402
from golge.validation.gate_run import fit_job  # noqa: E402

SEEDS = (1, 2)


def read(folder, name):
    return numbers(json.loads((folder / name).read_text(encoding="utf-8")))


def shifts(a, b):
    return {n: abs(b[n][0] - m) / s for n, (m, s) in a.items() if s > 0 and n in b}


def main():
    root = cli._gate_root()  # noqa: SLF001
    base = root / "v2_dev"
    here = base / "fold1_colab"
    jobs = pickle.loads((fold1.out_dir() / "fit_jobs.pkl").read_bytes())  # noqa: S301
    todo, folders = [], []
    for seed in SEEDS:
        folder = base / f"fold1_seed{seed}"
        folder.mkdir(parents=True, exist_ok=True)
        folders.append(folder)
        todo += [{**j, "fit_cfg": {**j["fit_cfg"], "seed": seed}, "fit_path": str(folder / Path(j["fit_path"]).name)} for j in jobs]
    for folder in folders:
        part = [j for j in todo if Path(j["fit_path"]).parent == folder]
        run_jobs(fit_job, part, folder / "manifest.duckdb", WorkerPlan(os.cpu_count() or 1))
    names = [Path(j["fit_path"]).name for j in jobs]
    pc = base / "fold1" / "fits"
    pairs = {"machine, seed as configured": [(pc, here)], "seed, this machine": [(here, folders[0]), (here, folders[1]), (folders[0], folders[1])],
             "machine and seed": [(pc, folders[0]), (pc, folders[1])]}
    for what, group in pairs.items():
        each, worst = [], []
        for a, b in group:
            for name in names:
                found = shifts(read(a, name), read(b, name))
                each += list(found.values())
                worst += [max(found.values())] if found else []
        each, worst = np.array(each), np.array(worst)
        print(f"{what}: {len(worst)} fit pairs, {len(each)} parameters; rms shift {np.sqrt((each**2).mean()):.3f} sigma, "
              f"median {np.median(each):.3f}, largest {each.max():.3f}; fits with a shift over 0.2: {int((worst > 0.2).sum())} ({(worst > 0.2).mean():.0%})")
    for name in names:
        rows = [shifts(read(a, name), read(b, name)) for a, b in [(pc, here), (here, folders[0]), (here, folders[1])]]
        print(name, *(f"{max(r.values(), default=float('nan')):.3f}" for r in rows))


if __name__ == "__main__":
    main()
