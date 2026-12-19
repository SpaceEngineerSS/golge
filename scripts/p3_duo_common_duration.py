"""Duo depth test at a common trial duration: re-measurement, scatter, thresholds (2026-12-01).

Usage:
    python scripts/p3_duo_common_duration.py remeasure {injection|pilot|off} [--workers N]
    python scripts/p3_duo_common_duration.py report

Design correction before the first gate fold 1 search (ADR 0001, operator
instruction of 2026-12-01; docs/reports/open-questions.md, "Duo gap"): the
duo depth test compared two events' depths at each one's own trial duration,
with errors that hold noise only. It now compares them at one common trial
duration (``golge.search.duo.pair_events``, ``[duo] depth_at_common_duration``).

``remeasure`` adds each stored detection's masked-pass box at every trial
duration near its own (``golge.search.remeasure``; nothing is searched), for

- ``injection``: the corrected duo injection jobs (synthetic; development),
  into ``<injection>/duo_trials/<variant>/``;
- ``pilot``: the pilot null runs of both families, into
  ``<pilot>/far_trials/<family>/``;
- ``off``: the null runs of the ADR 0005 off arm (uncotrended QLP), into
  ``<confirm>/off/far_trials/<family>/``.

Each output is the stored detections table with ``masked_trials`` and
``reproduced`` (the best box equals the stored masked-pass measurement).
Resumable: a star whose output exists is skipped.

``report`` reads those and prints, and writes to
``<pilot>/duo_common_duration.json``:

1. the scatter between the two events of one injected planet at the common
   duration, per pair of depth-scale keys: the robust sigma of the log depth
   ratio (``[duo] same_product_depth_frac`` is set from it);
2. the null duo pairs and the duo thresholds per product, before (the rule
   and configuration as they were) and after (the configuration as it is
   now), by the procedure of ``scripts/p3_thresholds.py``: the per-product
   target, the adopted family the one with the higher rate at each
   threshold, the lowest threshold at or below the target; pilot runs for
   the cotrended thresholds, the off arm for uncotrended QLP;
3. duo completeness of the injections per product pair, before and after: a
   pair of the two injected events that passes pairing and the duo
   thresholds (every such pair became a promoted duo TCE; open-questions).

It changes no configuration.
"""

import argparse
import ctypes
import json
import os
import sys
from multiprocessing import Pool
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

OLD_KEYS = ("depth_at_common_duration", "same_product_depth_frac")
# The thresholds in force before the correction (configs/search.toml at f8bf40e).
OLD_THRESHOLDS = {"TESS-SPOC": 11.2, "QLP": 16.7, "TGLC": 11.2, "QLP uncotrended": 50.6}
SNR_GRID = np.round(np.arange(5.0, 60.01, 0.1), 2)
OFF_TARGET = 0.008989898989898989  # the pilot's per-product target ([uncotrended] rationale)
PRODUCTS = ("TESS-SPOC", "QLP", "TGLC")


def _idle() -> None:
    os.environ.update(
        dict.fromkeys(("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"), "1")
    )
    if sys.platform == "win32":
        ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x40)


def _one(task: tuple[str, dict[str, Any], str, str]) -> str:
    """Measure one star's stored detections again; return a one-line outcome."""
    _idle()
    from golge.search.remeasure import null_trials, observed_trials  # noqa: PLC0415

    kind, job, source, target = task
    out = Path(target)
    if out.is_file():
        return f"skip {out.name}"
    detections = pd.read_parquet(source)
    measure = observed_trials if kind == "injection" else null_trials
    table = measure(job, detections)
    out.parent.mkdir(parents=True, exist_ok=True)
    partial = out.with_name(out.name + ".partial")
    table.to_parquet(partial, index=False)
    partial.replace(out)
    checked = table["reproduced"].dropna()
    return f"{out.parent.name}/{out.name}: {len(table)} rows, {int(checked.sum())}/{len(checked)}"


def _tasks(which: str) -> list[tuple[str, dict[str, Any], str, str]]:
    from golge.campaign.jobs import search_jobs  # noqa: PLC0415
    from golge.campaign.store import campaign_dir  # noqa: PLC0415
    from golge.cli import (  # noqa: PLC0415
        _confirm_jobs,
        _confirm_root,
        _injection_jobs,
        _injection_root,
        _selected,
    )
    from golge.config import load_config  # noqa: PLC0415
    from golge.validation.injection import DUO_ON_DATA  # noqa: PLC0415

    tasks = []
    if which == "injection":
        root = _injection_root()
        for job in _injection_jobs(root)[0]:
            variant = str(job["variant"])
            if not variant.startswith(DUO_ON_DATA):
                continue
            name = f"tic{int(job['tic_id'])}_detections.parquet"
            source = Path(str(job["out_dir"])) / name
            if source.is_file():
                tasks.append(
                    ("injection", dict(job), str(source), str(root / "duo_trials" / variant / name))
                )
        return tasks
    families = list(load_config("search")["far"]["families"])
    if which == "pilot":
        root = campaign_dir(load_config("selection")["sample"]["name"])
        jobs = search_jobs(root, _selected(root), families, step="far")
    else:
        root = _confirm_root() / "off"
        jobs = _confirm_jobs("off", "far", families)[1]
    for base in jobs:
        family = str(base["variant"])
        job = {**base, "seed": int(base["seed"]) + 7919 * families.index(family)}  # as _run_far
        name = f"tic{int(job['tic_id'])}_detections.parquet"
        source = root / "far" / family / name
        if source.is_file():
            tasks.append(("null", job, str(source), str(root / "far_trials" / family / name)))
    return tasks


def remeasure(which: str, workers: int) -> None:
    """Run the re-measurement of one set, in ``workers`` processes."""
    tasks = _tasks(which)
    print(f"{len(tasks)} stars or jobs", flush=True)
    with Pool(workers) as pool:
        for count, line in enumerate(pool.imap_unordered(_one, tasks), start=1):
            print(f"{count}/{len(tasks)} {line}", flush=True)
    print("### DONE", flush=True)


def _old(duo_cfg: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in duo_cfg.items() if k not in OLD_KEYS}


def _null_frames(root: Path, family: str) -> pd.DataFrame:
    frames = []
    for path in sorted((root / "far_trials" / family).glob("tic*_detections.parquet")):
        frame = pd.read_parquet(path)
        frame["tic_id"] = int(path.name.split("_")[0][3:])
        frames.append(frame)
    return pd.concat(frames, ignore_index=True)


def _threshold(curves: pd.DataFrame, target: float) -> dict[str, Any]:
    """Return the threshold of scripts/p3_thresholds.py from the families' curves."""
    curves = curves.dropna(subset=["rate"])
    if curves.empty:
        return {"threshold": None, "no_data": True}
    adopted = curves.loc[curves.groupby("threshold")["rate"].idxmax()].set_index("threshold")
    passing = adopted[adopted["rate"] <= target]
    if passing.empty:
        return {"threshold": None}
    value = float(passing.index.min())
    row = adopted.loc[value]
    return {
        "threshold": value,
        **{k: float(row[k]) for k in ("rate", "boot_lo", "boot_hi")},
        "family": str(row["family"]),
    }


def _rate_at(curves: pd.DataFrame, threshold: float) -> float | None:
    """Return the adopted (higher-family) rate at a threshold of the grid."""
    at = curves[np.isclose(curves["threshold"], threshold)].dropna(subset=["rate"])
    return float(at["rate"].max()) if len(at) else None


def null_thresholds(root: Path, target: float | None) -> dict[str, Any]:
    """Return the null duo pairs and thresholds of one run, before and after."""
    from golge.config import load_config  # noqa: PLC0415
    from golge.search.far import duo_pairs, product_targets, rate_curve  # noqa: PLC0415

    search = load_config("search")
    far_cfg = search["far"]
    from_sector = int(load_config("products")["qlp"]["tglc_photometry_from_sector"])
    families = list(far_cfg["families"])
    summaries = {
        int(json.loads(p.read_text(encoding="utf-8"))["tic_id"]): json.loads(
            p.read_text(encoding="utf-8")
        )
        for p in (root / "far" / families[0]).glob("tic*_summary.json")
    }
    products = {t: s["products_searched"] for t, s in summaries.items()}
    season_of = {
        t: {int(k): int(v) for k, v in s["season_of"].items()} for t, s in summaries.items()
    }
    goal = (
        target
        if target is not None
        else product_targets(products, float(far_cfg["target_per_star"]))
    )
    boot, seed = int(far_cfg["bootstrap"]), int(far_cfg["seed"])
    out: dict[str, Any] = {"target_per_product": goal, "reproduced": {}}
    detections = {family: _null_frames(root, family) for family in families}
    for family, frame in detections.items():
        checked = frame["reproduced"].dropna()
        out["reproduced"][family] = f"{int(checked.sum())} of {len(checked)} measured again"
    for label, duo_cfg in (("before", _old(search["duo"])), ("after", dict(search["duo"]))):
        result: dict[str, Any] = {}
        pairs_of = {
            family: duo_pairs(detections[family], season_of, search["single"], duo_cfg, from_sector)
            for family in families
        }
        for product in (*PRODUCTS, "cross-product"):
            curves, counts = [], {}
            for family, pairs in pairs_of.items():
                kind = np.where(
                    pairs["product_1"] == pairs["product_2"], pairs["product_1"], "cross-product"
                )
                stars = [
                    t
                    for t, p in products.items()
                    if (product in p if product != "cross-product" else len(set(p)) > 1)
                ]
                exposure = pd.Series({t: float(summaries[t]["realizations"]) for t in stars})
                chosen = pairs[kind == product]
                counts[family] = len(chosen)
                curve = rate_curve(chosen, exposure, SNR_GRID, boot, seed)
                curve["family"] = family
                curves.append(curve)
            both = pd.concat(curves, ignore_index=True)
            entry = {"null_pairs": counts, **_threshold(both, goal)}
            for name, value in OLD_THRESHOLDS.items():
                if name.split(" ")[0] == product:
                    entry[f"rate_at_{value}"] = _rate_at(both, value)
            result[product] = entry
        out[label] = result
    return out


def _summary(job_dir: Path, tic: int) -> dict[str, Any]:
    summary: dict[str, Any] = json.loads(
        (job_dir / f"tic{tic}_summary.json").read_text(encoding="utf-8")
    )
    return summary


def injection_pairs() -> pd.DataFrame:
    """Return one row per corrected duo injection: its pair under both rules (synthetic)."""
    from dataclasses import fields  # noqa: PLC0415

    from golge.cli import _injection_jobs, _injection_root  # noqa: PLC0415
    from golge.config import load_config  # noqa: PLC0415
    from golge.search.duo import common_duration_depths, pair_events, scale_key  # noqa: PLC0415
    from golge.search.far import _trials  # noqa: PLC0415
    from golge.search.pipeline import threshold_key  # noqa: PLC0415
    from golge.search.single import SingleEvent  # noqa: PLC0415
    from golge.validation.injection import DUO_ON_DATA, from_payload  # noqa: PLC0415

    search, validation = load_config("search"), load_config("validation")
    from_sector = int(load_config("products")["qlp"]["tglc_photometry_from_sector"])
    fraction = float(validation["injection"]["match_duration_fraction"])
    names = [f.name for f in fields(SingleEvent)]
    root = _injection_root()
    rows = []
    for job in _injection_jobs(root)[0]:
        variant, tic = str(job["variant"]), int(job["tic_id"])
        path = root / "duo_trials" / variant / f"tic{tic}_detections.parquet"
        if not variant.startswith(DUO_ON_DATA) or not path.is_file():
            continue
        injection = from_payload(job["injections"][0])
        epochs = list(injection.data_epochs or injection.epochs)
        tol = fraction * injection.duration_days
        row: dict[str, Any] = {"tic_id": tic, "variant": variant, "k": injection.radius_ratio}
        frame = pd.read_parquet(path)
        frame = frame.dropna(subset=["masked_snr"]) if len(frame) else frame
        if len(frame):
            summary = _summary(Path(str(job["out_dir"])), tic)
            season_of = {int(k): int(v) for k, v in summary["season_of"].items()}
            cotrend = {"products": ["QLP"], "sectors": set(summary.get("cotrended_sectors", []))}
            events = [
                SingleEvent(**{n: r[f"masked_{n}"] for n in names if f"masked_{n}" in r})
                for r in frame.to_dict("records")
            ]
            snr = {e: float(s) for e, s in zip(events, frame["search_snr"], strict=True)}
            trials = _trials(events, frame)
            mine = [[e for e in events if abs(e.t0_btjd - epoch) < tol] for epoch in epochs]
            if all(mine):
                first, second = (max(group, key=lambda e: snr[e]) for group in mine)
                shared = (
                    common_duration_depths(trials[first], trials[second])
                    if first in trials and second in trials
                    else None
                )
                row["keys"] = " + ".join(
                    sorted([scale_key(first, from_sector), scale_key(second, from_sector)])
                )
                row["same_key"] = scale_key(first, from_sector) == scale_key(second, from_sector)
                row["log_ratio_own"] = float(np.log(first.depth / second.depth))
                if shared is not None and shared[1][0] > 0 and shared[2][0] > 0:
                    row["log_ratio_common"] = float(np.log(shared[1][0] / shared[2][0]))
                    row["noise_frac"] = float(
                        np.hypot(shared[1][1] / shared[1][0], shared[2][1] / shared[2][0])
                    )
                for label, duo_cfg, limits in (
                    ("before", _old(search["duo"]), OLD_THRESHOLDS),
                    ("after", dict(search["duo"]), _config_thresholds(search)),
                ):
                    found = pair_events(
                        events, season_of, search["single"], duo_cfg, from_sector, trials=trials
                    )
                    match = [
                        p
                        for p in found
                        if abs(p.first.t0_btjd - epochs[0]) < tol
                        and abs(p.second.t0_btjd - epochs[1]) < tol
                    ]
                    row[f"paired_{label}"] = bool(match)
                    row[f"recovered_{label}"] = any(
                        all(
                            snr[e] >= limits[threshold_key(e.product, e.sector, cotrend)]
                            for e in (p.first, p.second)
                        )
                        for p in match
                    )
        rows.append(row)
    return pd.DataFrame(rows)


def _config_thresholds(search: dict[str, Any]) -> dict[str, float]:
    limits = {str(k): float(v) for k, v in search["duo"]["snr_threshold"].items()}
    limits.update(
        {
            f"{k} uncotrended": float(v)
            for k, v in search["uncotrended"]["duo_snr_threshold"].items()
        }
    )
    return limits


def report() -> None:
    """Print and write the scatter, the thresholds and the completeness, before and after."""
    from golge.campaign.store import campaign_dir  # noqa: PLC0415
    from golge.cli import _confirm_root, _injection_root  # noqa: PLC0415
    from golge.config import load_config  # noqa: PLC0415
    from golge.search.noise import robust_sigma  # noqa: PLC0415

    pilot = campaign_dir(load_config("selection")["sample"]["name"])
    pairs = injection_pairs()
    both = (
        pairs.dropna(subset=["log_ratio_common"]) if "log_ratio_common" in pairs else pairs.iloc[:0]
    )
    scatter = {}
    for keys, group in both.groupby("keys"):
        scatter[str(keys)] = {
            "n": len(group),
            "robust_sigma_log_ratio_own_duration": robust_sigma(group["log_ratio_own"].to_numpy()),
            "robust_sigma_log_ratio_common_duration": robust_sigma(
                group["log_ratio_common"].to_numpy()
            ),
            "median_noise_fraction": float(group["noise_frac"].median()),
        }
    recovery = pd.read_parquet(_injection_root() / "injection_recovery.parquet")
    recovery = recovery[recovery["variant"].astype(str).str.startswith("inj-duoc")]
    joined = recovery[["tic_id", "variant", "pair", "recovered"]].merge(
        pairs, on=["tic_id", "variant"], how="left"
    )
    for column in ("paired_before", "recovered_before", "paired_after", "recovered_after"):
        joined[column] = (
            [bool(v) if isinstance(v, (bool, np.bool_)) else False for v in joined[column]]
            if column in joined
            else False
        )
    completeness = {
        str(pair): {
            "n": len(group),
            "recovered_by_the_rule_as_run": int(group["recovered"].sum()),
            "before": int(group["recovered_before"].sum()),
            "after": int(group["recovered_after"].sum()),
            "fraction_before": float(group["recovered_before"].mean()),
            "fraction_after": float(group["recovered_after"].mean()),
        }
        for pair, group in joined.groupby("pair")
    }
    result = {
        "synthetic_injections": True,
        "same_product_depth_frac_in_config": load_config("search")["duo"].get(
            "same_product_depth_frac"
        ),
        "depth_scatter_between_events_of_one_planet": scatter,
        "pilot_cotrended": null_thresholds(pilot, None),
        "off_arm_uncotrended": null_thresholds(_confirm_root() / "off", OFF_TARGET),
        "duo_completeness_by_pair": completeness,
    }
    (pilot / "duo_common_duration.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))


def main() -> None:
    """Run one of the two steps."""
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="step", required=True)
    again = sub.add_parser("remeasure")
    again.add_argument("which", choices=["injection", "pilot", "off"])
    again.add_argument("--workers", type=int, default=2)
    sub.add_parser("report")
    args = parser.parse_args()
    if args.step == "remeasure":
        remeasure(args.which, args.workers)
    else:
        report()


if __name__ == "__main__":
    main()
