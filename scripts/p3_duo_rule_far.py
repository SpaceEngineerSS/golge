"""Duo false-alarm rates under the duo depth rule with product scales (information).

Usage: python scripts/p3_duo_rule_far.py

The duo test now compares events of different depth-scale keys on the
TESS-SPOC scale (configs/search.toml [duo] product_depth_scale_interval,
2026-11-16). The QLP duo thresholds were calibrated with the earlier pairing:
cotrended QLP 14.2 (pilot null searches) and uncotrended QLP 34.0 (ADR 0005
off arm). This re-pairs the stored null detections of those runs both ways
(golge.search.far.duo_pairs; no search is rerun) and derives the QLP duo
threshold at the per-product target by the procedure of
scripts/p3_thresholds.py, so the change can be judged. It writes
``duo_rule_far.json`` beside each run's far outputs and changes no
configuration.
"""

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from golge.campaign.store import campaign_dir
from golge.config import load_config
from golge.search.far import duo_pairs, rate_curve

TARGET = 0.008989898989898989  # the pilot's per-product target ([uncotrended] rationale)
SNR_GRID = np.round(np.arange(5.0, 60.01, 0.1), 2)
FROM_SECTOR = int(load_config("products")["qlp"]["tglc_photometry_from_sector"])


def _frames(root: Path, family: str) -> pd.DataFrame:
    frames = []
    for path in sorted((root / "far" / family).glob("tic*_detections.parquet")):
        frame = pd.read_parquet(path)
        frame["tic_id"] = int(path.name.split("_")[0][3:])
        frames.append(frame)
    return pd.concat(frames, ignore_index=True)


def _threshold(curves: pd.DataFrame) -> dict[str, Any]:
    curves = curves.dropna(subset=["rate"])
    if curves.empty:
        return {"threshold": None}
    adopted = curves.loc[curves.groupby("threshold")["rate"].idxmax()].set_index("threshold")
    passing = adopted[adopted["rate"] <= TARGET]
    if passing.empty:
        return {"threshold": None}
    value = float(passing.index.min())
    row = adopted.loc[value]
    return {"threshold": value, "rate": float(row["rate"]), "boot_hi": float(row["boot_hi"])}


def run(root: Path) -> dict[str, Any]:
    """Return the QLP duo pair counts and thresholds of one run, old and new rule."""
    search = load_config("search")
    far_cfg = search["far"]
    old_duo = {k: v for k, v in search["duo"].items() if k != "product_depth_scale_interval"}
    families = list(far_cfg["families"])
    out: dict[str, Any] = {}
    for label, duo_cfg in (("old rule", old_duo), ("new rule", search["duo"])):
        curves, counts = [], {}
        for family in families:
            summaries = {
                int(json.loads(p.read_text(encoding="utf-8"))["tic_id"]): json.loads(
                    p.read_text(encoding="utf-8")
                )
                for p in (root / "far" / family).glob("tic*_summary.json")
            }
            season_of = {
                t: {int(k): int(v) for k, v in s["season_of"].items()} for t, s in summaries.items()
            }
            detections = _frames(root, family)
            # The old test: no product scales and every QLP sector alike.
            from_sector = None if label == "old rule" else FROM_SECTOR
            pairs = duo_pairs(detections, season_of, search["single"], duo_cfg, from_sector)
            qlp = pairs[(pairs["product_1"] == "QLP") & (pairs["product_2"] == "QLP")]
            counts[family] = {"all pairs": len(pairs), "QLP-QLP pairs": len(qlp)}
            stars = [t for t, s in summaries.items() if "QLP" in s["products_searched"]]
            exposure = pd.Series({t: float(summaries[t]["realizations"]) for t in stars})
            curve = rate_curve(
                qlp, exposure, SNR_GRID, int(far_cfg["bootstrap"]), int(far_cfg["seed"])
            )
            curve["family"] = family
            curves.append(curve)
        out[label] = {
            "pairs": counts,
            "QLP duo threshold": _threshold(pd.concat(curves, ignore_index=True)),
        }
    return out


def main() -> None:
    """Measure and write both runs."""
    result = {}
    for name, root in (
        ("pilot (cotrended, gave 14.2)", campaign_dir("pilot")),
        ("ADR 0005 off arm (uncotrended, gave 34.0)", campaign_dir("cotrend") / "confirm" / "off"),
    ):
        result[name] = run(root)
        (root / "duo_rule_far.json").write_text(
            json.dumps(result[name], indent=2), encoding="utf-8"
        )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
