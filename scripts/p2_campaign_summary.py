"""Pilot search summary: TCE counts by kind and Tmag bin, and wall time per step.

Usage: python scripts/p2_campaign_summary.py

Reads the observed search outputs after the output consistency check. TCEs
are the rows of ``tic*_tces.parquet`` (per-product thresholds of
configs/search.toml); detections and duo candidates are the records kept
down to ``detection_floor_snr``.
"""

import json

import pandas as pd

from golge.campaign.consistency import check_outputs, summary_records
from golge.campaign.store import campaign_dir
from golge.config import load_config

ROOT = campaign_dir(load_config("selection")["sample"]["name"])


def main() -> None:
    """Print the counts and timings."""
    base = ROOT / "search" / "observed"
    digest, run_id = check_outputs(summary_records([base]), (ROOT.name, "search"))
    print(f"consistency: config {digest[:12]}, run {run_id}")
    selection = pd.read_parquet(ROOT / "selection.parquet").set_index("tic_id")
    rows, times = [], []
    for path in sorted(base.glob("tic*_summary.json")):
        summary = json.loads(path.read_text(encoding="utf-8"))
        tic = int(summary["tic_id"])
        tces = pd.read_parquet(base / f"tic{tic}_tces.parquet")
        counts = tces["kind"].value_counts().to_dict() if len(tces) else {}
        rows.append(
            {
                "tic_id": tic,
                "tmag_bin": int(str(selection.loc[tic, "tmag_bin"])),
                "single": int(counts.get("single", 0)),
                "duo": int(counts.get("duo", 0)),
                "periodic": int(counts.get("periodic", 0)),
                "detections": int(summary["n_detections"]),
                "duo_candidates": int(summary["n_duo_candidates"]),
            }
        )
        times.append({"tic_id": tic, **summary["seconds"]})
    frame = pd.DataFrame(rows)
    edges = load_config("selection")["sample"]["tmag_bins"]
    labels = {i: f"{edges[i]}-{edges[i + 1]}" for i in range(len(edges) - 1)}
    table = frame.groupby("tmag_bin").agg(
        stars=("tic_id", "size"),
        single=("single", "sum"),
        duo=("duo", "sum"),
        periodic=("periodic", "sum"),
        detections=("detections", "sum"),
        duo_candidates=("duo_candidates", "sum"),
        stars_with_tce=("single", lambda s: int((s > 0).sum())),
    )
    table.index = [labels.get(int(i), str(i)) for i in table.index]
    table.loc["all"] = table.sum()
    print("\nTCEs by kind and Tmag bin (searched stars only)")
    print(table.to_string())
    timing = pd.DataFrame(times).drop(columns=["tic_id"])
    print("\nWall time per star and step (s)")
    print(
        timing.describe(percentiles=[0.5, 0.9])
        .loc[["mean", "50%", "90%", "max"]]
        .round(2)
        .to_string()
    )
    print(f"\ntotal CPU-side seconds: {timing['total'].sum():.0f} over {len(timing)} stars")
    frame.to_parquet(ROOT / "pilot_tce_counts.parquet", index=False)


if __name__ == "__main__":
    main()
