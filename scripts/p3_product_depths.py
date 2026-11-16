"""Depth and flux-scale ratios between products (operator request 2026-11-16, P3 plan decision 2).

Usage: python scripts/p3_product_depths.py

Development data only: the pilot and benchmark light-curve tables (the ADR
0005 test stars hold QLP alone and give no ratio). Writes
``<data>/campaigns/benchmark/product_depths.json`` and the per-transit table
``product_transit_depths.parquet`` beside it; changes no configuration.

1. Per-transit depths, every product present: the central depth (within a
   quarter duration of mid-transit) below a straight line fitted to the
   flux between 0.75 and max(3, 0.75 d / duration) durations from it,
   quality-0 cadences only. Transits: the Hawthorn et al. (2024) duo events
   (tc1, tc2), the hosts with an independent period from the alias check
   (every epoch in the data), and the benchmark TOIs (every epoch).
2. Same transit, same sector, two products: ratio to TESS-SPOC.
3. Cross-sector: each transit's depth over the star's TESS-SPOC mean depth,
   by product and QLP era (Sectors < 94, FIPHOT; >= 94, TGLC-based). The
   QLP < 94 cross-sector ratio is the control for sector-to-sector scatter.
4. Same sector flux scale: QLP and TGLC against TESS-SPOC, star variability
   in 2-h bins; slope sd(y)/sd(x) where the binned series correlate at
   r >= 0.9 (strong common signal, so noise barely biases the slope).

Intervals: 2.5-97.5 % of 2000 bootstrap resamples over stars (seed 20261116).
"""

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from golge.campaign.store import campaign_dir
from golge.catalog.known import read_table

SEED, BOOT = 20261116, 2000
ERA = 94
NEAR_DAYS = 2.0  # data within this many days of a transit are read
SAME_TRANSIT_DAYS = 0.1  # mid-times of one transit from two ephemerides
ROOTS = {"pilot": campaign_dir("pilot"), "benchmark": campaign_dir("benchmark")}


def _points(root: Path, tic: int) -> pd.DataFrame:
    path = root / "lightcurves" / f"tic{tic}_points.parquet"
    if not path.is_file():
        return pd.DataFrame()
    pts = pd.read_parquet(path)
    kept: pd.DataFrame = pts[(pts["quality"] == 0) & np.isfinite(pts["flux_norm"])]
    return kept


def _depth(t: np.ndarray, f: np.ndarray, mid: float, duration: float) -> tuple[float, float, int]:
    dt = t - mid
    reach = max(3.0 * duration, 0.75)
    inside = np.abs(dt) < 0.25 * duration
    out = (np.abs(dt) > 0.75 * duration) & (np.abs(dt) < reach)
    if inside.sum() < 3 or out.sum() < 10:  # noqa: PLR2004 - too few points for a depth
        return float("nan"), float("nan"), int(inside.sum())
    line = np.polyfit(dt[out], f[out], 1)
    base = np.polyval(line, dt[inside])
    resid = f[out] - np.polyval(line, dt[out])
    scatter = 1.4826 * float(np.median(np.abs(resid - np.median(resid))))
    depth = float(np.mean(base - f[inside]) / np.mean(base))
    return depth, scatter / np.sqrt(inside.sum()), int(inside.sum())


def _transits() -> list[dict[str, Any]]:
    """Return (tic, mid, duration_days, period or None, source) of the development transits."""
    out: list[dict[str, Any]] = []
    hawthorn = read_table("hawthorn2024")
    out.extend(
        {
            "tic_id": int(r["tic_id"]),
            "mid": float(r[key]),
            "duration": float(r["duration_hours"]) / 24,
            "period": None,
            "source": "hawthorn",
        }
        for r in hawthorn.to_dict("records")
        for key in ("tc1_btjd", "tc2_btjd")
        if np.isfinite(r[key])
    )
    bench = campaign_dir("benchmark")
    dev = pd.read_parquet(bench / "alias_devcheck_after.parquet")
    hd = hawthorn.set_index("hawthorn_id")
    out.extend(
        {
            "tic_id": int(r["tic_id"]),
            "mid": float(r["tc1_btjd"]),
            "duration": float(str(hd.loc[int(r["hawthorn_id"]), "duration_hours"])) / 24,
            "period": float(r["period_true"]),
            "source": "hawthorn period",
        }
        for r in dev.drop_duplicates(["tic_id", "period_true"]).to_dict("records")
    )
    results = pd.read_parquet(bench / "benchmark_results.parquet")
    tois = results[results["source"] == "toi"].drop_duplicates("tic_id")
    out.extend(
        {
            "tic_id": int(r["tic_id"]),
            "mid": float(r["epoch_btjd"]),
            "duration": float(r["duration_hours"]) / 24,
            "period": float(r["period_days"]),
            "source": "toi",
        }
        for r in tois.to_dict("records")
    )
    return out


def transit_depths() -> pd.DataFrame:
    """Return one row per (transit, product) with its depth."""
    rows = []
    for tr in _transits():
        pts = _points(ROOTS["benchmark"], tr["tic_id"])
        if pts.empty:
            continue
        mids = [tr["mid"]]
        if tr["period"]:
            p, t = tr["period"], pts["time_btjd"].to_numpy()
            mids = [
                tr["mid"] + n * p
                for n in range(
                    int(np.ceil((t.min() - tr["mid"]) / p)),
                    int(np.floor((t.max() - tr["mid"]) / p)) + 1,
                )
            ]
        for mid in mids:
            near = pts[np.abs(pts["time_btjd"] - mid) < NEAR_DAYS]
            for (product, sector), g in near.groupby(["source_product", "sector"]):
                d, e, n = _depth(
                    g["time_btjd"].to_numpy(), g["flux_norm"].to_numpy(), mid, tr["duration"]
                )
                if np.isfinite(d):
                    rows.append(
                        {
                            "tic_id": tr["tic_id"],
                            "source": tr["source"],
                            "mid": round(mid, 4),
                            "sector": int(sector),
                            "product": str(product),
                            "depth": d,
                            "depth_err": e,
                            "n_in": n,
                        }
                    )
    frame = pd.DataFrame(rows).sort_values(["tic_id", "product", "sector", "mid"])
    # One transit reached from two ephemerides (a Hawthorn tc and a period's
    # epoch) is counted once: the first of mid-times closer than SAME_TRANSIT_DAYS.
    keep: list[bool] = []
    last: dict[tuple[int, str, int], float] = {}
    for tic, product, sector, mid in zip(
        frame["tic_id"].astype(int).tolist(),
        frame["product"].astype(str).tolist(),
        frame["sector"].astype(int).tolist(),
        frame["mid"].astype(float).tolist(),
        strict=True,
    ):
        key = (tic, product, sector)
        if key in last and abs(mid - last[key]) < SAME_TRANSIT_DAYS:
            keep.append(False)
            continue
        last[key] = mid
        keep.append(True)
    return frame[keep].reset_index(drop=True)


def _boot(values: pd.Series, groups: pd.Series) -> dict[str, Any]:
    """Median ratio and a star-bootstrap interval of the median."""
    rng = np.random.default_rng(SEED)
    stars = groups.unique()
    if len(values) == 0:
        return {"n": 0}
    by = {s: values[groups == s].to_numpy() for s in stars}
    meds = []
    for _ in range(BOOT):
        pick = rng.choice(stars, size=len(stars), replace=True)
        meds.append(float(np.median(np.concatenate([by[s] for s in pick]))))
    return {
        "n": len(values),
        "n_stars": len(stars),
        "median": float(np.median(values)),
        "interval": [float(np.percentile(meds, 2.5)), float(np.percentile(meds, 97.5))],
    }


def same_transit(depths: pd.DataFrame) -> dict[str, Any]:
    """Ratios to TESS-SPOC within one transit and sector; depth over 3 sigma in both."""
    out: dict[str, Any] = {}
    good = depths[depths["depth"] > 3 * depths["depth_err"]]
    spoc = good[good["product"] == "TESS-SPOC"].set_index(["tic_id", "mid", "sector"])["depth"]
    for product in ("QLP", "TGLC"):
        other = good[good["product"] == product].set_index(["tic_id", "mid", "sector"])["depth"]
        joint = pd.concat([other.rename("x"), spoc.rename("s")], axis=1, join="inner")
        if joint.empty:
            out[product] = {"n": 0}
            continue
        ratio = (joint["x"] / joint["s"]).reset_index()
        ratio.columns = ["tic_id", "mid", "sector", "ratio"]
        for era, part in (
            ("<S94", ratio[ratio["sector"] < ERA]),
            ("S94+", ratio[ratio["sector"] >= ERA]),
        ):
            out[f"{product} {era}"] = _boot(part["ratio"], part["tic_id"])
    return out


def cross_sector(depths: pd.DataFrame) -> dict[str, Any]:
    """Each transit's depth over the star's mean TESS-SPOC depth (all sectors)."""
    good = depths[depths["depth"] > 3 * depths["depth_err"]]
    ref = good[good["product"] == "TESS-SPOC"].groupby("tic_id")["depth"].mean()
    out: dict[str, Any] = {}
    rows = good[good["tic_id"].isin(ref.index)].copy()
    rows["ratio"] = rows["depth"] / rows["tic_id"].map(ref)
    for product, era, sel in (
        ("TESS-SPOC", "all", rows["product"] == "TESS-SPOC"),
        ("QLP", "<S94", (rows["product"] == "QLP") & (rows["sector"] < ERA)),
        ("QLP", "S94+", (rows["product"] == "QLP") & (rows["sector"] >= ERA)),
        ("TGLC", "all", rows["product"] == "TGLC"),
    ):
        part = rows[sel]
        out[f"{product} {era}"] = _boot(part["ratio"], part["tic_id"])
        out[f"{product} {era}"]["stars"] = sorted(int(t) for t in part["tic_id"].unique())[:20]
    return out


def flux_scale() -> dict[str, Any]:
    """Same-sector variability slopes QLP/TESS-SPOC and TGLC/TESS-SPOC in 2-h bins (r >= 0.9)."""
    rows = []
    for name, root in ROOTS.items():
        for path in sorted((root / "lightcurves").glob("tic*_points.parquet")):
            pts = pd.read_parquet(path)
            pts = pts[(pts["quality"] == 0) & np.isfinite(pts["flux_norm"])]
            for sector, g in pts.groupby("sector"):
                prods = set(g["source_product"])
                if "TESS-SPOC" not in prods:
                    continue
                edges = np.arange(g["time_btjd"].min(), g["time_btjd"].max() + 1 / 12, 1 / 12)
                base = g[g["source_product"] == "TESS-SPOC"]
                b = base.groupby(np.digitize(base["time_btjd"], edges))["flux_norm"].median()
                for product in ("QLP", "TGLC"):
                    if product not in prods:
                        continue
                    o = g[g["source_product"] == product]
                    x = o.groupby(np.digitize(o["time_btjd"], edges))["flux_norm"].median()
                    joint = pd.concat([x.rename("x"), b.rename("s")], axis=1, join="inner").dropna()
                    if len(joint) < 50:  # noqa: PLR2004 - two days of bins
                        continue
                    r = float(np.corrcoef(joint["x"], joint["s"])[0, 1])
                    if r >= 0.9:  # noqa: PLR2004 - strong common signal (docstring)
                        rows.append(
                            {
                                "campaign": name,
                                "tic_id": int(path.name[3:].split("_")[0]),
                                "sector": int(sector),
                                "product": product,
                                "r": r,
                                "slope": float(joint["x"].std() / joint["s"].std()),
                            }
                        )
    frame = pd.DataFrame(rows)
    out: dict[str, Any] = {}
    for product in ("QLP", "TGLC"):
        part = frame[frame["product"] == product] if len(frame) else frame
        out[product] = _boot(part["slope"], part["tic_id"]) if len(part) else {"n": 0}
    return out


def main() -> None:
    """Measure and write the ratios."""
    depths = transit_depths()
    bench = campaign_dir("benchmark")
    depths.to_parquet(bench / "product_transit_depths.parquet", index=False)
    result = {
        "same_transit_ratio_to_tess_spoc": same_transit(depths),
        "cross_sector_ratio_to_star_tess_spoc_mean": cross_sector(depths),
        "same_sector_flux_scale_ratio_to_tess_spoc": flux_scale(),
        "n_transit_depths": len(depths),
    }
    (bench / "product_depths.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
