"""ADR 0004 DIAGNOSTIC false-alarm report: QLP FAR with and without cotrending.

Usage: python scripts/p3_diag_far.py

DIAGNOSTIC ONLY. ADR 0004 stage 1 was not accepted (docs/decisions/0004);
these numbers are no acceptance decision and set no threshold.

Compares three sets of null searches of the pilot's QLP stars, each with the
same families, realizations and seeds:

- P2: the Phase 2 baseline (``<pilot>/far``, Phase 2 code);
- off: current code, cotrending off (``<cotrend>/diagnostic/off``), the
  control that separates cotrending from the code changes since Phase 2;
- on: current code with the diagnostic bases (stage 2 rules: SysRem, k = 9,
  200 stars; ``<cotrend>/diagnostic/on``).

Reports, at the SNR values of ``REPORT_SNR``:

- QLP single-event FAR per star-equivalent (adopted: larger family), with
  Poisson and star-bootstrap intervals, as ``golge far``;
- QLP duo FAR (pairs with both events in QLP), the same way;
- the cross-star flag counts (``star_flags.parquet``);
- the same split by the stage 1 class of each QLP star-sector's CCD-sector:
  minimum N measured, at the ladder ceiling, or not studied. Single events by
  their sector, per QLP star-sector-realization; duo pairs by the class of
  the worst of the star's QLP sectors (ceiling, then measured); flags per
  star-sector (max |r|).

Writes ``<cotrend>/diagnostic/diagnostic_far_report.json``. Missing arms are
reported as missing.
"""

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from golge.campaign.store import campaign_dir
from golge.config import load_config
from golge.search.far import rate_curve

PILOT = campaign_dir(load_config("selection")["sample"]["name"])
DIAG = campaign_dir("cotrend") / "diagnostic"
# Reporting points chosen by the operator (2026-11-04): 12 (near the lowest
# P2 thresholds), 20 (the provisional P2 QLP threshold), 40 (top of the grid).
REPORT_SNR = (12.0, 20.0, 40.0)
CLASSES = ("measured", "ceiling", "not_studied")
GRID_TOLERANCE = 1e-6


def _frames(directory: Path, suffix: str) -> pd.DataFrame:
    frames = []
    for path in sorted(directory.glob(f"tic*_{suffix}.parquet")):
        frame = pd.read_parquet(path)
        frame["tic_id"] = int(path.name.split("_")[0][3:])
        frames.append(frame)
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=["tic_id"])


def load_arm(root: Path, families: list[str]) -> dict[str, Any] | None:
    """Return the summaries, events and duo pairs of one arm, or None if absent."""
    if not all((root / "far" / f).is_dir() for f in families):
        return None
    arm: dict[str, Any] = {"summaries": {}, "events": {}, "pairs": {}}
    for family in families:
        arm["summaries"][family] = {
            int(s["tic_id"]): s
            for s in (
                json.loads(p.read_text(encoding="utf-8"))
                for p in (root / "far" / family).glob("tic*_summary.json")
            )
        }
        arm["events"][family] = _frames(root / "far" / family, "events")
        pairs = root / f"far_duo_pairs_{family}.parquet"
        arm["pairs"][family] = pd.read_parquet(pairs) if pairs.is_file() else None
    return arm


def _adopted(curves: list[pd.DataFrame]) -> list[dict[str, Any]]:
    both = pd.concat(curves, ignore_index=True)
    out = []
    for snr in REPORT_SNR:
        rows = both[(both["threshold"] - snr).abs() < GRID_TOLERANCE]
        row = rows.loc[rows["rate"].idxmax()]
        out.append(
            {
                "snr": snr,
                "family": str(row["family"]),
                "count": int(row["count"]),
                **{
                    k: float(row[k])
                    for k in ("rate", "poisson_lo", "poisson_hi", "boot_lo", "boot_hi")
                },
            }
        )
    return out


def single_and_duo(arm: dict[str, Any], stars: set[int], boot: int, seed: int) -> dict[str, Any]:
    """Return the adopted QLP single and QLP-QLP duo rates of one arm."""
    grid = np.array(REPORT_SNR)
    singles, duos = [], []
    for family, summaries in arm["summaries"].items():
        exposure = pd.Series(
            {t: s["realizations"] for t, s in summaries.items() if t in stars}, dtype=float
        )
        events = arm["events"][family]
        values = events[(events["product"] == "QLP") & events["tic_id"].isin(stars)]
        curve = rate_curve(values.rename(columns={"snr": "value"}), exposure, grid, boot, seed)
        singles.append(curve.assign(family=family))
        pairs = arm["pairs"][family]
        if pairs is not None:
            qq = pairs[(pairs["product_1"] == "QLP") & (pairs["product_2"] == "QLP")]
            duos.append(rate_curve(qq, exposure, grid, boot, seed).assign(family=family))
    return {
        "n_stars": len(stars & set(next(iter(arm["summaries"].values())))),
        "single": _adopted(singles),
        "duo_qlp_qlp": _adopted(duos) if duos else None,
    }


def _placements() -> pd.DataFrame:
    """Return (tic_id, sector, class, basis) for every pilot QLP star-sector."""
    from golge.cli import _qlp_sectors  # noqa: PLC0415

    priority = load_config("search")["stitch"]["priority"]
    minimum = json.loads((DIAG.parent / "stage1_report.json").read_text(encoding="utf-8"))[
        "minimum_stars_per_ccd_sector"
    ]
    bases_path = DIAG / "stage2" / "bases_report.parquet"
    bases = (
        {
            f"{int(a)}-{int(b)}-{int(c)}": bool(v)
            for a, b, c, v in pd.read_parquet(bases_path)[
                ["sector", "camera", "ccd", "basis"]
            ].to_numpy()
        }
        if bases_path.is_file()
        else {}
    )
    rows = []
    for star in pd.read_parquet(PILOT / "selection.parquet").to_dict("records"):
        tic = int(star["tic_id"])
        qlp = set(_qlp_sectors(PILOT, tic, priority))
        for sector, camera, ccd in star["observed_ccds"]:
            if int(sector) not in qlp:
                continue
            key = f"{int(sector)}-{int(camera)}-{int(ccd)}"
            cls = (
                "not_studied"
                if key not in minimum
                else ("measured" if minimum[key] is not None else "ceiling")
            )
            rows.append(
                {
                    "tic_id": tic,
                    "sector": int(sector),
                    "key": key,
                    "class": cls,
                    "basis": bases.get(key),
                }
            )
    return pd.DataFrame(rows)


def _boot_rate(counts: np.ndarray, exposure: np.ndarray, boot: int, seed: int) -> dict[str, float]:
    rng = np.random.default_rng(seed)
    total = float(exposure.sum())
    rate = float(counts.sum()) / total if total else float("nan")
    draws = []
    for _ in range(boot):
        pick = rng.integers(0, counts.size, counts.size)
        e = float(exposure[pick].sum())
        draws.append(float(counts[pick].sum()) / e if e else np.nan)
    lo, hi = np.nanpercentile(draws, [2.5, 97.5]) if draws else (np.nan, np.nan)
    return {
        "count": int(counts.sum()),
        "exposure": total,
        "rate": rate,
        "boot_lo": float(lo),
        "boot_hi": float(hi),
    }


def by_class(arm: dict[str, Any], places: pd.DataFrame, boot: int, seed: int) -> dict[str, Any]:
    """Return QLP single rates per star-sector-realization and duo rates by class."""
    out: dict[str, Any] = {}
    cls_of = {
        (int(t), int(s)): str(c)
        for t, s, c in zip(places["tic_id"], places["sector"], places["class"], strict=True)
    }
    # Duo pairs carry no sectors, so a star takes the class of its worst QLP
    # sector: ceiling if any, else measured if any, else not studied.
    star_cls = {
        int(str(t)): next(c for c in ("ceiling", "measured", "not_studied") if c in set(g["class"]))
        for t, g in places.groupby("tic_id")
    }
    for cls in CLASSES:
        n_sectors = places[places["class"] == cls].groupby("tic_id").size()
        entry: dict[str, Any] = {
            "star_sectors": int(n_sectors.sum()),
            "stars": int(n_sectors.size),
            "single": {},
            "duo_qlp_qlp": {},
        }
        for snr in REPORT_SNR:
            best: dict[str, float] | None = None
            for family, summaries in arm["summaries"].items():
                tics = [t for t in n_sectors.index if int(t) in summaries]
                reals = np.array([summaries[int(t)]["realizations"] for t in tics], dtype=float)
                exposure = reals * n_sectors.loc[tics].to_numpy(dtype=float)
                ev = arm["events"][family]
                ev = ev[(ev["product"] == "QLP") & (ev["snr"] >= snr)]
                keep = [
                    cls_of.get((int(a), int(b))) == cls
                    for a, b in zip(ev["tic_id"], ev["sector"], strict=True)
                ]
                hits = ev[keep].groupby("tic_id").size()
                counts = np.array([float(hits.get(t, 0)) for t in tics])
                result = {"family": family, **_boot_rate(counts, exposure, boot, seed)}
                if best is None or result["rate"] > best["rate"]:
                    best = result
            entry["single"][str(snr)] = best
            duo_best: dict[str, float] | None = None
            for family, summaries in arm["summaries"].items():
                pairs = arm["pairs"][family]
                if pairs is None:
                    continue
                tics = [t for t, c in star_cls.items() if c == cls and t in summaries]
                exposure = np.array([summaries[t]["realizations"] for t in tics], dtype=float)
                qq = pairs[(pairs["product_1"] == "QLP") & (pairs["product_2"] == "QLP")]
                hits = qq[qq["value"] >= snr].groupby("tic_id").size()
                counts = np.array([float(hits.get(t, 0)) for t in tics])
                result = {
                    "family": family,
                    "stars": len(tics),
                    **_boot_rate(counts, exposure, boot, seed),
                }
                if duo_best is None or result["rate"] > duo_best["rate"]:
                    duo_best = result
            entry["duo_qlp_qlp"][str(snr)] = duo_best
        out[cls] = entry
    return out


def flags(root: Path, places: pd.DataFrame, min_abs_r: float) -> dict[str, Any] | None:
    """Return the cross-star flag counts and the per-class star-sector correlations."""
    path = root / "star_flags.parquet"
    if not path.is_file():
        return None
    table = pd.read_parquet(path)
    corr = pd.read_parquet(root / "cross_star_correlations.parquet")
    corr = corr.merge(places[["tic_id", "sector", "class"]], on=["tic_id", "sector"], how="left")
    per_class = {
        cls: {
            "star_sectors": len(g),
            "above_min_abs_r": int((g["max_abs_r"] >= min_abs_r).sum()),
            "median_max_abs_r": float(g["max_abs_r"].median()),
        }
        for cls, g in corr.groupby("class")
    }
    return {
        "stars_tested": len(table),
        "stars_flagged": int(table["cross_star_flag"].sum()),
        "star_sectors_tested": len(corr),
        "median_max_abs_r": float(corr["max_abs_r"].median()),
        "by_class": per_class,
    }


def main() -> None:
    """Compute, print and write the diagnostic report."""
    far_cfg = load_config("search")["far"]
    families = list(far_cfg["families"])
    boot, seed = int(far_cfg["bootstrap"]), int(far_cfg["seed"])
    min_abs_r = float(load_config("search")["cross_star"]["min_abs_r"])
    places = _placements()
    stars = {int(t) for t in places["tic_id"]}
    roots = {"P2": PILOT, "off": DIAG / "off", "on": DIAG / "on"}
    report: dict[str, Any] = {
        "DIAGNOSTIC": "ADR 0004 diagnostic; not an acceptance decision; sets no threshold",
        "report_snr": list(REPORT_SNR),
        "qlp_stars": len(stars),
        "star_sectors_by_class": places["class"].value_counts().to_dict(),
        "star_sectors_without_basis": int((places["basis"] == False).sum()),  # noqa: E712
        "arms": {},
    }
    for name, root in roots.items():
        arm = load_arm(root, families)
        entry: dict[str, Any] = {"flags": flags(root, places, min_abs_r)}
        if arm is None:
            entry["far"] = "missing"
        else:
            entry["far"] = single_and_duo(arm, stars, boot, seed)
            entry["by_class"] = by_class(arm, places, boot, seed)
        report["arms"][name] = entry
    DIAG.mkdir(parents=True, exist_ok=True)
    (DIAG / "diagnostic_far_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("DIAGNOSTIC (ADR 0004): not an acceptance decision; sets no threshold")
    for name, entry in report["arms"].items():
        far = entry["far"]
        if far == "missing":
            print(f"{name}: FAR missing")
        else:
            for kind in ("single", "duo_qlp_qlp"):
                for row in far[kind] or []:
                    print(
                        f"{name:3s} {kind:11s} SNR {row['snr']:4.1f}: {row['rate']:.4f} "
                        f"boot [{row['boot_lo']:.4f}, {row['boot_hi']:.4f}] "
                        f"poisson [{row['poisson_lo']:.4f}, {row['poisson_hi']:.4f}] "
                        f"n={row['count']}"
                    )
        fl = entry["flags"]
        if fl:
            print(f"{name:3s} flags: {fl['stars_flagged']} of {fl['stars_tested']} stars flagged")


if __name__ == "__main__":
    main()
