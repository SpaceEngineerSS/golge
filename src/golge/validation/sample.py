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

from golge.search.pipeline import BTJD_EPOCH_JD


class NotFrozenError(RuntimeError):
    """The gate configuration is still provisional; nothing may be frozen or run."""


def in_niche(table: pd.DataFrame, cfg: Mapping[str, Any]) -> pd.Series:
    """Return the rows in the niche: P > period_min and the Tmag range.

    FFI-only is required too unless ``ffi_only_required`` is false (the gate,
    operator decision 2026-11-15: FFI-only is the campaign's novelty rule).
    """
    period = pd.to_numeric(table["period_days"], errors="coerce")
    tmag = pd.to_numeric(table["tmag"], errors="coerce")
    keep = (
        (period > float(cfg["period_min_days"]))
        & (tmag >= float(cfg["tmag_min"]))
        & (tmag <= float(cfg["tmag_max"]))
    )
    if bool(cfg.get("ffi_only_required", True)):
        keep &= table["ffi_only"].astype(bool)
    return keep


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


def _tic(values: pd.Series) -> pd.Series:
    """Return TIC IDs from "TIC 123" strings or numbers (NaN where unreadable)."""
    text = values.astype(str).str.replace("TIC", "", regex=False).str.strip()
    return pd.to_numeric(text, errors="coerce")


def _err(table: pd.DataFrame, column: str) -> pd.Series:
    """Return the mean of a column's absolute upper and lower errors (archive err1/err2)."""
    upper = pd.to_numeric(table[f"{column}err1"], errors="coerce").abs()
    lower = pd.to_numeric(table[f"{column}err2"], errors="coerce").abs()
    return pd.concat([upper, lower], axis=1).mean(axis=1)


def confirmed_from_archive(table: pd.DataFrame, ffi_only: Mapping[int, bool]) -> pd.DataFrame:
    """Return the confirmed transiting objects of the cached NASA Exoplanet Archive table.

    ``table`` is ``pscomppars`` as cached by ``golge sync-known``; only
    ``tran_flag = 1`` rows are kept. Units of the archive columns, checked on
    the cached table (2026-11-14): pl_tranmid in BJD (converted to BTJD),
    pl_trandep in percent (pl_trandep / pl_ratror^2 has a median of 112,
    i.e. 100 x a limb-darkening factor), pl_trandur in hours. ``ffi_only``
    maps TIC to the FFI-only check (a MAST query made at the freeze); stars
    not checked count as not FFI-only.
    """
    rows = table[pd.to_numeric(table["tran_flag"], errors="coerce") == 1]
    tic = _tic(rows["tic_id"])
    out = pd.DataFrame(
        {
            "tic_id": tic,
            "name": rows["pl_name"].astype(str),
            "period_days": pd.to_numeric(rows["pl_orbper"], errors="coerce"),
            "period_err_days": _err(rows, "pl_orbper"),
            "t0_btjd": pd.to_numeric(rows["pl_tranmid"], errors="coerce") - BTJD_EPOCH_JD,
            "t0_err_days": _err(rows, "pl_tranmid"),
            "depth": pd.to_numeric(rows["pl_trandep"], errors="coerce") / 100.0,
            "duration_hours": pd.to_numeric(rows["pl_trandur"], errors="coerce"),
            "duration_err_hours": _err(rows, "pl_trandur"),
            "radius_ratio": pd.to_numeric(rows["pl_ratror"], errors="coerce"),
            "radius_ratio_err": _err(rows, "pl_ratror"),
            "tmag": pd.to_numeric(rows["sy_tmag"], errors="coerce"),
            "ra_deg": pd.to_numeric(rows["ra"], errors="coerce"),
            "dec_deg": pd.to_numeric(rows["dec"], errors="coerce"),
            "ttv_flag": pd.to_numeric(rows["ttv_flag"], errors="coerce").fillna(0).astype(bool),
            "product": "unknown",
        }
    ).dropna(subset=["tic_id"])
    out["tic_id"] = out["tic_id"].astype(int)
    out["ffi_only"] = [bool(ffi_only.get(int(t), False)) for t in out["tic_id"]]
    return out.reset_index(drop=True)


def _column(table: pd.DataFrame, name: str) -> pd.Series:
    """Return a numeric column, or NaN where the table lacks it."""
    if name not in table.columns:
        return pd.Series(np.nan, index=table.index)
    return pd.to_numeric(table[name], errors="coerce")


def tois_from_exofop(table: pd.DataFrame, ffi_only: Mapping[int, bool]) -> pd.DataFrame:
    """Return the TOIs of the cached ExoFOP table in the pool's columns.

    The disposition is the TFOPWG one (CP, KP, PC, FP, ...); ``ffi_only`` as
    for ``confirmed_from_archive``. The ephemeris (Epoch in BJD, converted to
    BTJD; period; duration in hours; depth in ppm, converted to a fraction)
    serves detection only: TOI values never enter coverage or bias.
    """
    from golge.validation.pool import exofop_positions  # noqa: PLC0415

    positions = exofop_positions(table)
    out = pd.DataFrame(
        {
            "tic_id": _tic(table["TIC ID"]),
            "ra_deg": positions["ra_deg"].to_numpy(),
            "dec_deg": positions["dec_deg"].to_numpy(),
            "toi": pd.to_numeric(table["TOI"], errors="coerce"),
            "disposition": table["TFOPWG Disposition"].astype(str).str.strip(),
            "period_days": pd.to_numeric(table["Period (days)"], errors="coerce"),
            "period_err_days": _column(table, "Period (days) err"),
            "t0_btjd": _column(table, "Epoch (BJD)") - BTJD_EPOCH_JD,
            "t0_err_days": _column(table, "Epoch (BJD) err"),
            "duration_hours": _column(table, "Duration (hours)"),
            "depth": _column(table, "Depth (ppm)") / 1.0e6,
            "tmag": pd.to_numeric(table["TESS Mag"], errors="coerce"),
            "product": "unknown",
        }
    ).dropna(subset=["tic_id"])
    out["tic_id"] = out["tic_id"].astype(int)
    out["ffi_only"] = [bool(ffi_only.get(int(t), False)) for t in out["tic_id"]]
    return out.reset_index(drop=True)
