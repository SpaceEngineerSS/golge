"""Development check of duo alias pruning on Hawthorn hosts with known periods.

Usage:
    python scripts/p3_alias_devcheck.py before
    python scripts/p3_alias_devcheck.py after

Ground truth: Hawthorn et al. (2024) hosts whose period is known independently
of their two events: TOIs with TFOPWG disposition CP or KP and a period
(ExoFOP), and NASA Exoplanet Archive confirmed objects (pscomppars). A period
is used only when the event separation is an integer multiple of it (within
ALIAS_TOLERANCE), i.e. when it is one of the duo's aliases; other periods
(another object in the system, or a different signal) are listed and left
out. This is a development check on development data, not the gate.

- ``before``: from the current benchmark outputs (Phase 2 pruning), whether
  the true alias n survives; written to alias_devcheck_before.parquet.
- ``after``: the same from the rerun with timing-tolerant pruning, plus every
  pruned alias's pruning epochs and their sectors. An alias other than the
  true one pruned by an epoch in Sector 56 or later is counted as a correct
  pruning by data later than Hawthorn et al. used.
"""

import sys
from typing import Any

import numpy as np
import pandas as pd

from golge.campaign.store import campaign_dir
from golge.catalog.known import read_table
from golge.config import load_config
from golge.search.pipeline import sector_spans_btjd

ROOT = campaign_dir("benchmark")
ALIAS_TOLERANCE = 0.05
LATER_SECTOR = 56
SEARCH_PASS = "search"  # noqa: S105 - a pass label, not a secret


def truth() -> pd.DataFrame:
    """Return Hawthorn hosts with an independent period that is an alias of the pair."""
    hawthorn = read_table("hawthorn2024")
    tois = read_table("exofop_toi")
    nea = read_table("nea_pscomppars")
    nea = nea.assign(
        tic=pd.to_numeric(nea["tic_id"].astype(str).str.replace("TIC ", ""), errors="coerce")
    )
    rows = []
    for raw in hawthorn.to_dict("records"):
        host: dict[str, Any] = {str(k): v for k, v in raw.items()}
        gap = float(host["tc2_btjd"]) - float(host["tc1_btjd"])
        found = []
        toi = tois[
            (tois["TIC ID"] == host["tic_id"]) & tois["TFOPWG Disposition"].isin(["CP", "KP"])
        ]
        found += [
            (float(p), f"TOI {t} ({d})")
            for p, t, d in zip(
                toi["Period (days)"], toi["TOI"], toi["TFOPWG Disposition"], strict=True
            )
            if float(p) > 0
        ]
        conf = nea[nea["tic"] == host["tic_id"]]
        found += [
            (float(p), f"archive {n}")
            for p, n in zip(conf["pl_orbper"], conf["pl_name"], strict=True)
            if np.isfinite(p)
        ]
        for period, source in found:
            ratio = gap / period
            n = round(ratio)
            rows.append(
                {
                    "hawthorn_id": int(host["hawthorn_id"]),
                    "tic_id": int(host["tic_id"]),
                    "tc1_btjd": float(host["tc1_btjd"]),
                    "tc2_btjd": float(host["tc2_btjd"]),
                    "period_true": period,
                    "source": source,
                    "gap_over_period": ratio,
                    "n_true": int(n),
                    "is_alias": bool(n >= 1 and abs(ratio - n) < ALIAS_TOLERANCE),
                }
            )
    return pd.DataFrame(rows).drop_duplicates(["tic_id", "n_true", "is_alias"])


def _duo(tic: int, tc1: float, tc2: float) -> dict[str, object] | None:
    path = ROOT / "search" / "observed" / f"tic{tic}_duo_candidates.parquet"
    if not path.is_file():
        return None
    duos = pd.read_parquet(path)
    tol = float(load_config("search")["benchmark"]["tc_tolerance_days"])
    hit = duos[(abs(duos["t0_btjd"] - tc1) <= tol) & (abs(duos["t0_2_btjd"] - tc2) <= tol)]
    return {str(k): v for k, v in hit.iloc[0].to_dict().items()} if len(hit) else None


def _sector_of(t: float, spans: dict[int, tuple[float, float]]) -> int | None:
    return next((s for s, (a, b) in spans.items() if a <= t <= b), None)


def main() -> None:
    """Write and print the check for the requested stage."""
    stage = sys.argv[1]
    table = truth()
    spans = sector_spans_btjd(load_config("tess_sectors"))
    rows = []
    for row in table[table["is_alias"]].to_dict("records"):
        duo = _duo(int(row["tic_id"]), float(row["tc1_btjd"]), float(row["tc2_btjd"]))
        record = {**row, "duo_found": duo is not None}
        if duo is not None:
            aliases: list[Any] = list(duo["aliases"])  # type: ignore[call-overload]
            alive = {int(a["n"]) for a in aliases if not a["pruned"]}
            record.update(
                {
                    "n_aliases": len(aliases),
                    "n_surviving": len(alive),
                    "true_alias_survives": int(row["n_true"]) in alive,
                }
            )
            if stage == "after":
                record.update(_pruning_detail(duo, int(row["n_true"]), spans))
        rows.append(record)
    out = pd.DataFrame(rows)
    out.to_parquet(ROOT / f"alias_devcheck_{stage}.parquet", index=False)
    pd.set_option("display.width", 250)
    print("Hawthorn hosts with an independent period:")
    print(table.round(3).to_string(index=False))
    print(f"\n{stage}:")
    print(
        out.drop(columns=["tc1_btjd", "tc2_btjd"], errors="ignore").round(3).to_string(index=False)
    )


def _pruning_detail(
    duo: dict[str, object], n_true: int, spans: dict[int, tuple[float, float]]
) -> dict[str, object]:
    """Recompute the pruning epochs of every pruned alias and their sectors."""
    from golge.campaign.consistency import check_outputs, summary_records  # noqa: PLC0415
    from golge.detrend.masks import build_masks  # noqa: PLC0415
    from golge.detrend.window import windows_by_duration  # noqa: PLC0415
    from golge.search.aliases import epoch_outcomes  # noqa: PLC0415
    from golge.search.noise import red_noise, robust_sigma  # noqa: PLC0415
    from golge.search.pipeline import search_pass  # noqa: PLC0415
    from golge.search.stitch import load_star  # noqa: PLC0415
    from golge.search.veto import intervals_for  # noqa: PLC0415

    check_outputs(summary_records([ROOT / "search" / "observed"]), (ROOT.name, "search"))
    tic = int(str(duo["tic_id"]))
    cfg_d, cfg_s = load_config("detrend"), load_config("search")
    detections = pd.read_parquet(ROOT / "search" / "observed" / f"tic{tic}_detections.parquet")
    search = [m for m in duo["event_measurements"] if m["pass"] == SEARCH_PASS]  # type: ignore[attr-defined]
    duration = float(np.mean([m["duration_days"] for m in search]))
    depth = float(np.mean([m["depth"] for m in search]))
    t1, t2 = float(str(duo["t0_btjd"])), float(str(duo["t0_2_btjd"]))
    errs = []
    for t in (t1, t2):
        near = detections.iloc[(detections["masked_t0_btjd"] - t).abs().argsort()[:1]]
        errs.append(float(near["masked_t0_err_days"].iloc[0]))
    lc = load_star(ROOT / "lightcurves", tic, cfg_s["stitch"]["priority"])
    selection = pd.read_parquet(ROOT / "selection.parquet").set_index("tic_id")
    placements: Any = selection.loc[tic, "observed_ccds"]
    ccds = [tuple(int(v) for v in c) for c in placements]
    veto = intervals_for(pd.read_parquet(ROOT / "veto_intervals.parquet"), ccds)
    good = build_masks(lc, cfg_d["masks"], cfg_d["outliers"], veto).good
    windows = windows_by_duration([duration], lc.product_by_sector(), cfg_d["window"])
    flux = search_pass(lc, good, windows)[0]
    finite = np.isfinite(flux)
    t_good, resid = lc.time[finite], flux[finite] - 1.0
    data = (t_good, resid, lc.cadence_s[finite] / 86400.0)
    sigma_w = robust_sigma(resid)
    noise = (sigma_w, float(red_noise(t_good, resid, duration, sigma_w)))
    later_correct, early_correct, true_pruned_by = 0, 0, []
    for alias in duo["aliases"]:  # type: ignore[attr-defined]
        if not alias["pruned"]:
            continue
        n = int(alias["n"])
        epochs = epoch_outcomes(
            data, ((t1, t2), (errs[0], errs[1])), n, ((duration, depth), noise), cfg_s["aliases"]
        )
        sectors = [_sector_of(t, spans) for _, t, _, outcome in epochs if outcome == "prunes"]
        later = any(s is not None and s >= LATER_SECTOR for s in sectors)
        if n == n_true:
            true_pruned_by = sectors
        elif later:
            later_correct += 1
        else:
            early_correct += 1
    return {
        "false_aliases_pruned_by_later_data": later_correct,
        "false_aliases_pruned_by_earlier_data_only": early_correct,
        "true_alias_pruned_by_sectors": str(true_pruned_by),
    }


if __name__ == "__main__":
    main()
