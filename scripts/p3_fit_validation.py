"""Gate fitter validation on pilot injections (path B, 2026-12-01); every signal labelled synthetic.

Usage: python scripts/p3_fit_validation.py <out_dir> [--workers N] [--settings old,new]

The question it answers: does the fitter change keep the z-coverage of the
fitted parameters, against the fitter as it was? No gate object enters: the
signals are injected into the pilot stars' light curves, with known truth.

- old: uniform sampling, mid-time at the start's epoch, T14 prior factor 2,
  data within +-2 T14 of each event, the reported errors;
- new: ``configs/validation.toml [fit]`` as committed (slice sampling,
  reference epoch, T14 prior factor 4, data within +-4 T14, the budget,
  measured errors with the red-noise factor).

The old setting's fits need not be repeated when the new setting changes:
their files from an earlier run of the same injections can be copied into
<out_dir> (a job whose file exists is skipped), and ``--settings new`` fits
the rest. The summary then compares the two as before.

Per pilot star (the first --stars by TIC ID, default 40) with limb-darkening
coefficients: one periodic, one duo and one single injection, each on the
data. Of the star's ``golge.validation.injection`` draws ([injection]
ranges, seed [injection] seed + TIC), the first periodic one with at least
three covered epochs, the first duo of ``draw_duos`` (two covered epochs in
different seasons) and the first covered single event are taken; a star
without one gets none of that mode. Each is fitted by
``golge.validation.gate_run.fit_job`` (the gate's data window, priors and
likelihood) once per setting.

The start values stand in for a search's (synthetic, seeded per job):
- mid-times: truth + U(-0.25, 0.25) x T14 (the prior is +-0.5 T14);
- T14: truth x exp(U(-0.3, 0.3));
- depth: k^2 x (1 + N(0, 0.2)), at least 0.1 k^2;
- period: truth + N(0, s), with the start's period_err 3 s and
  s = 0.25 T14 / (number of epochs in the data), so the 5-sigma prior holds
  the truth.

Acceptance criterion (written before the run):
1. per parameter, on the jobs both settings fitted, the new setting passes
   every coverage test the old one passes (|z| < 1 and |z| < 2 binomial
   tests and the bias, ``golge.validation.gate.coverage`` with [gate]);
2. per parameter, the new setting passes them on all the jobs it fitted;
3. at most [gate] max_not_converged_fraction of the new setting's jobs with
   data do not converge (so its run times stay inside the budget).
``summary.json`` holds ``accepted`` and each part.

Outputs in <out_dir>: one JSON per job and setting (fit_job's, with run
time), and ``summary.json``. The mid-time is compared at the injected epoch
nearest the fitted one.
"""

import argparse
import ctypes
import json
import os
import sys
import time
import zlib
from multiprocessing import Pool
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

NO_DATA = "no data around the events"
SETTINGS = {
    # The fitter as it was; its wall limit is shorter, as many old-setting
    # fits of long periodic signals do not end (they count as not converged).
    "old": {
        "sample": "auto",
        "reference_epoch": False,
        "t14_prior_factor": 2.0,
        "baseline_durations": 1.0,  # with the factor 2: the +-2 T14 window of the first fits
        "noise": "reported",
        "wall_seconds": 900,
    },
    "new": {},  # configs/validation.toml [fit] as committed
}


# A periodic injection needs this many covered epochs (what a periodic search needs).
PERIODIC_EPOCHS = 3


def _idle() -> None:
    for key in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
        os.environ[key] = "1"
    if sys.platform == "win32":
        kernel = ctypes.windll.kernel32
        kernel.SetPriorityClass(kernel.GetCurrentProcess(), 0x40)


def _start(
    inj: dict[str, Any], span: tuple[float, float], rng: np.random.Generator
) -> dict[str, Any]:
    """Return a synthetic search start for one injection (see the module docstring)."""
    t14, k = float(inj["duration_days"]), float(inj["radius_ratio"])
    epochs = [float(e) for e in (inj.get("data_epochs") or inj["epochs"])]
    tce: dict[str, Any] = {
        "kind": inj["mode"],
        "tce_id": "synthetic",
        "t0_btjd": epochs[0] + rng.uniform(-0.25, 0.25) * t14,
        "duration_days": t14 * float(np.exp(rng.uniform(-0.3, 0.3))),
        "depth": k**2 * max(0.1, 1.0 + rng.normal(0.0, 0.2)),
    }
    if inj["mode"] == "periodic":
        n = max(1.0, (span[1] - span[0]) / float(inj["period_days"]))
        s = 0.25 * t14 / n
        tce["period_days"] = float(inj["period_days"]) + rng.normal(0.0, s)
        tce["period_err_days"] = 3.0 * s
    if inj["mode"] == "duo":
        tce["t0_2_btjd"] = epochs[1] + rng.uniform(-0.25, 0.25) * t14
    return tce


def build(out: Path, n_stars: int) -> list[dict[str, Any]]:
    """Return the validation fit jobs (one per injection and setting)."""
    from golge.campaign.store import campaign_dir  # noqa: PLC0415
    from golge.catalog import claret  # noqa: PLC0415
    from golge.cli import _search_jobs, _star_coverage  # noqa: PLC0415
    from golge.config import load_config  # noqa: PLC0415
    from golge.search.pipeline import _t14_max, stellar_parameters  # noqa: PLC0415
    from golge.validation.injection import (  # noqa: PLC0415
        Star,
        covered_epochs,
        draw_duos,
        draw_grid,
        min_gap_days,
        single_runs,
        to_payload,
    )
    from golge.validation.limb_darkening import (  # noqa: PLC0415
        ClaretModel,
        GridModel,
        LimbDarkeningError,
        fit_prior,
        star_parameters,
    )

    validation, detrend_cfg = load_config("validation"), load_config("detrend")
    cfg = {**validation["injection"], "single_runs_per_star": 1}
    need = float(cfg["duo_epoch_coverage"])
    cfgs = (load_config("search"), detrend_cfg)
    ld_cfg = validation["limb_darkening"]
    model = ClaretModel(
        GridModel(claret.load(ld_cfg)), GridModel(claret.load_phoenix(ld_cfg)), ld_cfg
    )
    root = campaign_dir("pilot")
    jobs = []
    bases: list[dict[str, Any]] = sorted(
        (dict(j) for j in _search_jobs(root, ["observed"])), key=lambda j: int(j["tic_id"])
    )
    for base in bases[:n_stars]:
        tic = int(base["tic_id"])
        try:
            coefficients = model.coefficients(star_parameters(base["stellar"], ld_cfg))
        except LimbDarkeningError:
            continue
        stellar = stellar_parameters(base["stellar"], detrend_cfg["fallback"])
        radius_cm = float(stellar["radius_rsun"]) * 6.957e10
        density = float(stellar["mass_msun"]) * 1.98847e33 / (4.0 / 3.0 * np.pi * radius_cm**3)
        time_btjd = pd.read_parquet(
            root / "lightcurves" / f"tic{tic}_points.parquet", columns=["time_btjd"]
        )["time_btjd"].to_numpy(dtype=float)
        cover = _star_coverage(base, cfgs).coverage
        star = Star(tic, time_btjd, density, (coefficients.u1, coefficients.u2), cover)
        rng = np.random.default_rng(int(cfg["seed"]) + tic)
        gap = min_gap_days(cfg, detrend_cfg, _t14_max(stellar, detrend_cfg["window"]))
        grid = [g for g in draw_grid(star, cfg, rng) if g.mode == "periodic"]
        singles = [i for run in single_runs(star, cfg, gap, rng) for i in run]
        duos = draw_duos(star, {**cfg, "duo_per_star": 1}, np.random.default_rng([tic, 2]))
        periodic = [g for g in grid if len(covered_epochs(g, cover, need)) >= PERIODIC_EPOCHS]
        lone = [i for i in singles if covered_epochs(i, cover, need)]
        injections = periodic[:1] + duos[:1] + lone[:1]
        span = (float(time_btjd.min()), float(time_btjd.max()))
        for inj in injections:
            payload = to_payload(inj)
            label = f"tic{tic}-{inj.mode}"
            tce = _start(payload, span, np.random.default_rng(zlib.crc32(label.encode())))
            for name, override in SETTINGS.items():
                jobs.append(
                    {
                        **base,
                        "label": label,
                        "setting": name,
                        "injections": [payload],
                        "synthetic": True,
                        "tce": tce,
                        "ld_prior": fit_prior(coefficients, ld_cfg),
                        "fit_cfg": {**validation["fit"], **override},
                        "fit_path": str(out / f"{label}_{name}.json"),
                    }
                )
    return jobs


def run_one(job: dict[str, Any]) -> str:
    """Fit one job unless its output exists; add the run time to fit_job's JSON."""
    _idle()
    from golge.validation.gate_run import fit_job  # noqa: PLC0415

    path = Path(job["fit_path"])
    if path.is_file():
        return path.name
    began = time.monotonic()
    fit_job(job)
    record = json.loads(path.read_text(encoding="utf-8"))
    record.update(
        seconds=round(time.monotonic() - began, 1), truth=job["injections"][0], start=job["tce"]
    )
    path.write_text(json.dumps(record, indent=2, default=float), encoding="utf-8")
    return path.name


def _z(record: dict[str, Any]) -> dict[str, float]:
    """Return z = (median - truth) / sd per fitted parameter."""
    truth, values, errors = record["truth"], record["values"], record["errors"]
    epochs = np.asarray(truth["epochs"], dtype=float)
    t0 = float(values["t0_btjd"])
    if truth["mode"] == "periodic":
        n = np.round((t0 - epochs[0]) / float(truth["period_days"]))
        nearest = epochs[0] + n * float(truth["period_days"])
    else:
        nearest = float(epochs[np.argmin(np.abs(epochs - t0))])
    pairs = {
        "t0_btjd": nearest,
        "radius_ratio": float(truth["radius_ratio"]),
        "duration_days": float(truth["duration_days"]),
    }
    if "period_days" in values:
        pairs["period_days"] = float(truth["period_days"])
    return {
        p: (float(values[p]) - v) / float(errors[p])
        for p, v in pairs.items()
        if float(errors[p]) > 0
    }


def summarize(out: Path) -> dict[str, Any]:
    """Return convergence, run times and z-coverage per setting."""
    from golge.config import load_config  # noqa: PLC0415
    from golge.validation.gate import coverage  # noqa: PLC0415

    gate_cfg = load_config("validation")["gate"]
    records: dict[str, dict[str, dict[str, Any]]] = {name: {} for name in SETTINGS}
    for path in sorted(out.glob("tic*_*.json")):
        label, name = path.stem.rsplit("_", 1)
        records[name][label] = json.loads(path.read_text(encoding="utf-8"))
    fitted = {
        n: {lbl for lbl, r in rs.items() if r["status"] == "fitted"} for n, rs in records.items()
    }
    both = set.intersection(*fitted.values()) if fitted else set()
    summary: dict[str, Any] = {"synthetic": True, "settings": {}}
    for name, rs in records.items():
        seconds = [float(r["seconds"]) for r in rs.values()]
        by_mode: dict[str, dict[str, int]] = {}
        for r in rs.values():
            mode = by_mode.setdefault(str(r["truth"]["mode"]), {"jobs": 0, "fitted": 0})
            mode["jobs"] += 1
            mode["fitted"] += int(r["status"] == "fitted")
        entry: dict[str, Any] = {
            "jobs": len(rs),
            "status": pd.Series([r["status"] for r in rs.values()]).value_counts().to_dict(),
            "by_mode": by_mode,
            "seconds_median": float(np.median(seconds)) if seconds else None,
            "seconds_max": max(seconds) if seconds else None,
        }
        for scope, labels in (("both_fitted", both), ("own_fitted", fitted[name])):
            z: dict[str, list[float]] = {}
            for label in sorted(labels):
                for p, value in _z(rs[label]).items():
                    z.setdefault(p, []).append(value)
            entry[scope] = {p: coverage(pd.Series(v), gate_cfg) for p, v in z.items()}
        summary["settings"][name] = entry
    summary.update(_acceptance(summary["settings"], gate_cfg))
    return summary


def _passes(table: dict[str, Any]) -> dict[str, bool]:
    """Return each coverage test of one parameter and whether it passed."""
    tests = {f"|z|<{level['abs_z_below']:g}": bool(level["passed"]) for level in table["levels"]}
    return {**tests, "bias": bool(table["bias_passed"])}


def _acceptance(settings: dict[str, Any], gate_cfg: dict[str, Any]) -> dict[str, Any]:
    """Evaluate the acceptance criterion of the module docstring."""
    if not {"old", "new"} <= set(settings):
        return {"accepted": None, "acceptance": "needs both settings"}
    old, new = settings["old"], settings["new"]
    lost = [
        f"{parameter} {test}"
        for parameter, table in old["both_fitted"].items()
        for test, ok in _passes(table).items()
        if ok and not _passes(new["both_fitted"][parameter])[test]
    ]
    failed = [
        f"{parameter} {test}"
        for parameter, table in new["own_fitted"].items()
        for test, ok in _passes(table).items()
        if not ok
    ]
    with_data = sum(n for status, n in new["status"].items() if status != NO_DATA)
    stopped = int(new["status"].get("not converged", 0))
    fraction = stopped / with_data if with_data else float("nan")
    converges = bool(with_data and fraction <= float(gate_cfg["max_not_converged_fraction"]))
    return {
        "accepted": bool(not lost and not failed and converges),
        "acceptance": {
            "1_tests_the_old_setting_passes_and_the_new_does_not": lost,
            "2_tests_the_new_setting_fails_on_its_own_fits": failed,
            "3_new_not_converged_fraction": fraction,
            "3_passed": converges,
        },
    }


def main() -> None:
    """Build the jobs, fit them at idle priority, write the summary."""
    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=Path)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--settings", default="old,new")
    parser.add_argument("--stars", type=int, default=40, help="the first N pilot stars by TIC")
    args = parser.parse_args()
    _idle()
    args.out.mkdir(parents=True, exist_ok=True)
    chosen = set(args.settings.split(","))
    jobs = [j for j in build(args.out, args.stars) if j["setting"] in chosen]
    # The slow, unconverging old-setting fits go last, so the new ones finish first.
    jobs.sort(key=lambda j: (j["setting"] == "old", j["label"]))
    print(f"{len(jobs)} fit jobs (labelled synthetic)", flush=True)
    with Pool(args.workers, initializer=_idle) as pool:
        for i, name in enumerate(pool.imap_unordered(run_one, jobs), start=1):
            print(f"{i}/{len(jobs)} {name}", flush=True)
    summary = summarize(args.out)
    (args.out / "summary.json").write_text(
        json.dumps(summary, indent=2, default=float), encoding="utf-8"
    )
    print(json.dumps(summary, indent=2, default=float))


if __name__ == "__main__":
    main()
