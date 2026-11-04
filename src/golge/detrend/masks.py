"""Cadence masks before detrending, with the fraction each one removes."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from golge.data.schema import MISSING_ORBIT
from golge.search.stitch import StarLightCurve

HOURS_PER_DAY = 24.0
# 1.4826 x MAD estimates the standard deviation of Gaussian data.
MAD_TO_SIGMA = 1.4826


@dataclass(frozen=True, slots=True)
class MaskResult:
    """Which cadences survive, and what each mask removed.

    ``removed`` maps a mask name to the fraction of all cadences it flags.
    Fractions overlap; ``good`` is the cadences flagged by none.
    """

    good: np.ndarray
    removed: dict[str, float]
    orbit_id: np.ndarray


def orbit_ids(time: np.ndarray, gap_days: float) -> np.ndarray:
    """Return an orbit number per cadence; a gap above gap_days starts a new orbit."""
    if time.size == 0:
        return np.zeros(0, dtype=int)
    return np.concatenate([[0], np.cumsum(np.diff(time) > gap_days)]).astype(int)


def orbit_numbers(
    time: np.ndarray, sector: np.ndarray, orbit_id: np.ndarray | None, gap_days: float
) -> np.ndarray:
    """Return an orbit number per cadence of a time-ordered light curve.

    A new orbit starts at every change of sector and, as before, where a gap
    exceeds ``gap_days``. Within a sector whose cadences all carry the
    product's orbit identifier (QLP ``ORBITID``), it also starts where the
    identifier changes value: QLP keeps cadences continuous across the orbit
    boundary, so the gap rule alone missed it in most QLP sectors (ADR 0004,
    TIC 31604227 Sector 93 inspection, 2026-11-04). Gaps inside one
    identifier orbit still count (operator decision, 2026-11-05), so the rule
    only adds boundaries.
    """
    if time.size == 0:
        return np.zeros(0, dtype=int)
    by_id = np.zeros(time.size, dtype=bool)
    if orbit_id is not None:
        for value in np.unique(sector):
            members = sector == value
            by_id[members] = bool(np.all(orbit_id[members] != MISSING_ORBIT))
    step = np.diff(time) > gap_days
    if orbit_id is not None:
        step |= by_id[1:] & by_id[:-1] & (np.diff(orbit_id) != 0)
    step |= np.diff(sector) != 0
    return np.concatenate([[0], np.cumsum(step)]).astype(int)


def background_excursions(
    lc: StarLightCurve, usable: np.ndarray, k: float, margin_days: float = 0.0
) -> np.ndarray:
    """Return the cadences whose background is more than k robust sigma above its segment median.

    A segment is one product in one sector. The median and the robust sigma
    (``MAD_TO_SIGMA`` x MAD) come from the ``usable`` cadences with a finite
    background; a segment without background (NaN, products without the
    column) or with zero spread is not masked (``[masks] background_k``).
    Cadences of the segment within ``margin_days`` of an excursion cadence are
    masked too (``background_margin_hours``).
    """
    out = np.zeros(lc.time.size, dtype=bool)
    if lc.background is None:
        return out
    finite = np.isfinite(lc.background)
    for value in np.unique(lc.sector):
        members = lc.sector == value
        use = members & usable & finite
        if not use.any():
            continue
        values = lc.background[use]
        median = float(np.median(values))
        sigma = MAD_TO_SIGMA * float(np.median(np.abs(values - median)))
        if sigma <= 0:
            continue
        hit = members & finite & (lc.background > median + k * sigma)
        if margin_days > 0 and hit.any():
            idx = np.flatnonzero(members)
            times = np.sort(lc.time[hit])
            pos = np.clip(np.searchsorted(times, lc.time[idx]), 1, times.size) - 1
            nearest = np.minimum(
                np.abs(lc.time[idx] - times[pos]),
                np.abs(lc.time[idx] - times[np.minimum(pos + 1, times.size - 1)]),
            )
            hit[idx[nearest <= margin_days]] = True
        out |= hit
    return out


def isolated_outliers(
    flux: np.ndarray, sector: np.ndarray, good: np.ndarray, cfg: Mapping[str, Any]
) -> np.ndarray:
    """Return isolated single-cadence outliers of either sign (``[outliers]``).

    Only cadences in ``good`` are tested, and neighbours are the adjacent good
    cadences of the same sector.
    """
    out = np.zeros(flux.size, dtype=bool)
    n_sigma, nb_sigma = float(cfg["n_sigma"]), float(cfg["neighbour_n_sigma"])
    for value in np.unique(sector):
        idx = np.flatnonzero((sector == value) & good & np.isfinite(flux))
        if idx.size < int(cfg["baseline_cadences"]):
            continue
        f = flux[idx]
        sigma = 1.4826 / np.sqrt(2.0) * float(np.median(np.abs(np.diff(f))))
        if sigma <= 0:
            continue
        base = (
            pd.Series(f)
            .rolling(int(cfg["baseline_cadences"]), center=True, min_periods=3)
            .median()
            .to_numpy()
        )
        dev = (f - base) / sigma
        cut = np.zeros(f.size, dtype=bool)
        mid = slice(1, -1)
        step_prev = (f[1:-1] - f[:-2]) / sigma
        step_next = (f[1:-1] - f[2:]) / sigma
        sign = np.sign(dev[mid])
        cut[mid] = (
            (np.abs(dev[mid]) > n_sigma)
            & (sign * step_prev > n_sigma)
            & (sign * step_next > n_sigma)
            & (np.abs(dev[:-2]) < nb_sigma)
            & (np.abs(dev[2:]) < nb_sigma)
        )
        out[idx[cut]] = True
    return out


def in_intervals(time: np.ndarray, intervals: Sequence[tuple[float, float]]) -> np.ndarray:
    """Return which times fall inside any (start, stop) interval."""
    inside = np.zeros(time.size, dtype=bool)
    for start, stop in intervals:
        inside |= (time >= start) & (time <= stop)
    return inside


def nonpositive_segments(lc: StarLightCurve, good: np.ndarray, limit: float) -> np.ndarray:
    """Return the cadences of segments whose good flux is <= 0 in more than ``limit``.

    A segment is one product in one sector. The whole segment is flagged.
    """
    out = np.zeros(lc.time.size, dtype=bool)
    for sector in np.unique(lc.sector):
        members = lc.sector == sector
        use = members & good & np.isfinite(lc.flux)
        if use.any() and float(np.mean(lc.flux[use] <= 0)) > limit:
            out |= members
    return out


def quality_mask(lc: StarLightCurve, cfg: Mapping[str, Any]) -> np.ndarray:
    """Return the cadences with a bad quality bit of their product (``[masks] bad_bits``)."""
    bad_bits = np.array([int(cfg["bad_bits"].get(str(p), 0)) for p in lc.product], dtype=np.int64)
    return np.asarray((lc.quality & bad_bits) != 0)


def build_masks(
    lc: StarLightCurve,
    cfg: Mapping[str, Any],
    outlier_cfg: Mapping[str, Any] | None = None,
    veto: Mapping[int, Sequence[tuple[float, float]]] | None = None,
) -> MaskResult:
    """Apply the quality, momentum-dump, orbit-edge, outlier and veto masks.

    Parameters
    ----------
    lc
        Stitched light curve.
    cfg
        The ``[masks]`` table of ``configs/detrend.toml``.
    outlier_cfg
        The ``[outliers]`` table; no outlier cut when None.
    veto
        Vetoed time intervals per sector, for the camera and CCD the star fell
        on (``golge.search.veto``); none when None.
    """
    n = lc.time.size
    quality = quality_mask(lc, cfg)

    dump = (lc.quality & int(cfg["dump_bit"])) != 0
    near_dump = np.zeros(n, dtype=bool)
    buffer = float(cfg["dump_buffer_hours"]) / HOURS_PER_DAY
    for t in lc.time[dump]:
        near_dump |= np.abs(lc.time - t) <= buffer

    orbit = orbit_numbers(lc.time, lc.sector, lc.orbit_id, float(cfg["orbit_gap_days"]))
    trim_cfg = cfg["edge_trim_hours"]
    edge = np.zeros(n, dtype=bool)
    for index in np.unique(orbit):
        members = orbit == index
        product = str(lc.product[members][0])
        hours = trim_cfg[product] if isinstance(trim_cfg, Mapping) else trim_cfg
        trim = float(hours) / HOURS_PER_DAY
        start, stop = lc.time[members].min(), lc.time[members].max()
        edge |= members & ((lc.time < start + trim) | (lc.time > stop - trim))

    finite = ~np.isfinite(lc.flux)
    background = (
        background_excursions(
            lc,
            ~quality,
            float(cfg["background_k"]),
            float(cfg["background_margin_hours"]) / HOURS_PER_DAY,
        )
        if bool(cfg["background_mask"])
        else np.zeros(n, dtype=bool)
    )
    vetoed = np.zeros(n, dtype=bool)
    for sector, intervals in (veto or {}).items():
        members = lc.sector == sector
        vetoed[members] = in_intervals(lc.time[members], intervals)
    before = ~(quality | near_dump | edge | finite | background | vetoed)
    outlier = (
        isolated_outliers(lc.flux, lc.sector, before, outlier_cfg)
        if outlier_cfg is not None
        else np.zeros(n, dtype=bool)
    )
    nonpositive = nonpositive_segments(lc, before, float(cfg.get("nonpositive_segment_limit", 1.0)))
    good = before & ~outlier & ~nonpositive
    denominator = max(n, 1)
    removed = {
        "quality": float(quality.sum() / denominator),
        "momentum_dump": float(near_dump.sum() / denominator),
        "orbit_edge": float(edge.sum() / denominator),
        "background": float(background.sum() / denominator),
        "non_finite": float(finite.sum() / denominator),
        "veto": float(vetoed.sum() / denominator),
        "outlier": float(outlier.sum() / denominator),
        "segment_nonpositive": float(nonpositive.sum() / denominator),
        "total": float((~good).sum() / denominator),
    }
    return MaskResult(good=good, removed=removed, orbit_id=orbit)
