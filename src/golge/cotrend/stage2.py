"""Stage 1 aggregation, ADR 0004 stage 1 acceptance, and the stage 2 bases.

``stage1_report`` reads the per CCD-sector study outputs and applies the
rules of ``configs/cotrend.toml [acceptance]`` and ``[stage2]``, which were
fixed before any study result was read: the method, number of components and
number of stars for stage 2, and whether the minimum-stars and retention
criteria are met.

``pilot_ccd_sectors``, ``find_stars`` and ``build_bases`` make stage 2: for
every (sector, camera, ccd) holding a campaign star's QLP sector, stars of
that CCD-sector that are in no campaign are found (QLP cone around the
campaign star, CCD confirmed by TESScut), fetched, and turned into a basis
saved with ``golge.cotrend.apply.save_basis``.
"""

import hashlib
import json
import math
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from golge.cotrend.apply import Key, save_basis
from golge.cotrend.basis import residual_matrix
from golge.cotrend.study import BUILDERS, load_ccd_sector

ARMS = ("none", "unmasked", "masked")


def _summaries(study_dir: Path) -> list[dict[str, Any]]:
    return [
        json.loads(p.read_text(encoding="utf-8"))
        for p in sorted(study_dir.glob("ccd*_summary.json"))
        if not p.name.endswith("_retention_summary.json")
    ]


def _retention(study_dir: Path) -> pd.DataFrame:
    frames = [pd.read_parquet(p) for p in sorted(study_dir.glob("ccd*_retention.parquet"))]
    frames = [f for f in frames if len(f)]
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def retention_verdict(study_dir: Path, study_cfg: Mapping[str, Any]) -> dict[str, Any]:
    """Apply the pre-registered pooled retention rule to every retention table.

    At every injected duration the pooled median of the unmasked
    (search-pass) arm may be at most ``max_retention_loss`` below the
    detrend-only arm ([acceptance] retention_pooled).
    """
    kept = _retention(study_dir)
    limit = float(study_cfg["max_retention_loss"])
    by_duration: list[dict[str, Any]] = []
    if len(kept):
        medians = kept.pivot_table(
            index="duration_hours", columns="arm", values="retained", aggfunc="median"
        )
        sizes = kept.groupby("duration_hours").size()
        counts = {float(str(h)): int(n) // len(ARMS) for h, n in sizes.items()}
        for hours, row in medians.iterrows():
            by_duration.append(
                {
                    "duration_hours": float(str(hours)),
                    **{arm: float(row[arm]) for arm in ARMS},
                    "loss_unmasked": float(row["none"] - row["unmasked"]),
                    "loss_masked": float(row["none"] - row["masked"]),
                    "n": counts[float(str(hours))],
                }
            )
    retention_ok = bool(by_duration) and all(d["loss_unmasked"] <= limit for d in by_duration)
    return {
        "retention_by_duration": by_duration,
        "retention_limit": limit,
        "retention_ok": retention_ok,
        "n_ccd_sectors_with_retention": int(
            kept.groupby(["sector", "camera", "ccd"]).ngroups if "sector" in kept else 0
        ),
    }


def stage1_report(
    study_dir: Path, study_cfg: Mapping[str, Any], cfg: Mapping[str, Any]
) -> dict[str, Any]:
    """Return the stage 1 aggregate, the stage 2 choices and the acceptance verdicts.

    ``cfg`` is the whole ``configs/cotrend.toml``.
    """
    accept, stage2 = cfg["acceptance"], cfg["stage2"]
    rows = _summaries(study_dir)
    if not rows:
        msg = f"no stage 1 summaries in {study_dir}"
        raise FileNotFoundError(msg)
    votes = Counter(str(r["method"]) for r in rows)
    top = max(votes.values())
    method = "sysrem" if votes.get("sysrem", 0) == top else max(votes, key=lambda m: votes[m])
    k = math.ceil(float(np.median([int(r["k_chosen"][method]) for r in rows])))
    measured = [int(r["minimum_stars"]) for r in rows if r["minimum_stars"] is not None]
    fraction = len(measured) / len(rows)
    n_stars = (
        min(math.ceil(float(stage2["n_margin"]) * max(measured)), int(stage2["max_stars"]))
        if measured
        else None
    )
    retention = retention_verdict(study_dir, study_cfg)
    by_duration, limit = retention["retention_by_duration"], retention["retention_limit"]
    retention_ok = bool(retention["retention_ok"])
    minimum_ok = fraction >= float(accept["min_measured_fraction"])
    return {
        "n_ccd_sectors": len(rows),
        "method_votes": dict(votes),
        "method": method,
        "k": k,
        "minimum_stars_per_ccd_sector": {
            f"{r['sector']}-{r['camera']}-{r['ccd']}": r["minimum_stars"] for r in rows
        },
        "measured_fraction": fraction,
        "n_stars_stage2": n_stars,
        "retention_by_duration": by_duration,
        "max_loss_per_ccd_sector": {
            f"{r['sector']}-{r['camera']}-{r['ccd']}": r["max_retention_loss"] for r in rows
        },
        "retention_limit": limit,
        "minimum_stars_ok": minimum_ok,
        "retention_ok": retention_ok,
        "accepted": bool(minimum_ok and retention_ok and n_stars is not None),
    }


def ladder_shape(
    steps: pd.DataFrame, study_cfg: Mapping[str, Any], flat_from_n: int
) -> dict[str, Any]:
    """Return the correlation and beta behaviour of one CCD-sector's ladder.

    ``correlation_ok``: the median held-out correlation at the largest rung is
    within ``correlation_tolerance`` of the reference; ``beta_flat``: the
    median held-out beta at the largest rung differs from that at
    ``flat_from_n`` by at most ``beta_tolerance`` of the latter (None when
    either rung is missing).
    """
    reference = steps[steps["draw"] == -1].iloc[0]
    rungs = steps[steps["draw"] >= 0].groupby("n_stars")
    corr = {int(str(n)): float(v) for n, v in rungs["held_out_correlation"].median().items()}
    betas = {int(str(n)): float(v) for n, v in rungs["held_out_beta"].median().items()}
    top = max(betas)
    correlation_ok = bool(
        corr[top]
        <= float(reference["held_out_correlation"]) + float(study_cfg["correlation_tolerance"])
    )
    base = betas.get(flat_from_n)
    beta_flat = (
        bool(abs(betas[top] - base) <= float(study_cfg["beta_tolerance"]) * base)
        if base is not None and top > flat_from_n
        else None
    )
    return {
        "largest_rung": top,
        "reference_beta": float(reference["held_out_beta"]),
        "beta_at_largest": betas[top],
        "beta_at_flat_from": base,
        "correlation_ok": correlation_ok,
        "beta_flat": beta_flat,
    }


def extended_outcome(
    report: Mapping[str, Any],
    study_dir: Path,
    study_cfg: Mapping[str, Any],
    b_cfg: Mapping[str, Any],
) -> dict[str, Any]:
    """Return the pre-registered outcome (1, 2 or 3) of the extended study (ADR 0004, B).

    1: every stage 1 criterion met. 2: only the minimum-stars criterion fails,
    retention passes, and every CCD-sector without a measured minimum meets
    the correlation tolerance at its largest rung with beta flat in N
    (``ladder_shape``). 3: anything else.
    """
    flat_from = int(b_cfg["flat_from_n"])
    unmeasured = {}
    for key, minimum in report["minimum_stars_per_ccd_sector"].items():
        if minimum is not None:
            continue
        sector, camera, ccd = (int(v) for v in key.split("-"))
        steps = pd.read_parquet(study_dir / f"ccd{sector * 100 + camera * 10 + ccd}_ladder.parquet")
        unmeasured[key] = ladder_shape(steps, study_cfg, flat_from)
    if report["accepted"]:
        outcome, reason = 1, "all stage 1 criteria met"
    elif not report["retention_ok"]:
        outcome, reason = 3, "retention criterion not met"
    elif report["minimum_stars_ok"]:
        outcome, reason = 3, "minimum stars met but not accepted (no stage 2 size)"
    elif not all(s["correlation_ok"] for s in unmeasured.values()):
        outcome, reason = 3, "correlation tolerance not met at the largest rung"
    elif not all(s["beta_flat"] is True for s in unmeasured.values()):
        outcome, reason = 3, "beta still changes with N (or the flatness rungs are missing)"
    else:
        outcome, reason = 2, "only beta fails to converge; beta flat in N; retention met"
    return {
        "outcome": outcome,
        "reason": reason,
        "unmeasured": unmeasured,
        "adopt_min_stars": int(b_cfg["adopt_min_stars"]) if outcome == 2 else None,  # noqa: PLR2004
        "adopt_max_stars": int(b_cfg["adopt_max_stars"]) if outcome == 2 else None,  # noqa: PLR2004
    }


def pilot_ccd_sectors(
    stars: pd.DataFrame, qlp_sectors: Mapping[int, Iterable[int]]
) -> pd.DataFrame:
    """Return (sector, camera, ccd, tic_id, ra_deg, dec_deg) of the campaign QLP sectors.

    ``stars`` holds tic_id, ra_deg, dec_deg and observed_ccds; ``qlp_sectors``
    the sectors of each star whose stitched product is QLP.
    """
    rows = []
    for star in stars.to_dict("records"):
        tic = int(star["tic_id"])
        wanted = {int(s) for s in qlp_sectors.get(tic, [])}
        for placement in star["observed_ccds"]:
            sector, camera, ccd = (int(v) for v in placement)
            if sector in wanted:
                rows.append(
                    {
                        "sector": sector,
                        "camera": camera,
                        "ccd": ccd,
                        "tic_id": tic,
                        "ra_deg": float(star["ra_deg"]),
                        "dec_deg": float(star["dec_deg"]),
                    }
                )
    return pd.DataFrame(rows, columns=["sector", "camera", "ccd", "tic_id", "ra_deg", "dec_deg"])


def find_stars(
    candidates: pd.DataFrame,
    targets: Mapping[Key, int],
    lookup: Callable[[pd.DataFrame], pd.DataFrame],
    factor: float,
    seed: int,
) -> pd.DataFrame:
    """Return candidate rows confirmed on each target CCD-sector, up to its number.

    ``candidates`` holds tic_id, ra_deg, dec_deg, sector, obsid (QLP
    observations, campaign stars already removed); ``lookup`` returns
    (tic_id, sector, camera, ccd) for the stars given, from a resumable cache.
    For each CCD-sector, random candidates of its sector are looked up in
    batches of ``factor`` times the stars still missing.
    """
    rng = np.random.default_rng(seed)
    chosen = []
    for key in sorted(targets):
        sector, camera, ccd = key
        need = int(targets[key])
        pool = candidates[candidates["sector"] == sector].drop_duplicates("tic_id")
        pool = pool.iloc[rng.permutation(len(pool))]
        confirmed = pool.iloc[0:0]
        start = 0
        while len(confirmed) < need and start < len(pool):
            size = max(1, math.ceil(factor * (need - len(confirmed))))
            batch = pool.iloc[start : start + size]
            start += size
            placed = lookup(batch)
            here = placed[
                (placed["sector"] == sector) & (placed["camera"] == camera) & (placed["ccd"] == ccd)
            ]
            hits = batch[batch["tic_id"].astype(int).isin({int(t) for t in here["tic_id"]})]
            confirmed = pd.concat([confirmed, hits], ignore_index=True)
        chosen.append(confirmed.iloc[:need].assign(camera=camera, ccd=ccd))
    columns = [*candidates.columns, "camera", "ccd"]
    return pd.concat(chosen, ignore_index=True) if chosen else pd.DataFrame(columns=columns)


def build_bases(
    sample: pd.DataFrame, targets: Mapping[Key, int], method_k: tuple[str, int], out: Path
) -> pd.DataFrame:
    """Build and save a basis per CCD-sector with enough stars; return the report."""
    method, k = method_k
    rows = []
    for key in sorted(targets):
        sector, camera, ccd = key
        group = sample[
            (sample["sector"] == sector) & (sample["camera"] == camera) & (sample["ccd"] == ccd)
        ].dropna(subset=["path"])
        n = len(group)
        row: dict[str, Any] = {
            "sector": sector,
            "camera": camera,
            "ccd": ccd,
            "n_wanted": int(targets[key]),
            "n_stars": n,
            "basis": False,
        }
        if n >= int(targets[key]):
            time, flux = load_ccd_sector([str(p) for p in group["path"]])
            vectors = BUILDERS[method](residual_matrix(list(flux)), k)
            stars = ",".join(str(int(t)) for t in sorted(group["tic_id"]))
            path = save_basis(
                out,
                key,
                time,
                vectors,
                {
                    "method": method,
                    "k": k,
                    "n_stars": n,
                    "stars_sha256": hashlib.sha256(stars.encode()).hexdigest(),
                },
            )
            row.update({"basis": True, "file": path.name})
        rows.append(row)
    return pd.DataFrame(rows)
