"""Time-clustering veto at several bin widths: calibration, data removed, transit loss.

Usage: python scripts/p2_veto_bins.py STAGE_DIR [BIN_DAYS ...]

STAGE_DIR holds the observed and inverted search outputs made before any veto
(stage s1). For each bin width, N is recalibrated exactly as by golge veto
(golge.search.veto.calibrate), then the flagged intervals are applied to the
pilot light curves to measure, per product, the fraction of cadences removed
and the fraction of injected transit times that lose at least half their span
(and that touch vetoed time at all). The pipeline is not changed.
"""

import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from golge.config import load_config
from golge.detrend.masks import build_masks
from golge.search.pipeline import sector_spans_btjd
from golge.search.stitch import load_star
from golge.search.veto import calibrate, flag_bins, intervals_for

sys.path.insert(0, "scripts")
import p2_variability as var

DURATIONS_HOURS = (2.0, 6.0, 12.0, 24.0)


def _events(stage: Path, cfg: dict[str, Any], sel: pd.DataFrame) -> pd.DataFrame:
    frames = []
    for variant in cfg["event_variants"]:
        for path in sorted((stage / variant).glob("tic*_events.parquet")):
            frame = pd.read_parquet(path)
            frame["tic_id"] = int(path.name.split("_")[0][3:])
            frames.append(frame)
    events = pd.concat(frames, ignore_index=True)
    events = events[events["snr"] >= float(cfg["event_min_snr"])].copy()
    placement: dict[tuple[int, int], tuple[int, int]] = {}
    for tic, ccds in zip(sel.index, sel["observed_ccds"], strict=True):
        for c in ccds:
            placement[(int(tic), int(c[0]))] = (int(c[1]), int(c[2]))
    keys = list(zip(events["tic_id"].astype(int), events["sector"].astype(int), strict=True))
    events["camera"] = [placement.get(k, (-1, -1))[0] for k in keys]
    events["ccd"] = [placement.get(k, (-1, -1))[1] for k in keys]
    return events[events["camera"] >= 0]


def _cost(veto: pd.DataFrame, sel: pd.DataFrame, rng: np.random.Generator) -> pd.DataFrame:
    cfg = load_config("detrend")
    priority = load_config("search")["stitch"]["priority"]
    rows = []
    for tic in (int(t) for t in sel.index):
        if not var._has_data(tic):  # noqa: SLF001
            continue
        lc = load_star(var.ROOT / "lightcurves", tic, priority)
        ccds: Any = sel.loc[tic, "observed_ccds"]
        placements = [tuple(int(v) for v in c) for c in ccds]
        before = build_masks(lc, cfg["masks"], cfg["outliers"]).good
        after = build_masks(lc, cfg["masks"], cfg["outliers"], intervals_for(veto, placements)).good
        vetoed = before & ~after
        idx = np.flatnonzero(before)
        if idx.size == 0:
            continue
        for product in np.unique(lc.product):
            m = lc.product == product
            rows.append(
                {
                    "product": str(product),
                    "kind": "data",
                    "duration_hours": np.nan,
                    "value": float(vetoed[m].sum()),
                    "weight": float(before[m].sum()),
                }
            )
        t_veto, t_before = lc.time[vetoed], lc.time[before]
        for hours in DURATIONS_HOURS:
            half = hours / 48.0
            centres = lc.time[rng.choice(idx, 1000)]
            where = np.searchsorted(lc.time, centres).clip(0, lc.time.size - 1)
            n_veto = np.searchsorted(t_veto, centres + half) - np.searchsorted(
                t_veto, centres - half
            )
            n_all = np.maximum(
                np.searchsorted(t_before, centres + half)
                - np.searchsorted(t_before, centres - half),
                1,
            )
            for product in np.unique(lc.product[where]):
                m = lc.product[where] == product
                for kind, hit in (("half_lost", n_veto >= 0.5 * n_all), ("overlap", n_veto > 0)):
                    rows.append(
                        {
                            "product": str(product),
                            "kind": kind,
                            "duration_hours": hours,
                            "value": float(hit[m].sum()),
                            "weight": float(m.sum()),
                        }
                    )
    frame = pd.DataFrame(rows)
    out = frame.groupby(["product", "kind", "duration_hours"], dropna=False)[
        ["value", "weight"]
    ].sum()
    return (out["value"] / out["weight"]).rename("fraction").reset_index()


def main() -> None:
    """Calibrate each bin width and print its cost next to the others."""
    stage = Path(sys.argv[1])
    widths = [float(a) for a in sys.argv[2:]] or [0.25, 0.5, 1.0]
    base_cfg = dict(load_config("search")["veto"])
    sel = var._selected()  # noqa: SLF001
    spans = sector_spans_btjd(load_config("tess_sectors"))
    events = _events(stage, base_cfg, sel)
    rng = np.random.default_rng(int(base_cfg["seed"]))
    summary, costs = [], []
    for width in widths:
        cfg = {**base_cfg, "bin_days": width}
        chosen, table = calibrate(events, spans, cfg, int(cfg["seed"]))
        row: dict[str, Any] = {"bin_days": width, "n_sigma": chosen}
        if np.isfinite(chosen):
            bins = flag_bins(events, spans, cfg, chosen)
            pick = table[table["n_sigma"] == chosen].iloc[0]
            row.update(
                {
                    "null_flagged_fraction": float(pick["null_flagged_fraction"]),
                    "flagged_bins": int(bins["flagged"].sum()),
                    "bins": len(bins),
                    "flagged_days": float(bins["flagged"].sum() * width),
                }
            )
            cost = _cost(bins, sel, rng)
            cost["bin_days"] = width
            costs.append(cost)
        summary.append(row)
        print(f"bin {width} d calibration:\n{table.round(5).to_string(index=False)}\n")
    pd.set_option("display.width", 220)
    summary_frame = pd.DataFrame(summary)
    summary_frame.to_parquet(var.ROOT / "veto_bin_summary.parquet", index=False)
    print(summary_frame.round(5).to_string(index=False))
    allcost = pd.concat(costs, ignore_index=True)
    allcost.to_parquet(var.ROOT / "veto_bin_costs.parquet", index=False)
    pivot = allcost.pivot_table(
        index=["product", "kind", "duration_hours"],
        columns="bin_days",
        values="fraction",
        dropna=False,
    )
    print(pivot.round(4).to_string())


if __name__ == "__main__":
    main()
