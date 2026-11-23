"""Gate fitter validation on pilot injections (path B, 2026-11-23); every signal labelled synthetic.

Usage: python scripts/p3_fit_validation.py <out_dir> [--workers N] [--settings old,new]

The question it answers: does the fitter change (reference epoch and slice
sampling, ``configs/validation.toml [fit]``) keep the z-coverage of the
fitted parameters, against the fitter as it was (uniform sampling, mid-time
at the start's epoch)? No gate object enters: the signals are injected into
the pilot stars' light curves, with known truth.

Per pilot star (the first --stars by TIC ID, default 40) with
limb-darkening coefficients: one periodic, one duo and one single
injection, drawn by ``golge.validation.injection`` (draw_grid and
single_runs with the [injection] ranges, seed [injection] seed + TIC). Each
is fitted by ``golge.validation.gate_run.fit_job`` (same data window, priors
and likelihood as the gate) once per setting.

The start values stand in for a search's (synthetic, seeded per job):
- mid-times: truth + U(-0.25, 0.25) x T14 (the prior is +-0.5 T14);
- T14: truth x exp(U(-0.3, 0.3)) (the prior spans a factor 2 each way);
- depth: k^2 x (1 + N(0, 0.2)), at least 0.1 k^2;
- period: truth + N(0, s), with the start's period_err 3 s and
  s = 0.25 T14 / (number of epochs in the data), so the 5-sigma prior holds
  the truth.

Outputs in <out_dir>: one JSON per job and setting (fit_job's, with run
time), and ``summary.json``: per setting, the number converged and run times;
per parameter, ``golge.validation.gate.coverage`` of z = (median - truth) /
sd over the jobs both settings fitted, and over each setting's own fitted
jobs. The mid-time is compared at the injected epoch nearest the fitted one.
"""

import argparse
import ctypes
import json
import os
import sys
import time
import zlib
from dataclasses import asdict
from multiprocessing import Pool
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

SETTINGS = {
    # The fitter as it was; its wall limit is shorter, as many old-setting
    # fits of long periodic signals do not end (they count as not converged).
    "old": {"sample": "auto", "reference_epoch": False, "wall_seconds": 900},
    "new": {},  # configs/validation.toml [fit] as committed
}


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
    epochs = [float(e) for e in inj["epochs"]]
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
    from golge.cli import _search_jobs  # noqa: PLC0415
    from golge.config import load_config  # noqa: PLC0415
    from golge.search.pipeline import _t14_max, stellar_parameters  # noqa: PLC0415
    from golge.validation.injection import Star, draw_grid, min_gap_days, single_runs  # noqa: PLC0415
    from golge.validation.limb_darkening import (  # noqa: PLC0415
        ClaretModel,
        GridModel,
        LimbDarkeningError,
        fit_prior,
        star_parameters,
    )

    validation, detrend_cfg = load_config("validation"), load_config("detrend")
    cfg = {
        **validation["injection"],
        "periodic_per_star": 1,
        "duo_per_star": 1,
        "single_runs_per_star": 1,
        "single_events_per_run": 1,
    }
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
        star = Star(tic, time_btjd, density, (coefficients.u1, coefficients.u2))
        rng = np.random.default_rng(int(cfg["seed"]) + tic)
        gap = min_gap_days(cfg, detrend_cfg, _t14_max(stellar, detrend_cfg["window"]))
        injections = draw_grid(star, cfg, rng) + [
            r[0] for r in single_runs(star, cfg, gap, rng) if r
        ]
        span = (float(time_btjd.min()), float(time_btjd.max()))
        for inj in injections:
            payload = {**asdict(inj), "epochs": list(inj.epochs)}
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
    return summary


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
