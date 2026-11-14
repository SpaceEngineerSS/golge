"""Gate sample (Phase 3 plan P3.1): pool, components, duo test cases, folds and freeze.

Pure functions on tables that a recorded query has already produced (the
cached ExoFOP TOI table and the NASA Exoplanet Archive pscomppars table, each
reduced to the columns used here). Nothing here downloads anything, and the
freeze refuses while ``configs/validation.toml`` is provisional.

Columns used:

- confirmed objects: tic_id, name, period_days, period_err_days, t0_btjd,
  t0_err_days, depth, duration_hours, tmag, ffi_only, ttv_flag;
- TOIs: tic_id, toi, disposition, period_days, tmag, ffi_only.
"""

import hashlib
import io
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

import numpy as np
import pandas as pd


class NotFrozenError(RuntimeError):
    """The gate configuration is still provisional; nothing may be frozen or run."""


def in_niche(table: pd.DataFrame, cfg: Mapping[str, Any]) -> pd.Series:
    """Return the rows in the project's niche: P > period_min, Tmag range, FFI-only."""
    period = pd.to_numeric(table["period_days"], errors="coerce")
    tmag = pd.to_numeric(table["tmag"], errors="coerce")
    return (
        (period > float(cfg["period_min_days"]))
        & (tmag >= float(cfg["tmag_min"]))
        & (tmag <= float(cfg["tmag_max"]))
        & table["ffi_only"].astype(bool)
    )


def components(
    confirmed: pd.DataFrame, tois: pd.DataFrame, exclude: Iterable[int], cfg: Mapping[str, Any]
) -> pd.DataFrame:
    """Return the gate pool with its component: a, b or c (Phase 3 plan P3.1).

    (a) archive-confirmed objects in the niche; (b) CP and KP TOIs not in
    (a); (c) PC TOIs, detection only. Development hosts (``exclude``) never
    enter. One row per object, with ``component``, ``tic_id`` and the
    columns of its source table.
    """
    banned = {int(t) for t in exclude}
    a = confirmed[in_niche(confirmed, cfg) & ~confirmed["tic_id"].astype(int).isin(banned)]
    a = a.assign(component="a")
    seen = set(a["tic_id"].astype(int))
    keep = in_niche(tois, cfg) & ~tois["tic_id"].astype(int).isin(banned | seen)
    b = tois[keep & tois["disposition"].isin(list(cfg["toi_confirmed"]))].assign(component="b")
    c = tois[keep & tois["disposition"].isin(list(cfg["toi_detection_only"]))].assign(component="c")
    return pd.concat([a, b, c], ignore_index=True)


def predicted_transits(
    t0_btjd: float, period_days: float, windows: Sequence[tuple[float, float]]
) -> list[float]:
    """Return the predicted mid-times that fall inside any (start, stop) window."""
    times = []
    for start, stop in windows:
        first = int(np.ceil((start - t0_btjd) / period_days))
        last = int(np.floor((stop - t0_btjd) / period_days))
        times += [t0_btjd + n * period_days for n in range(first, last + 1)]
    return sorted(times)


def duo_case(
    row: Mapping[str, Any],
    windows: Sequence[tuple[float, float]],
    season_of: Mapping[float, int],
) -> bool:
    """Return whether a confirmed object is a duo test case.

    Its ephemeris must predict exactly two transits in the star's light-curve
    windows, in different seasons. ``season_of`` maps each window's start to
    its season.
    """
    times = predicted_transits(float(row["t0_btjd"]), float(row["period_days"]), windows)
    if len(times) != 2:  # noqa: PLR2004 - a duo has two transits by definition
        return False
    seasons = []
    for t in times:
        start = max(s for s, e in windows if s <= t <= e)
        seasons.append(season_of[start])
    return seasons[0] != seasons[1]


def expected_snr(depth: float, duration_hours: float, sigma: float, cadence_s: float) -> float:
    """Return the expected single-transit SNR from a published depth and duration.

    ``sigma`` is the star's per-point noise measured by the search (the
    depth_floor method); the transit holds duration / cadence points.
    """
    n_points = duration_hours * 3600.0 / cadence_s
    return float(depth / sigma * np.sqrt(max(n_points, 0.0)))


def folds(pool: pd.DataFrame, cfg: Mapping[str, Any]) -> pd.Series:
    """Return a fold number (0..n_folds-1) per pool row, seeded and stratified.

    Strata are the Tmag bin and the product of each row (``product`` column);
    within a stratum the rows are shuffled with the seed and dealt to the
    folds in turn, so every fold gets each stratum's share. Rows are taken in
    TIC order first, so the result does not depend on the table's order.
    """
    n = int(cfg["n_folds"])
    bins = np.asarray(cfg["tmag_bins"], dtype=float)
    ordered = pool.sort_values(["tic_id", "component"], kind="stable")
    tbin = np.digitize(pd.to_numeric(ordered["tmag"], errors="coerce").to_numpy(), bins)
    rng = np.random.default_rng(int(cfg["seed"]))
    out = pd.Series(-1, index=ordered.index, dtype=int)
    groups = ordered.groupby([tbin, ordered["product"].astype(str)], sort=True).groups
    for idx in groups.values():
        members = np.asarray(idx)
        shuffled = members[rng.permutation(members.size)]
        out.loc[shuffled] = np.arange(shuffled.size) % n
    return out.reindex(pool.index)


def fold_hash(fold: pd.DataFrame) -> str:
    """Return the sha256 of a fold's canonical content (sorted rows, fixed columns)."""
    canonical = fold.sort_values(["tic_id", "component"]).reset_index(drop=True)
    buffer = io.StringIO()
    canonical[sorted(canonical.columns)].to_csv(buffer, index=False, float_format="%.10g")
    return hashlib.sha256(buffer.getvalue().encode("utf-8")).hexdigest()


def freeze(pool: pd.DataFrame, cfg: Mapping[str, Any]) -> dict[str, Any]:
    """Return the frozen folds: each fold's rows and hash, and the pool's.

    Raises
    ------
    NotFrozenError
        While the validation configuration is provisional.
    """
    if bool(cfg.get("provisional", True)):
        msg = "configs/validation.toml is provisional; the gate sample cannot be frozen"
        raise NotFrozenError(msg)
    assigned = pool.assign(fold=folds(pool, cfg["folds"]))
    frozen = {
        int(str(f)): {
            "rows": group.drop(columns="fold"),
            "sha256": fold_hash(group.drop(columns="fold")),
        }
        for f, group in assigned.groupby("fold")
    }
    return {"folds": frozen, "pool_sha256": fold_hash(pool), "n_pool": len(pool)}
