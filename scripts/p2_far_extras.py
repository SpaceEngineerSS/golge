"""Duo FAR per product, and the TGLC FAR under a candidate segment quality rule.

Usage: python scripts/p2_far_extras.py

Both read the null realizations of ``golge far`` after the output consistency
check (golge.campaign.consistency). Neither changes the pipeline.

- Duo FAR per product: null duos that pass all pairing and consistency tests
  (``far_duo_pairs_<family>.parquet``), per star-equivalent of the product,
  at SNR 12, 20 and 40, with Poisson and star-bootstrap 95% intervals. A
  pair counts for a product when both events are in it; pairs across
  products are counted apart.
- Candidate rule: drop a segment when more than ``NONPOSITIVE_LIMIT`` of its
  good cadences have normalised flux <= 0 (``segment_quality.parquet`` from
  the pilot light curves). Such flux means a dip of 100% or more, impossible
  for a star, and marks background-dominated photometry.
"""

import json

import numpy as np
import pandas as pd

from golge.campaign.consistency import check_outputs, summary_records
from golge.campaign.store import campaign_dir
from golge.config import load_config
from golge.search.far import product_targets, rate_curve

ROOT = campaign_dir(load_config("selection")["sample"]["name"])
FAR = load_config("search")["far"]
NONPOSITIVE_LIMIT = 0.005
GRID = np.round(np.arange(5.0, 40.01, 0.1), 1)


def main() -> None:
    """Print the duo FAR per product and the TGLC FAR with and without the rule."""
    families = list(FAR["families"])
    check_outputs(summary_records(ROOT / "far" / f for f in families), (ROOT.name, "far"))
    summaries = {
        int(json.loads(p.read_text())["tic_id"]): json.loads(p.read_text())
        for p in (ROOT / "far" / families[0]).glob("tic*_summary.json")
    }
    products = {t: s["products_searched"] for t, s in summaries.items()}
    boot, seed = int(FAR["bootstrap"]), int(FAR["seed"])
    rows: list[dict[str, object]] = []
    for family in families:
        pairs = pd.read_parquet(ROOT / f"far_duo_pairs_{family}.parquet")
        pairs["kind"] = np.where(
            pairs["product_1"] == pairs["product_2"], pairs["product_1"], "cross-product"
        )
        for kind in ("TESS-SPOC", "QLP", "TGLC", "cross-product"):
            stars = [
                t
                for t, p in products.items()
                if (kind in p if kind != "cross-product" else len(set(p)) > 1)
            ]
            exposure = pd.Series({t: float(summaries[t]["realizations"]) for t in stars})
            curve = rate_curve(
                pairs[pairs["kind"] == kind], exposure, np.array([12.0, 20.0, 40.0]), boot, seed
            )
            rows.extend(
                {"family": family, "product": kind, **{str(k): v for k, v in r.items()}}
                for r in curve.to_dict("records")
            )
    duo = pd.DataFrame(rows)
    duo.to_parquet(ROOT / "far_duo_by_product.parquet", index=False)
    pd.set_option("display.width", 220)
    print("Duo FAR per star-equivalent")
    print(duo.round(4).to_string(index=False))

    quality = pd.read_parquet(ROOT / "segment_quality.parquet")
    bad = {
        (int(t), int(s))
        for t, s in quality.loc[quality["nonpos"] > NONPOSITIVE_LIMIT, ["tic", "sector"]].to_numpy()
    }
    target = product_targets(products, float(FAR["target_per_star"]))
    stars = [t for t, p in products.items() if "TGLC" in p]
    exposure = pd.Series({t: float(summaries[t]["realizations"]) for t in stars})
    print(f"\nSegments failing the non-positive flux rule: {sorted(bad)}")
    for rule in ("none", f"nonpositive > {NONPOSITIVE_LIMIT:.1%}"):
        adopted = None
        for family in families:
            frames = []
            for tic in stars:
                events = pd.read_parquet(ROOT / "far" / family / f"tic{tic}_events.parquet")
                if events.empty:
                    continue
                events = events[events["product"] == "TGLC"].assign(tic_id=tic)
                if rule != "none":
                    keep = [(tic, int(s)) not in bad for s in events["sector"]]
                    events = events[keep]
                frames.append(events)
            values = pd.concat(frames, ignore_index=True).rename(columns={"snr": "value"})
            rate = rate_curve(values, exposure, GRID, boot, seed)["rate"].to_numpy()
            adopted = rate if adopted is None else np.maximum(adopted, rate)
        if adopted is None:
            continue
        ok = np.flatnonzero(adopted <= target)
        threshold = f"{GRID[ok[0]]:g}" if ok.size else "not reached"
        shown = " ".join(
            f"SNR {s:g}: {adopted[np.argmin(abs(GRID - s))]:.4f}" for s in (12, 20, 30)
        )
        print(f"TGLC, rule {rule}: {shown}; threshold meeting target {threshold}")


if __name__ == "__main__":
    main()
