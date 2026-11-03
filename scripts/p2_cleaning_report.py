"""Tabulate what each cleaning step removes, per product: data and recorded events.

Usage: python scripts/p2_cleaning_report.py STAGE_DIR [STAGE_DIR ...]

Each STAGE_DIR holds ``inverted/`` (and optionally ``observed/``) search
outputs of one cleaning stage, in order. Data fractions are recomputed from
the pilot light curves for the cleaning steps in configs/detrend.toml; event
counts come from the stage outputs.
"""

import sys
from pathlib import Path

import numpy as np
import pandas as pd

from golge.campaign.store import campaign_dir
from golge.config import load_config
from golge.detrend.masks import build_masks
from golge.search.stitch import load_star
from golge.search.veto import intervals_for

THRESHOLDS = (7.0, 9.0, 12.0, 15.0)


def data_fractions(root: Path) -> pd.DataFrame:
    """Return, per product, the fraction of cadences each cleaning step removes."""
    cfg = load_config("detrend")
    priority = load_config("search")["stitch"]["priority"]
    old_masks = {**cfg["masks"], "bad_bits": {**cfg["masks"]["bad_bits"], "QLP": 21183}}
    veto_path = root / "veto_intervals.parquet"
    veto = pd.read_parquet(veto_path) if veto_path.is_file() else pd.DataFrame()
    selected = pd.read_parquet(root / "selection.parquet")
    selected = selected[selected["selected"]]
    rows = []
    for tic, ccds in zip(selected["tic_id"], selected["observed_ccds"], strict=True):
        segments = root / "lightcurves" / f"tic{int(tic)}_segments.parquet"
        if not segments.is_file() or pd.read_parquet(segments).empty:
            continue
        lc = load_star(root / "lightcurves", int(tic), priority)
        if lc.time.size == 0:
            continue
        base = build_masks(lc, old_masks).good
        stray = build_masks(lc, cfg["masks"]).good
        outlier = build_masks(lc, cfg["masks"], cfg["outliers"]).good
        placements = [tuple(int(v) for v in c) for c in ccds]
        vetoed = build_masks(
            lc, cfg["masks"], cfg["outliers"], intervals_for(veto, placements)
        ).good
        for product in np.unique(lc.product):
            m = lc.product == product
            rows.append(
                {
                    "product": str(product),
                    "cadences": int(m.sum()),
                    "kept_before": int(base[m].sum()),
                    "stray_light": int((base & ~stray)[m].sum()),
                    "outlier": int((stray & ~outlier)[m].sum()),
                    "veto": int((outlier & ~vetoed)[m].sum()),
                }
            )
    frame = pd.DataFrame(rows).groupby("product").sum()
    for step in ("stray_light", "outlier", "veto"):
        frame[f"{step}_frac"] = frame[step] / frame["kept_before"]
    return frame


def event_counts(stage: Path, variant: str) -> pd.DataFrame:
    """Return recorded events per product at each SNR threshold, and the star count."""
    files = sorted((stage / variant).glob("tic*_events.parquet"))
    events = pd.concat([pd.read_parquet(f) for f in files], ignore_index=True)
    out = {f"snr>={t:g}": events[events["snr"] >= t].groupby("product").size() for t in THRESHOLDS}
    frame = pd.DataFrame(out).fillna(0).astype(int)
    frame["stars"] = len(files)
    return frame


def main() -> None:
    """Print the data fractions and the event counts of each stage."""
    root = campaign_dir(load_config("selection")["sample"]["name"])
    print("Data removed by each step, as a fraction of cadences kept before cleaning")
    print(data_fractions(root).round(4).to_string())
    for stage in (Path(a) for a in sys.argv[1:]):
        for variant in ("observed", "inverted", "orbit_shift"):
            if (stage / variant).is_dir():
                print(f"\nRecorded events, {stage.name}, {variant}")
                print(event_counts(stage, variant).to_string())


if __name__ == "__main__":
    main()
