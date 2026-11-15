"""Apply the pre-registered background_k rule and count the new orbit boundaries (P3.0d).

Usage: python scripts/p3_background_k.py LIGHTCURVE_DIR

LIGHTCURVE_DIR holds the pilot tables rebuilt with the orbit identifier and
background columns (``golge reingest``). Writes
``<pilot>/background_k_report.json`` and prints:

- orbit boundaries: per pilot star-sector (as stitched for the search), the
  orbits found by the time-gap rule alone and by ``orbit_numbers``; how many
  star-sectors gain a boundary, per product, and how many QLP star-sectors
  have a gap longer than ``orbit_gap_days`` inside one ``ORBITID`` orbit
  (which the gap rule trimmed and the identifier rule no longer does);
- for each candidate k of ``configs/detrend.toml [masks]
  background_k_candidates``: (a) the fraction of pilot inverted-family null
  events at SNR >= background_event_snr in background excursions that k
  masks, and (b) per product, the median and 90th percentile over
  star-sectors of the fraction of cadences (passing the other masks) it
  removes; and the k the rule selects.

The rule itself is written in ``configs/detrend.toml``; this script only
applies it.
"""

import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from golge.campaign.store import campaign_dir
from golge.config import load_config
from golge.detrend.masks import (
    background_excursions,
    build_masks,
    orbit_ids,
    orbit_numbers,
    quality_mask,
)
from golge.search.stitch import StarLightCurve, load_star

ROOT = campaign_dir(load_config("selection")["sample"]["name"])


def _orbits(lc: StarLightCurve, gap: float) -> pd.DataFrame:
    new = orbit_numbers(lc.time, lc.sector, lc.orbit_id, gap)
    rows = []
    for sector in lc.sectors():
        members = lc.sector == sector
        old = orbit_ids(lc.time[members], gap)
        ids = lc.orbit_id[members] if lc.orbit_id is not None else None
        inner_gap = False
        if ids is not None and np.all(ids != -1):
            steps = np.diff(lc.time[members]) > gap
            inner_gap = bool(np.any(steps & (np.diff(ids) == 0)))
        rows.append(
            {
                "tic_id": lc.tic_id,
                "sector": sector,
                "product": str(lc.product[members][0]),
                "orbits_gap_rule": len(np.unique(old)),
                "orbits_new": len(np.unique(new[members])),
                "gap_inside_orbit_id": inner_gap,
            }
        )
    return pd.DataFrame(rows)


def _star(
    lc: StarLightCurve, events: pd.DataFrame, masks_cfg: dict[str, Any], ks: list[float]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    quality = quality_mask(lc, masks_cfg)
    other = build_masks(lc, {**masks_cfg, "background_mask": False}).good
    margin = float(masks_cfg["background_margin_hours"]) / 24.0
    by_k = {k: background_excursions(lc, ~quality, k, margin) for k in ks}
    # The excursions an event must fall in: the loosest candidate, no margin.
    loosest = background_excursions(lc, ~quality, min(ks))
    losses = []
    for sector in lc.sectors():
        members = lc.sector == sector
        base = members & other
        row = {"tic_id": lc.tic_id, "sector": sector, "product": str(lc.product[members][0])}
        for k in ks:
            row[f"loss_{k:g}"] = float((base & by_k[k]).sum() / max(int(base.sum()), 1))
        losses.append(row)
    hits = []
    for t0, sector in zip(events["t0_btjd"], events["sector"], strict=True):
        idx = np.flatnonzero(lc.sector == int(sector))
        if not idx.size:
            continue
        i = idx[np.argmin(np.abs(lc.time[idx] - float(t0)))]
        hits.append(
            {
                "tic_id": lc.tic_id,
                "sector": int(sector),
                "product": str(lc.product[i]),
                "in_excursion": bool(loosest[i]),
                **{f"masked_{k:g}": bool(by_k[k][i]) for k in ks},
            }
        )
    return losses, hits


def main() -> None:
    """Compute, print and write the report."""
    src = Path(sys.argv[1])
    masks_cfg = dict(load_config("detrend")["masks"])
    ks = sorted(float(k) for k in masks_cfg["background_k_candidates"])
    snr = float(masks_cfg["background_event_snr"])
    priority = load_config("search")["stitch"]["priority"]
    selection = pd.read_parquet(ROOT / "selection.parquet")
    tics = [int(t) for t in selection.loc[selection["selected"], "tic_id"]]
    gap = float(masks_cfg["orbit_gap_days"])
    orbit_rows, loss_rows, hit_rows = [], [], []
    for tic in tics:
        points = src / f"tic{tic}_points.parquet"
        if not points.is_file() or not pd.read_parquet(points, columns=["tic_id"]).shape[0]:
            continue
        lc = load_star(src, tic, priority)
        orbit_rows.append(_orbits(lc, gap))
        path = ROOT / "far" / "inverted" / f"tic{tic}_events.parquet"
        events = pd.read_parquet(path) if path.is_file() else pd.DataFrame()
        events = events[events["snr"] >= snr] if len(events) else events
        if not len(events):
            events = pd.DataFrame({"t0_btjd": [], "sector": []})
        star_losses, star_hits = _star(lc, events, masks_cfg, ks)
        loss_rows += star_losses
        hit_rows += star_hits
    orbits = pd.concat(orbit_rows, ignore_index=True)
    losses, hits = pd.DataFrame(loss_rows), pd.DataFrame(hit_rows)
    gained = orbits[orbits["orbits_new"] > orbits["orbits_gap_rule"]]
    report: dict[str, Any] = {
        "orbit_boundaries": {
            "star_sectors": len(orbits),
            "gain_a_boundary": len(gained),
            "gain_by_product": gained.groupby("product").size().to_dict(),
            "star_sectors_by_product": orbits.groupby("product").size().to_dict(),
            "qlp_gap_inside_orbit_id": int(orbits["gap_inside_orbit_id"].sum()),
        },
        "events": {"snr_min": snr, "family": "inverted", "total": len(hits)},
        "candidates": [],
    }
    excursion = hits[hits["in_excursion"]] if len(hits) else hits
    report["events"]["in_excursion"] = len(excursion)
    report["events"]["in_excursion_by_product"] = (
        excursion.groupby("product").size().to_dict() if len(excursion) else {}
    )
    chosen = None
    for k in ks:
        coverage = float(excursion[f"masked_{k:g}"].mean()) if len(excursion) else float("nan")
        by_product = {
            str(p): {
                "star_sectors": len(g),
                "median": float(g[f"loss_{k:g}"].median()),
                "p90": float(g[f"loss_{k:g}"].quantile(0.9)),
            }
            for p, g in losses.groupby("product")
        }
        ok_a = coverage >= float(masks_cfg["background_event_coverage"])
        ok_b = all(
            v["median"] <= float(masks_cfg["background_max_median_loss"])
            and v["p90"] <= float(masks_cfg["background_max_p90_loss"])
            for v in by_product.values()
        )
        report["candidates"].append(
            {
                "k": k,
                "event_coverage": coverage,
                "coverage_by_product": {
                    str(p): float(g[f"masked_{k:g}"].mean())
                    for p, g in excursion.groupby("product")
                }
                if len(excursion)
                else {},
                "loss_by_product": by_product,
                "meets_a": ok_a,
                "meets_b": ok_b,
            }
        )
        if ok_a and ok_b:
            chosen = k
    report["selected_k"] = chosen
    out = ROOT / "background_k_report.json"
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
