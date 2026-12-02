"""Validation of the period refinement (b1) on multi-season periodic injections; all synthetic.

NOT RUN. b1 was rejected by the operator on 2026-12-02 after three real cases
(docs/reports/p3-gate-fixes-branch.md, "b1 rejected"); this script is kept as
written for a later attempt at the periodic-fit period problem.

Usage: python scripts/p3_b1_validation.py <out_dir> [--max N] [--wait-for-search]

The post-mortem of the fold 1 gate asks for b1 to be validated on periodic
injections that span several seasons, which the pilot fitter validation did
not hold (``scripts/p3_fit_validation.py``: synthetic start values, 18
periodic injections). Here the start is the search's own: the injections of
the injection-recovery campaign were searched on the injected light curves,
so each has the search's periodic TCE and its recorded single events, which
is what b1 reads.

Taken: every periodic injection of the injection campaign
- whose covered epochs ([injection] duo_epoch_coverage) number at least
  three and lie in at least two seasons of the star's data (runs of data
  separated by more than [duo_cases] season_gap_days);
- that the search recovered as a promoted periodic TCE at the injected
  period (within [gate] periodic_period_rel_tolerance) with an epoch within
  [gate] match_duration_fraction of a duration of an injected one.
One injection per star, stars in TIC order, the injection index cycling over
the grid so that the periods and radius ratios differ; at most --max
(default 40). Each star has its own injection seed ([injection] seed + TIC).

Each is fitted twice by ``golge.validation.gate_run.fit_job``, with
``[fit] period_refine`` false ("old") and true ("new"); everything else is
``configs/validation.toml [fit]`` as committed.

Criterion (the family-wise one of the pilot fitter validation, unchanged):
1. per parameter, on the jobs both settings fitted, the new setting passes
   every coverage test the old one passes (|z| < 1 and |z| < 2 binomial
   tests and the bias; ``golge.validation.gate.coverage`` with [gate], whose
   per-test level comes from family_alpha);
2. per parameter, the new setting passes them on all the jobs it fitted;
3. at most [gate] max_not_converged_fraction of the new setting's jobs with
   data do not converge.
``summary.json`` holds ``accepted``, each part, and per setting the period
error in units of the reported error and in minutes of drift over the data.

With --wait-for-search a fit is not started while a campaign search step
(``explore-search``) is running on this machine. One worker, idle priority.
"""

import argparse
import importlib.util
import json
import subprocess
import time
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

PERIODIC_EPOCHS = 3
SEASONS = 2


def _base() -> Any:  # noqa: ANN401 - the pilot validation script, loaded as a module
    path = Path(__file__).with_name("p3_fit_validation.py")
    spec = importlib.util.spec_from_file_location("p3_fit_validation", path)
    if spec is None or spec.loader is None:
        raise ImportError(path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    setattr(module, "SETTINGS", {"old": {"period_refine": False}, "new": {"period_refine": True}})  # noqa: B010 - a module loaded by path
    return module


def seasons_of(time_btjd: np.ndarray, epochs: list[float], gap_days: float) -> list[int]:
    """Return the season of each epoch: runs of data separated by more than ``gap_days``."""
    ordered = np.sort(time_btjd)
    starts = ordered[1:][np.diff(ordered) > gap_days]
    return [int(np.searchsorted(starts, e, side="right")) for e in epochs]


def recovered_tce(job: dict[str, Any], gate_cfg: dict[str, Any]) -> dict[str, Any] | None:
    """Return the promoted periodic TCE at the injected period and on an injected epoch, if any."""
    path = Path(job["out_dir"]) / f"tic{int(job['tic_id'])}_tces.parquet"
    if not path.is_file():
        return None
    tces = pd.read_parquet(path)
    truth = job["injections"][0]
    period, t14 = float(truth["period_days"]), float(truth["duration_days"])
    tolerance = float(gate_cfg["match_duration_fraction"]) * t14
    best = None
    for raw in tces.to_dict("records"):
        # Scalars only: the fit reads no list column, and the record is written as JSON.
        row: dict[str, Any] = {
            str(k): (v.item() if isinstance(v, np.generic) else v)
            for k, v in raw.items()
            if v is None or np.isscalar(v)
        }
        if str(row["kind"]) != "periodic" or "promoted" not in str(row["promotion"]):
            continue
        if abs(float(row["period_days"]) / period - 1.0) > float(
            gate_cfg["periodic_period_rel_tolerance"]
        ):
            continue
        phase = (float(row["t0_btjd"]) - float(truth["epochs"][0])) / period
        if abs(phase - round(phase)) * period < tolerance and (
            best is None or float(row["snr"]) > float(best["snr"])
        ):
            best = row
    return best


def build(out: Path, limit: int) -> list[dict[str, Any]]:
    """Return the fit jobs: one per taken injection and setting."""
    from golge.campaign.store import campaign_dir  # noqa: PLC0415
    from golge.catalog import claret  # noqa: PLC0415
    from golge.cli import _injection_jobs  # noqa: PLC0415
    from golge.config import load_config  # noqa: PLC0415
    from golge.validation.injection import covered_epochs, from_payload  # noqa: PLC0415
    from golge.validation.limb_darkening import (  # noqa: PLC0415
        ClaretModel,
        GridModel,
        fit_prior,
        star_parameters,
    )

    validation = load_config("validation")
    gate_cfg, ld_cfg = validation["gate"], validation["limb_darkening"]
    need = float(validation["injection"]["duo_epoch_coverage"])
    gap = float(validation["duo_cases"]["season_gap_days"])
    model = ClaretModel(
        GridModel(claret.load(ld_cfg)), GridModel(claret.load_phoenix(ld_cfg)), ld_cfg
    )
    root = campaign_dir("injection")
    jobs, _, _, covered = _injection_jobs(root)
    by_star: dict[int, list[dict[str, Any]]] = {}
    for job in jobs:
        if str(job["variant"]).startswith("inj-periodic") and len(job["injections"]) == 1:
            by_star.setdefault(int(job["tic_id"]), []).append(job)
    taken: list[dict[str, Any]] = []
    counts = {"stars": len(by_star), "multi_season": 0, "recovered": 0}
    for rank, tic in enumerate(sorted(by_star)):
        time_btjd = pd.read_parquet(
            root / "lightcurves" / f"tic{tic}_points.parquet", columns=["time_btjd"]
        )["time_btjd"].to_numpy(dtype=float)
        candidates = sorted(by_star[tic], key=lambda j: str(j["variant"]))
        # Start at a different grid index per star, so the configurations differ.
        shift = rank % len(candidates)
        for job in candidates[shift:] + candidates[:shift]:
            truth = job["injections"][0]
            epochs = covered_epochs(from_payload(truth), covered[tic].coverage, need)
            if (
                len(epochs) < PERIODIC_EPOCHS
                or len(set(seasons_of(time_btjd, epochs, gap))) < SEASONS
            ):
                continue
            counts["multi_season"] += 1
            tce = recovered_tce(job, gate_cfg)
            if tce is None:
                continue
            counts["recovered"] += 1
            coefficients = model.coefficients(star_parameters(job["stellar"], ld_cfg))
            label = f"tic{tic}-{job['variant']}"
            for name, override in (("old", False), ("new", True)):
                taken.append(
                    {
                        **job,
                        "label": label,
                        "setting": name,
                        "tce": tce,
                        "ld_prior": fit_prior(coefficients, ld_cfg),
                        "fit_cfg": {**validation["fit"], "period_refine": override},
                        "fit_path": str(out / f"{label}_{name}.json"),
                        "covered_epochs": [float(e) for e in epochs],
                    }
                )
            break
        if len(taken) >= 2 * limit:
            break
    (out / "sample.json").write_text(
        json.dumps(
            {
                "synthetic": True,
                "counts": counts,
                "jobs": [
                    {
                        "label": j["label"],
                        "period_days": j["injections"][0]["period_days"],
                        "radius_ratio": j["injections"][0]["radius_ratio"],
                        "covered_epochs": j["covered_epochs"],
                    }
                    for j in taken
                    if j["setting"] == "new"
                ],
            },
            indent=1,
        ),
        encoding="utf-8",
    )
    return taken


def search_running() -> bool:
    """Whether a campaign search step runs on this machine (Windows process list)."""
    command = (
        "@(Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | "
        "Where-Object { $_.CommandLine -match 'explore-search' }).Count"
    )
    found = subprocess.run(  # noqa: S603 - a fixed command
        ["powershell.exe", "-NoProfile", "-Command", command],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
    )
    return found.stdout.strip() not in {"", "0"}


def period_errors(out: Path) -> dict[str, Any]:
    """Return, per setting, the period error against the truth over the fitted jobs."""
    table: dict[str, Any] = {}
    for name in ("old", "new"):
        rows = []
        for path in sorted(out.glob(f"tic*_{name}.json")):
            record = json.loads(path.read_text(encoding="utf-8"))
            if record.get("status") != "fitted":
                continue
            truth = record["truth"]
            epochs = np.asarray(truth["epochs"], dtype=float)
            off = float(record["values"]["period_days"]) - float(truth["period_days"])
            cycles = (epochs.max() - epochs.min()) / float(truth["period_days"])
            rows.append(
                {
                    "label": path.stem.rsplit("_", 1)[0],
                    "period_off_days": off,
                    "period_z": off / float(record["errors"]["period_days"]),
                    "drift_over_data_min": off * cycles * 1440.0,
                    "t14_off_hours": 24.0
                    * (float(record["values"]["duration_days"]) - float(truth["duration_days"])),
                    "refinement": record.get("period_refinement", {}).get("status"),
                    "seconds": record.get("seconds"),
                }
            )
        frame = pd.DataFrame(rows)
        table[name] = {
            "n": len(frame),
            "abs_drift_min_median": float(frame["drift_over_data_min"].abs().median())
            if len(frame)
            else None,
            "abs_drift_min_max": float(frame["drift_over_data_min"].abs().max())
            if len(frame)
            else None,
            "abs_period_z_above_3": int((frame["period_z"].abs() > 3).sum()) if len(frame) else 0,  # noqa: PLR2004
            "t14_off_hours_median": float(frame["t14_off_hours"].median()) if len(frame) else None,
            "rows": rows,
        }
    return table


def main() -> None:
    """Build the sample, fit each job once per setting, write the summary."""
    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=Path)
    parser.add_argument("--max", type=int, default=40)
    parser.add_argument("--wait-for-search", action="store_true")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    base = _base()
    jobs = build(args.out, args.max)
    print(f"{len(jobs) // 2} injections, {len(jobs)} fits", flush=True)
    for count, job in enumerate(jobs, start=1):
        while args.wait_for_search and search_running():
            time.sleep(300)
        name = base.run_one(job)
        print(f"{count}/{len(jobs)} {name}", flush=True)
    summary = base.summarize(args.out)
    summary["period"] = period_errors(args.out)
    (args.out / "summary.json").write_text(
        json.dumps(summary, indent=2, default=float), encoding="utf-8"
    )
    print(json.dumps({k: summary[k] for k in ("accepted", "acceptance")}, indent=1))


if __name__ == "__main__":
    main()
