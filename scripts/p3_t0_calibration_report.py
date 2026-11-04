"""Report the t0_err calibration check (P3.0d; synthetic injections, before the gate).

Usage: python scripts/p3_t0_calibration_report.py

Reads ``<pilot>/t0_calibration/tic*_t0cal.parquet`` (``golge t0-calibration``)
and writes ``<pilot>/t0_calibration_report.json``:

- recovery counts;
- for ``z_used`` (what alias pruning uses) and ``z_fit`` (the trapezoid fit
  alone): the fractions with |z| < 1, 2, 3 and their two-sided Clopper-Pearson
  intervals, against 0.683, 0.954, 0.997, overall and by product, cadence and
  duration bin (``configs/search.toml [t0_calibration]``);
- how often the uncertainty floor is hit, and how often a perturbed start
  converges to a different solution;
- the pre-registered "underestimated" verdict per bin, and for those bins the
  inflation factor a correction would use (the 68.27th percentile of |z_used|,
  which equals sigma_z for Gaussian z), with a bootstrap interval.

Nothing is corrected here: a correction needs the operator's decision.
"""

import itertools
import json
from typing import Any

import numpy as np
import pandas as pd
from scipy.stats import beta

from golge.campaign.store import campaign_dir
from golge.config import load_config

ROOT = campaign_dir(load_config("selection")["sample"]["name"])
BOOTSTRAP = 2000


def clopper_pearson(k: int, n: int, level: float) -> tuple[float, float]:
    """Return the two-sided Clopper-Pearson interval of k successes in n."""
    alpha = 1.0 - level
    lo = float(beta.ppf(alpha / 2, k, n - k + 1)) if k > 0 else 0.0
    hi = float(beta.ppf(1 - alpha / 2, k + 1, n - k)) if k < n else 1.0
    return lo, hi


def coverage(z: np.ndarray, cfg: dict[str, Any]) -> dict[str, Any]:
    """Return the |z| fractions with intervals and the underestimation verdict."""
    z = z[np.isfinite(z)]
    n = int(z.size)
    rows, under = [], False
    for limit, target in cfg["coverage_targets"]:
        k = int(np.sum(np.abs(z) < float(limit)))
        lo, hi = clopper_pearson(k, n, float(cfg["interval"])) if n else (np.nan, np.nan)
        low = bool(n >= int(cfg["min_per_bin"]) and hi < float(target))
        under |= low
        rows.append(
            {
                "abs_z_below": float(limit),
                "target": float(target),
                "fraction": k / n if n else float("nan"),
                "interval": [lo, hi],
                "below_target": low,
            }
        )
    return {"n": n, "coverage": rows, "underestimated": under}


def inflation(z: np.ndarray, seed: int) -> dict[str, float]:
    """Return the 68.27th percentile of |z| with a bootstrap 95 % interval."""
    a = np.abs(z[np.isfinite(z)])
    rng = np.random.default_rng(seed)
    draws = [np.percentile(rng.choice(a, a.size), 68.27) for _ in range(BOOTSTRAP)]
    return {
        "factor": float(np.percentile(a, 68.27)),
        "interval": [float(np.percentile(draws, 2.5)), float(np.percentile(draws, 97.5))],
    }


def _bins(found: pd.DataFrame, cfg: dict[str, Any]) -> pd.DataFrame:
    edges = [float(x) for x in cfg["duration_bins_hours"]]
    labels = [f"{a:g}-{b:g} h" for a, b in itertools.pairwise(edges)]
    out = found.copy()
    out["duration_bin"] = pd.cut(out["duration_hours"], edges, labels=labels, include_lowest=True)
    known = [float(x) for x in cfg["cadence_bins_s"]]
    out["cadence_bin"] = [
        f"{min(known, key=lambda c: abs(c - s)):g} s" for s in out["cadence_s"].to_numpy(float)
    ]
    return out


def main() -> None:
    """Compute, print and write the report."""
    cfg = load_config("search")["t0_calibration"]
    paths = sorted((ROOT / "t0_calibration").glob("tic*_t0cal.parquet"))
    rows = pd.concat([pd.read_parquet(p) for p in paths], ignore_index=True)
    if not rows["synthetic"].all():
        msg = "t0 calibration rows must all be synthetic"
        raise ValueError(msg)
    found = _bins(rows[rows["recovered"]], cfg)
    report: dict[str, Any] = {
        "synthetic": True,
        "note": "calibration check only; no correction is applied without the operator",
        "injections": len(rows),
        "recovered": len(found),
        "stars": int(rows["tic_id"].nunique()),
        "floor_hit_fraction": float(found["floor_hit"].mean()),
        "different_solution_fraction": float((found["n_different"] > 0).mean()),
        "different_starts_fraction": float(
            found["n_different"].sum() / max(int(found["n_starts"].sum()), 1)
        ),
        "overall": {z: coverage(found[z].to_numpy(float), cfg) for z in ("z_used", "z_fit")},
        "bins": [],
    }
    for keys, group in found.groupby(["product", "cadence_bin", "duration_bin"], observed=True):
        entry: dict[str, Any] = {
            "product": keys[0],
            "cadence": keys[1],
            "duration": str(keys[2]),
            "floor_hit_fraction": float(group["floor_hit"].mean()),
            "different_solution_fraction": float((group["n_different"] > 0).mean()),
            **{z: coverage(group[z].to_numpy(float), cfg) for z in ("z_used", "z_fit")},
        }
        if entry["z_used"]["underestimated"]:
            entry["proposed_inflation"] = inflation(
                group["z_used"].to_numpy(float), int(cfg["seed"])
            )
        report["bins"].append(entry)
    for name in ("product", "cadence_bin", "duration_bin"):
        report[f"by_{name}"] = {
            str(k): coverage(g["z_used"].to_numpy(float), cfg)
            for k, g in found.groupby(name, observed=True)
        }
    out = ROOT / "t0_calibration_report.json"
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("SYNTHETIC injections; calibration check only, nothing corrected")
    print(
        f"{report['recovered']} of {report['injections']} recovered on {report['stars']} stars; "
        f"floor hit {report['floor_hit_fraction']:.3f}; "
        f"different solution from a perturbed start {report['different_solution_fraction']:.3f}"
    )
    for z, entry in report["overall"].items():
        fractions = ", ".join(
            f"|z|<{r['abs_z_below']:g}: {r['fraction']:.3f} "
            f"[{r['interval'][0]:.3f}, {r['interval'][1]:.3f}] vs {r['target']}"
            for r in entry["coverage"]
        )
        print(f"{z} (n={entry['n']}): {fractions}; underestimated {entry['underestimated']}")
    for b in report["bins"]:
        flag = " UNDERESTIMATED" if b["z_used"]["underestimated"] else ""
        print(
            f"  {b['product']:9s} {b['cadence']:7s} {b['duration']:9s} n={b['z_used']['n']:4d} "
            f"<1: {b['z_used']['coverage'][0]['fraction']:.3f} floor {b['floor_hit_fraction']:.2f}"
            f"{flag}"
        )


if __name__ == "__main__":
    main()
