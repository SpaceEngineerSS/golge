"""Compute the empirical t0_err inflation per bin (operator decision, 2026-11-15).

Usage: python scripts/p3_t0_inflation.py

From the labelled-synthetic t0_err calibration (``<pilot>/t0_calibration``),
per bin of product, cadence and duration (the bins of
``configs/search.toml [t0_calibration]``): the factor that makes the
z_conf = 3 pruning window reach 99.73 % coverage, i.e. the bootstrap estimate
(median over ``inflation_bootstrap`` resamples) of the 99.73rd percentile of
|z_used|, divided by 3, and never below 1. Prints the TOML rows for
``[[t0_calibration.inflation]]`` with the evidence sha256.
"""

import hashlib
import itertools
from typing import Any

import numpy as np
import pandas as pd

from golge.campaign.store import campaign_dir
from golge.config import load_config

ROOT = campaign_dir(load_config("selection")["sample"]["name"])


def _bin_rows(found: pd.DataFrame, cfg: dict[str, Any]) -> pd.DataFrame:
    edges = [float(x) for x in cfg["duration_bins_hours"]]
    labels = [f"{a:g}-{b:g} h" for a, b in itertools.pairwise(edges)]
    out = found.copy()
    out["duration_bin"] = pd.cut(out["duration_hours"], edges, labels=labels, include_lowest=True)
    known = [float(x) for x in cfg["cadence_bins_s"]]
    out["cadence_bin"] = [min(known, key=lambda c: abs(c - s)) for s in out["cadence_s"]]
    return out


def main() -> None:
    """Compute and print the inflation table."""
    cfg = load_config("search")["t0_calibration"]
    paths = sorted((ROOT / "t0_calibration").glob("tic*_t0cal.parquet"))
    rows = pd.concat([pd.read_parquet(p) for p in paths], ignore_index=True)
    if not rows["synthetic"].all():
        msg = "t0 calibration rows must all be synthetic"
        raise ValueError(msg)
    digest = hashlib.sha256()
    for path in paths:
        digest.update(path.read_bytes())
    found = _bin_rows(rows[rows["recovered"]], cfg)
    rng = np.random.default_rng(int(cfg["seed"]))
    n_boot = int(cfg["inflation_bootstrap"])
    level = 100.0 * float(cfg["inflation_coverage"])
    z_conf = float(load_config("search")["aliases"]["timing_z"])
    print(f"# evidence: {len(paths)} files, sha256 {digest.hexdigest()}")
    for (product, cadence, duration), group in found.groupby(
        ["product", "cadence_bin", "duration_bin"], observed=True, sort=True
    ):
        z = np.abs(group["z_used"].to_numpy(dtype=float))
        z = z[np.isfinite(z)]
        boot = [np.percentile(rng.choice(z, z.size), level) for _ in range(n_boot)]
        factor = max(1.0, float(np.median(boot)) / z_conf)
        print(
            "[[t0_calibration.inflation]]\n"
            f'product = "{product}"\ncadence_s = {cadence:g}\nduration_bin = "{duration}"\n'
            f"n = {z.size}\nfactor = {factor:.3f}\n"
        )


if __name__ == "__main__":
    main()
