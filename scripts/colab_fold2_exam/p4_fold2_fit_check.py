"""Do the fits give the same answer on the Colab machine as on the development machine?

Why a second test: ``p4_fold2_colab_test.py fits`` asked that each fold-1 fit stay within 0.2 sigma
of the stored one. 4 of 17 did not. That limit had been set without measuring how far a fit moves
when only the sampler's seed changes, and it was smaller than that. So the test could not tell a
wrong machine from the sampler's own scatter. This one measures both, on data that neither test nor
gate has used for this question.

Data: the 87 synthetic injections of the pilot fitter validation (scripts/p3_fit_validation.py, code
d61b6a4, setting "new"), fitted on the development machine on 2026-12-01. No fold 0, fold 1 or fold 2
object enters. Each is fitted here twice: with the configured seed (A) and with seed 1 (B). P is the
stored fit. Shifts are in units of P's sigma, for the three parameters the gate judges (T0, radius
ratio, T14): machine = (A - P) / sigma_P, seed = (B - A) / sigma_P.

Criterion, written before any of these fits was run here. The check passes if all five hold:
1. the inputs are the same: the same jobs, and for each the same injected truth and start, the same
   number of points, and noise values equal within 1e-6 (relative);
2. at most 2 of the 87 fits with the configured seed do not converge (development machine: 0);
3. no systematic shift: for each parameter the mean machine shift is within 0.05 sigma of zero;
4. no added scatter, over the three parameters together: sqrt(rms(machine)^2 - rms(seed)^2) is at
   most 0.1 sigma (an error that this machine makes with every seed), and rms(machine) is at most
   0.2 sigma (an error that changes with the seed). Errors of 0.1 and 0.2 sigma added to a fit
   widen its z by 0.5 % and 2 %;
5. the error bars are the same: the median of sigma_A / sigma_P is within 5 % of 1 for each parameter.

Consequence, fixed with it: if the check passes, the fold 2 fits run on Colab; if any part fails, they
run on the development machine. The check is run once, and no limit is changed after it.
The gate's own coverage counts for A and P are printed for information and decide nothing.

Usage (GOLGE_DATA_DIR = the test copy, with <pilot>/lightcurves and
<pilot>/stages/fit_validation_d61b6a4 added): python scripts/p4_fold2_fit_check.py
"""

import json
import os
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

STORED = "fit_validation_d61b6a4"
PARAMETERS = ("t0_btjd", "radius_ratio", "duration_days")
SEED_B, JOBS = 1, 87
MAX_NOT_CONVERGED, MAX_MEAN, MAX_ADDED, MAX_RMS, MAX_WIDTH, SAME = 2, 0.05, 0.1, 0.2, 0.05, 1e-6


def close(a, b) -> bool:
    """Return whether two JSON values agree (numbers within SAME)."""
    if isinstance(a, dict) and isinstance(b, dict):
        return set(a) == set(b) and all(close(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(close(x, y) for x, y in zip(a, b, strict=True))
    if isinstance(a, bool) or isinstance(b, bool) or isinstance(a, str) or a is None or b is None:
        return a == b
    a, b = float(a), float(b)
    return a == b or (np.isnan(a) and np.isnan(b)) or abs(a - b) <= SAME * max(abs(a), abs(b))


def judge(p: dict, a: dict, b: dict) -> bool:
    """Print and return the five parts for {label: fit record} of P, A and B."""
    results = {}
    different = [k for k in p if k not in a or not all(close(p[k][f], a[k][f]) for f in ("truth", "start", "n_points", "noise"))]
    results["1 same inputs"] = len(p) == JOBS and set(p) == set(a) == set(b) and not different
    print(f"jobs: stored {len(p)}, here {len(a)} and {len(b)}; with different inputs: {len(different)} {different[:5]}")
    lost = [k for k in a if a[k]["status"] != "fitted"]
    results["2 convergence"] = len(lost) <= MAX_NOT_CONVERGED
    print(f"not converged: P {sum(r['status'] != 'fitted' for r in p.values())}, A {len(lost)}, B {sum(r['status'] != 'fitted' for r in b.values())}")
    use = [k for k in p if all(s.get(k, {}).get("status") == "fitted" for s in (p, a, b))]
    machine, seed, means, widths = [], [], [], []
    for name in PARAMETERS:
        value = {n: np.array([float(s[k]["values"][name]) for k in use]) for n, s in (("p", p), ("a", a), ("b", b))}
        error = {n: np.array([float(s[k]["errors"][name]) for k in use]) for n, s in (("p", p), ("a", a))}
        m, d = (value["a"] - value["p"]) / error["p"], (value["b"] - value["a"]) / error["p"]
        machine.append(m), seed.append(d), means.append(m.mean()), widths.append(float(np.median(error["a"] / error["p"])))
        print(f"{name}: n {len(m)}, mean machine shift {m.mean():+.4f}, rms machine {np.sqrt((m**2).mean()):.4f}, rms seed {np.sqrt((d**2).mean()):.4f}, "
              f"largest {abs(m).max():.3f} and {abs(d).max():.3f}, median sigma ratio {widths[-1]:.4f}")
    rms_m, rms_s = (float(np.sqrt((np.concatenate(x) ** 2).mean())) for x in (machine, seed))
    added = float(np.sqrt(max(0.0, rms_m**2 - rms_s**2)))
    results["3 no systematic shift"] = all(abs(x) <= MAX_MEAN for x in means)
    results["4 no added scatter"] = added <= MAX_ADDED and rms_m <= MAX_RMS
    results["5 same error bars"] = all(abs(x - 1.0) <= MAX_WIDTH for x in widths)
    print(f"rms over the three parameters: machine {rms_m:.4f}, seed {rms_s:.4f}, added {added:.4f} sigma")
    for name, ok in results.items():
        print(f"{name}: {'passed' if ok else 'FAILED'}")
    passed = all(results.values())
    print("FIT CHECK " + ("PASSED" if passed else "FAILED"))
    return passed


def read(folder: Path, setting: str) -> dict:
    return {f.stem.rsplit("_", 1)[0]: json.loads(f.read_text(encoding="utf-8")) for f in sorted(folder.glob(f"tic*_{setting}.json"))}


def main() -> None:
    import p3_fit_validation as v
    import pandas as pd
    from multiprocessing import get_context

    from golge.campaign.store import campaign_dir
    from golge.config import load_config
    from golge.validation.gate import coverage

    pilot = campaign_dir("pilot")
    out = {n: pilot / "stages" / f"colab_fit_check_{n}" for n in ("a", "b")}
    todo = []
    for name, folder in out.items():
        folder.mkdir(parents=True, exist_ok=True)
        jobs = [j for j in v.build(folder, 40) if j["setting"] == "new"]
        todo += [{**j, "fit_cfg": {**j["fit_cfg"], "seed": SEED_B}} for j in jobs] if name == "b" else jobs
    print(f"{len(todo)} fits", flush=True)
    workers = int(os.environ.get("GOLGE_EXAM_WORKERS", os.cpu_count() or 1))
    with get_context("spawn").Pool(workers) as pool:
        for i, name in enumerate(pool.imap_unordered(v.run_one, todo), start=1):
            if i % 10 == 0 or i == len(todo):
                print(f"{i}/{len(todo)} {name}", flush=True)
    p, a, b = read(pilot / "stages" / STORED, "new"), read(out["a"], "new"), read(out["b"], "new")
    passed = judge(p, a, b)
    cfg = load_config("validation")["gate"]
    for what, records in (("development machine", p), ("Colab", a)):
        z = {}
        for r in records.values():
            if r["status"] == "fitted":
                for n, value in v._z(r).items():  # noqa: SLF001
                    z.setdefault(n, []).append(value)
        print(what, "(information)", {n: {k: c for k, c in coverage(pd.Series(x), cfg).items()} for n, x in z.items()})
    raise SystemExit(0 if passed else 1)


if __name__ == "__main__":
    main()
