"""Two-tier detection thresholds from the recalibrated false-alarm curves.

Usage: python scripts/p3_thresholds.py [ROOT TARGET OUT_NAME]

With no arguments, the pilot campaign at its own per-product target. With
arguments, the far outputs under ROOT (for example the ADR 0005 off arm,
``<data>/campaigns/cotrend/confirm/off``) at the given per-product target,
written to ROOT/OUT_NAME (uncotrended QLP thresholds, operator decision
2026-11-16).

Reads the pilot's ``golge far`` outputs after the output consistency check
and derives, without changing any configuration:

- single-event SNR thresholds per product: the smallest SNR where the
  adopted rate (larger of the null families) is at most the per-product
  target (``golge.search.far.product_targets``, [far] target_per_star shared
  among products);
- duo SNR thresholds per product: the same on the null duos whose two events
  are in that product (``far_duo_pairs_<family>.parquet``; pair value = the
  smaller event SNR), at the same shared target of 0.01 false duos per star
  (Phase 3 plan, Q1). Cross-product duos are reported at the larger of the
  two products' duo thresholds;
- the periodic SDE threshold at [far] target_per_star.

Each threshold is given with the Poisson and star-bootstrap intervals of the
rate there. Written to ``thresholds_p3.json`` in the pilot campaign.
"""

import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from golge.campaign.consistency import check_outputs, summary_records
from golge.campaign.store import campaign_dir
from golge.config import load_config
from golge.search.far import product_targets, rate_curve

ROOT = campaign_dir(load_config("selection")["sample"]["name"])
FAR = load_config("search")["far"]
PRODUCTS = ("TESS-SPOC", "QLP", "TGLC")
SNR_GRID = np.round(np.arange(5.0, 60.01, 0.1), 2)


def _threshold(curves: pd.DataFrame, target: float) -> dict[str, Any]:
    curves = curves.dropna(subset=["rate"])
    if curves.empty:  # a product no star of this campaign has
        return {"threshold": None, "no_data": True}
    adopted = curves.loc[curves.groupby("threshold")["rate"].idxmax()].set_index("threshold")
    passing = adopted[adopted["rate"] <= target]
    if passing.empty:
        return {"threshold": None}
    value = float(passing.index.min())
    row = adopted.loc[value]
    return {
        "threshold": value,
        **{k: float(row[k]) for k in ("rate", "poisson_lo", "poisson_hi", "boot_lo", "boot_hi")},
        "family": str(row["family"]),
    }


def main() -> None:
    """Derive, print and write the thresholds."""
    root, fixed, name = ROOT, None, "thresholds_p3.json"
    if len(sys.argv) == 4:  # noqa: PLR2004 - ROOT TARGET OUT_NAME
        root, fixed, name = Path(sys.argv[1]), float(sys.argv[2]), sys.argv[3]
    families = list(FAR["families"])
    check_outputs(summary_records(root / "far" / f for f in families), (root.name, "far"))
    summaries = {
        int(json.loads(p.read_text())["tic_id"]): json.loads(p.read_text())
        for p in (root / "far" / families[0]).glob("tic*_summary.json")
    }
    products = {t: s["products_searched"] for t, s in summaries.items()}
    target = (
        fixed if fixed is not None else product_targets(products, float(FAR["target_per_star"]))
    )
    boot, seed = int(FAR["bootstrap"]), int(FAR["seed"])
    single = pd.read_parquet(root / "far_single.parquet")
    out: dict[str, Any] = {"target_per_product": target, "single": {}, "duo": {}}
    for product in PRODUCTS:
        out["single"][product] = _threshold(single[single["product"] == product], target)
    for product in (*PRODUCTS, "cross-product"):
        curves = []
        for family in families:
            pairs = pd.read_parquet(root / f"far_duo_pairs_{family}.parquet")
            kind = np.where(
                pairs["product_1"] == pairs["product_2"], pairs["product_1"], "cross-product"
            )
            stars = [
                t
                for t, p in products.items()
                if (product in p if product != "cross-product" else len(set(p)) > 1)
            ]
            exposure = pd.Series({t: float(summaries[t]["realizations"]) for t in stars})
            curve = rate_curve(pairs[kind == product], exposure, SNR_GRID, boot, seed)
            curve["family"] = family
            curves.append(curve)
        out["duo"][product] = _threshold(pd.concat(curves, ignore_index=True), target)
    periodic = pd.read_parquet(root / "far_periodic.parquet")
    out["sde"] = _threshold(periodic, float(FAR["target_per_star"]))
    (root / name).write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
