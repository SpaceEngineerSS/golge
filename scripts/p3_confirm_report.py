"""Apply the pre-registered acceptance of ADR 0005 and write its report.

Usage: python scripts/p3_confirm_report.py

Reads the two arms of the confirmatory test (``<confirm>/off`` and
``<confirm>/on``), the per-CCD-sector retention report
(``<confirm>/bases_report.parquet``) and the test-star selection, and applies
``configs/cotrend.toml [confirm.gate]`` exactly as ADR 0005 states it:

- (a) retention: CCD-sectors over the per-CCD-sector limit are uncotrended
  and flagged; more than ``max_failed_fraction`` of the measured ones fails
  the test; CCD-sectors whose retention is not measurable are uncotrended,
  flagged and counted on neither side, and more than
  ``max_not_measurable_fraction`` of them makes the test inconclusive;
- (b) QLP single events at ``single_snr``: the on-arm upper star-bootstrap
  bound below the off-arm lower bound, on all test stars and on the stars
  outside ``excluded_group``; a stratum with no false-alarm rate to remove
  is inconclusive;
- (c) QLP-QLP duos at each ``duo_snr``: the on-arm rate at most the off-arm
  upper bound.

Rates follow ``golge far``: per star-equivalent, star bootstrap with the
``[far]`` resamples and seed, adopted rate the larger of the two families.
Writes ``<confirm>/confirm_report.json``. Exit code: 0 pass, 3 fail,
4 inconclusive.
"""

import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from golge.campaign.store import campaign_dir
from golge.config import load_config
from golge.cotrend.confirm import (
    adopted_rates,
    duo_gate,
    retention_gate,
    single_gate,
    verdict,
)
from golge.search.far import rate_curve

EXIT = {"pass": 0, "fail": 3, "inconclusive": 4}


def _frames(directory: Path, suffix: str) -> pd.DataFrame:
    frames = []
    for path in sorted(directory.glob(f"tic*_{suffix}.parquet")):
        frame = pd.read_parquet(path)
        frame["tic_id"] = int(path.name.split("_")[0][3:])
        frames.append(frame)
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=["tic_id"])


def _arm(root: Path, families: list[str]) -> dict[str, Any]:
    arm: dict[str, Any] = {"realizations": {}, "events": {}, "pairs": {}}
    for family in families:
        arm["realizations"][family] = {
            int(s["tic_id"]): float(s["realizations"])
            for s in (
                json.loads(p.read_text(encoding="utf-8"))
                for p in (root / "far" / family).glob("tic*_summary.json")
            )
        }
        events = _frames(root / "far" / family, "events")
        arm["events"][family] = events[events["product"] == "QLP"] if len(events) else events
        pairs = pd.read_parquet(root / f"far_duo_pairs_{family}.parquet")
        arm["pairs"][family] = pairs[(pairs["product_1"] == "QLP") & (pairs["product_2"] == "QLP")]
    return arm


def _rates(
    arm: dict[str, Any], stars: set[int], kind: str, snrs: list[float], far: dict[str, Any]
) -> dict[float, dict[str, Any]]:
    curves = []
    for family, reals in arm["realizations"].items():
        exposure = pd.Series({t: r for t, r in reals.items() if t in stars}, dtype=float)
        table = arm["events"][family] if kind == "single" else arm["pairs"][family]
        values = table[table["tic_id"].isin(stars)]
        if kind == "single":
            values = values.rename(columns={"snr": "value"})
        curve = rate_curve(
            values, exposure, np.array(snrs), int(far["bootstrap"]), int(far["seed"])
        )
        curves.append(curve.assign(family=family))
    return adopted_rates(curves, snrs)


def _retention(path: Path, cfg: dict[str, Any]) -> dict[str, Any]:
    report = pd.read_parquet(path)
    return {
        **retention_gate(report, cfg),
        "cotrended": int(report["basis"].sum()),
        "per_ccd_sector": json.loads(report.to_json(orient="records")),
    }


def _flags(root: Path) -> dict[str, Any]:
    path = root / "star_flags.parquet"
    if not path.is_file():
        return {"missing": True}
    flags = pd.read_parquet(path)
    return {
        "stars_tested": len(flags),
        "stars_flagged": int(flags["cross_star_flag"].sum()),
        "median_max_abs_r": float(flags["max_abs_r"].median()),
    }


def _periodic(root: Path, sde: float) -> dict[str, Any]:
    curve = pd.read_parquet(root / "far_periodic.parquet")
    at = curve[(curve["threshold"] - sde).abs() < 0.05]  # noqa: PLR2004
    row = at.loc[at["rate"].idxmax()]
    return {
        "sde": sde,
        "family": str(row["family"]),
        **{k: float(row[k]) for k in ("rate", "boot_lo", "boot_hi")},
    }


def main() -> None:
    """Compute the gates, write the report and exit with the verdict's code."""
    cotrend = load_config("cotrend")
    cfg, gate_cfg = cotrend["confirm"], cotrend["confirm"]["gate"]
    search = load_config("search")
    far = search["far"]
    families = list(far["families"])
    out = campaign_dir("cotrend") / str(cfg["directory"])
    retention = _retention(out / "bases_report.parquet", cfg)
    if retention["inconclusive"]:
        stopped = {
            "adr": "0005",
            "verdict": "inconclusive",
            "reason": "retention not measurable in more than half of the CCD-sectors",
            "gate_a_retention": retention,
        }
        (out / "confirm_report.json").write_text(json.dumps(stopped, indent=2), encoding="utf-8")
        print("ADR 0005 verdict: inconclusive")
        sys.exit(EXIT["inconclusive"])
    selection = pd.read_parquet(out / "stars" / "selection.parquet")
    group = dict(zip(selection["tic_id"].astype(int), selection["group"].astype(str), strict=True))
    arms = {name: _arm(out / name, families) for name in ("off", "on")}
    searched = set(arms["off"]["realizations"][families[0]]) & set(
        arms["on"]["realizations"][families[0]]
    )
    strata = {
        "all": searched,
        f"outside_{gate_cfg['excluded_group']}": {
            t for t in searched if group[t] != str(gate_cfg["excluded_group"])
        },
    }
    single_snr = float(gate_cfg["single_snr"])
    duo_snrs = [float(s) for s in gate_cfg["duo_snr"]]
    report_snr = sorted({*(float(s) for s in gate_cfg["report_snr"]), single_snr, *duo_snrs})
    target = float(far["target_per_star"])
    single: dict[str, Any] = {}
    single_results: dict[str, str] = {}
    for name, stars in strata.items():
        rates = {arm: _rates(arms[arm], stars, "single", report_snr, far) for arm in arms}
        result = single_gate(rates["off"][single_snr], rates["on"][single_snr], target)
        single_results[name] = result
        single[name] = {
            "stars": len(stars),
            "gate_b": result
            if result != "inconclusive"
            else "inconclusive: no false-alarm rate to remove",
            **{arm: {f"{k:g}": v for k, v in r.items()} for arm, r in rates.items()},
        }
    duo_rates = {arm: _rates(arms[arm], searched, "duo", report_snr, far) for arm in arms}
    duo_results = {s: duo_gate(duo_rates["off"][s], duo_rates["on"][s]) for s in duo_snrs}
    decided = verdict(retention_ok=retention["passed"], singles=single_results, duos=duo_results)
    groups = {
        name: {
            arm: _rates(
                arms[arm], {t for t in searched if group[t] == name}, "single", [single_snr], far
            )[single_snr]
            for arm in arms
        }
        for name in sorted(set(group.values()))
    }
    report = {
        "adr": "0005",
        "verdict": decided,
        "gate_a_retention": retention,
        "gate_b_single": single,
        "gate_c_duo": {
            "results": {f"{s:g}": ok for s, ok in duo_results.items()},
            **{arm: {f"{k:g}": v for k, v in r.items()} for arm, r in duo_rates.items()},
        },
        "reported_single_by_group": groups,
        "reported_flags": {arm: _flags(out / arm) for arm in arms},
        "reported_periodic": {
            arm: _periodic(out / arm, float(search["periodic"]["sde_threshold"])) for arm in arms
        },
        "test_stars_searched": len(searched),
        "synthetic_in_retention_only": True,
    }
    (out / "confirm_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("verdict", "test_stars_searched")}, indent=2))
    print(f"ADR 0005 verdict: {decided}")
    sys.exit(EXIT[decided])


if __name__ == "__main__":
    main()
