"""The depth and duration at which the search finds injected single events (synthetic).

Writes ``paper/injection_depth.json``. Run by hand (it reads every injection
search's TCE files, a few minutes); its output is committed and read by
numbers_table.py. Added after the third review, to compare with the gate's
post-mortem, which found real planets' single events at 0.82 of their archive
depth, a best trial duration of 0.81 of T14, and a noise 1.20 times the
white-noise expectation.

The injected single events are drawn again from their seeds, as in
rate_limit.single_sectors. For every one that a promoted single TCE of its own
injection run recovers (TCE mid-time within half the injected duration of
the epoch), the TCE's depth (masked pass), its search-pass depth and its
duration are compared with the injected model's depth at mid-transit and its
T14.
"""

import json
from datetime import UTC, datetime
from typing import Any

import numpy as np
import pandas as pd

import paperlib
import rate_limit
from golge.config import load_config
from golge.search.pipeline import _t14_max
from golge.validation.injection import Star, draw_grid, min_gap_days, signal_model, single_runs

OUT = paperlib.ROOTS["repo"]() / "paper" / "injection_depth.json"
LABEL = "exploratory, validation incomplete; synthetic; added after the third review"
MODEL_POINTS = 801


def recovered_singles() -> pd.DataFrame:
    """Return one row per injected single event recovered by a promoted single TCE."""
    root = rate_limit.INJECTION_ROOT.path
    cfg = load_config("validation")["injection"]
    detrend = load_config("detrend")
    inj = pd.read_parquet(rate_limit.INJECTION.path)
    singles = inj[inj["mode"] == "single"]
    tic = pd.read_parquet(root / "tic_params.parquet", columns=["ID", "rad", "mass"])
    tic["ID"] = tic["ID"].astype("int64")
    tic = tic[tic["ID"].isin(inj["tic_id"].unique())]
    radius_of = dict(zip(tic["ID"].astype(int), tic["rad"].astype(float), strict=True))
    mass_of = dict(zip(tic["ID"].astype(int), tic["mass"].astype(float), strict=True))
    t14_max = max(
        _t14_max({"radius_rsun": r, "mass_msun": m}, detrend["window"])
        for r, m in zip(tic["rad"], tic["mass"], strict=True)
        if np.isfinite(r) and np.isfinite(m)
    )
    gap = min_gap_days(cfg, detrend, t14_max)
    rows: list[dict[str, Any]] = []
    for star_id in sorted(int(x) for x in singles["tic_id"].unique()):
        points = pd.read_parquet(
            root / "lightcurves" / f"tic{star_id}_points.parquet",
            columns=["time_btjd", "sector", "source_product"],
        )
        time = points["time_btjd"].to_numpy(dtype=float)
        sector = points["sector"].to_numpy()
        spoc = set(points.loc[points["source_product"] == "TESS-SPOC", "sector"].astype(int))
        radius_cm = radius_of[star_id] * 6.957e10
        density = mass_of[star_id] * 1.98847e33 / (4 / 3 * np.pi * radius_cm**3)
        star = Star(star_id, time, density, (0.0, 0.0), None)
        rng = np.random.default_rng(int(cfg["seed"]) + star_id)
        draw_grid(star, cfg, rng)
        for index, run in enumerate(single_runs(star, cfg, gap, rng)):
            file = root / "search" / "injection" / f"inj-single-{index:02d}"
            file = file / f"tic{star_id}_tces.parquet"
            if not file.exists():
                continue
            tces = pd.read_parquet(
                file,
                columns=["kind", "t0_btjd", "depth", "search_depth", "duration_days", "promotion"],
            )
            promoted = tces["promotion"].astype(str)
            tces = tces[
                (tces["kind"] == "single")
                & promoted.str.contains("promoted")
                & ~promoted.str.contains("not")
            ]
            for injection in run:
                epoch = injection.epochs[0]
                hit = tces[np.abs(tces["t0_btjd"] - epoch) < injection.duration_days / 2]
                if hit.empty:
                    continue
                grid = np.linspace(
                    epoch - injection.duration_days, epoch + injection.duration_days, MODEL_POINTS
                )
                depth = 1.0 - float(signal_model(grid, injection).min())
                first = hit.iloc[0]
                rows.append(
                    {
                        "tic_id": star_id,
                        "spoc_sector": int(sector[int(np.argmin(np.abs(time - epoch)))]) in spoc,
                        "depth_ratio": float(first["depth"]) / depth,
                        "search_depth_ratio": float(first["search_depth"]) / depth,
                        "duration_ratio": float(first["duration_days"]) / injection.duration_days,
                    }
                )
    return pd.DataFrame(rows)


def main() -> None:
    """Write paper/injection_depth.json."""
    rows = recovered_singles()
    out: dict[str, Any] = {
        "label": LABEL,
        "written_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "recovered_singles": len(rows),
        "share_in_spoc_sectors": float(rows["spoc_sector"].mean()),
    }
    for key in ("depth_ratio", "search_depth_ratio", "duration_ratio"):
        out[key] = {
            "median": float(rows[key].median()),
            "quartiles": [float(rows[key].quantile(0.25)), float(rows[key].quantile(0.75))],
        }
    OUT.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
