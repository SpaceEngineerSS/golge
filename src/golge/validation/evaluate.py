"""Gate evaluation of one fold (Phase 3 plan P3.3): what we should find, what we found.

Per gate object, from its published ephemeris and our light curve:

- the predicted transits that our data cover;
- the expected single-transit SNR (published depth and duration, the star's
  own per-point noise) and the promotion threshold of its product, which
  decide whether the object counts in the detection fraction
  (``configs/validation.toml [expected_snr]``);
- whether a promoted TCE matches a predicted transit;
- for archive-confirmed objects, the z-scores of our fitted parameters against
  the literature (coverage and bias), the mid-time propagated to our epoch;
- for duo test cases, whether the literature period survives in our alias set.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from golge.search.stitch import StarLightCurve

SECONDS_PER_DAY = 86400.0
HOURS_PER_DAY = 24.0


def covered_epochs(
    lc: StarLightCurve, t0: float, period: float, duration_days: float, min_fraction: float
) -> list[float]:
    """Return the predicted mid-times whose transit our data cover by at least ``min_fraction``.

    Coverage counts the cadences within the transit against the number its
    duration would hold at the local cadence.
    """
    if not (np.isfinite(t0) and np.isfinite(period) and period > 0 and lc.time.size):
        return []
    first = int(np.ceil((lc.time.min() - t0) / period))
    last = int(np.floor((lc.time.max() - t0) / period))
    out = []
    for n in range(first, last + 1):
        mid = t0 + n * period
        inside = np.abs(lc.time - mid) < duration_days / 2
        if not inside.any():
            continue
        cadence = float(np.median(lc.cadence_s[inside])) / SECONDS_PER_DAY
        if inside.sum() >= min_fraction * duration_days / cadence:
            out.append(mid)
    return out


def epoch_seasons(lc: StarLightCurve, epochs: Sequence[float], season_gap_days: float) -> list[int]:
    """Return the season of each epoch's sector in our light curve.

    Seasons group sectors whose first cadences are within ``season_gap_days``
    of the previous sector's, as the gate pool groups sector windows
    (``golge.validation.pool.windows``).
    """
    starts = sorted((float(lc.time[lc.sector == s].min()), int(s)) for s in np.unique(lc.sector))
    season_of: dict[int, int] = {}
    season, last = -1, None
    for start, sector in starts:
        if last is None or start - last > season_gap_days:
            season += 1
        season_of[sector] = season
        last = start
    return [season_of[int(lc.sector[int(np.argmin(np.abs(lc.time - e)))])] for e in epochs]


def point_sigma(lc: StarLightCurve, near: float, window_days: float) -> tuple[float, float]:
    """Return the per-point noise and cadence (s) of the data around a time.

    The noise is the robust point-to-point scatter (1.4826 MAD of first
    differences over sqrt 2) within ``window_days``, which is insensitive to
    slow trends, as the search's white-noise term.
    """
    members = np.abs(lc.time - near) < window_days
    flux = lc.flux[members]
    flux = flux[np.isfinite(flux)]
    if flux.size < 3:  # noqa: PLR2004 - two differences need three points
        return float("nan"), float("nan")
    diffs = np.diff(flux)
    sigma = 1.4826 * float(np.median(np.abs(diffs - np.median(diffs)))) / np.sqrt(2.0)
    return sigma, float(np.median(lc.cadence_s[members]))


def promotion_threshold(
    product: str,
    n_transits: int,
    search_cfg: Mapping[str, Any],
    cfg: Mapping[str, Any],
    *,
    uncotrended: bool = False,
) -> float | None:
    """Return the SNR an object of this product needs to be promoted, or None if it cannot be.

    Products with promoted single events use their single-event threshold;
    products whose lone singles are not promoted (QLP) use their duo
    threshold, and only with at least ``qlp_min_transits`` covered transits.
    ``uncotrended``: every covered transit lies in a sector left uncotrended,
    so the uncotrended duo threshold applies (``use_uncotrended_threshold``).
    """
    single = search_cfg["single"]
    if product not in {str(p) for p in single["unpromoted_products"]}:
        return float(single["snr_threshold"][product])
    if n_transits < int(cfg["qlp_min_transits"]):
        return None
    if uncotrended and bool(cfg.get("use_uncotrended_threshold", False)):
        return float(search_cfg["uncotrended"]["duo_snr_threshold"][product])
    return float(search_cfg["duo"]["snr_threshold"][product])


def expected_snr(
    depth: float, duration_days: float, sigma: float, cadence_s: float, calibration: float
) -> float:
    """Return calibration x depth / sigma x sqrt(points in transit).

    ``calibration`` is ``[expected_snr] snr_calibration`` (1.0: none), the
    ratio of the SNR the search finds to this estimate.
    """
    n_points = duration_days * SECONDS_PER_DAY / cadence_s
    return float(calibration * depth / sigma * np.sqrt(max(n_points, 0.0)))


@dataclass(frozen=True, slots=True)
class PeriodRule:
    """How a periodic TCE's period must relate to the archive period to match (``[gate]``)."""

    archive_period_days: float
    ratios: tuple[tuple[int, int], ...]
    rel_tolerance: float


def period_ratio(tce_period_days: float, rule: PeriodRule) -> tuple[int, int] | None:
    """Return the first allowed ratio (TCE period / archive period) matched, or None."""
    for num, den in rule.ratios:
        target = rule.archive_period_days * num / den
        if abs(tce_period_days - target) <= rule.rel_tolerance * target:
            return num, den
    return None


def match(
    epochs: Sequence[float],
    tces: pd.DataFrame,
    duration_days: float,
    fraction: float,
    periodic: PeriodRule | None = None,
) -> dict[str, Any] | None:
    """Return the promoted TCE with an event closest to a covered epoch, within the tolerance.

    ``periodic``: a periodic TCE matches only if its period is an allowed
    ratio of the archive period (``period_ratio``) and its events fall on at
    least two covered epochs, or on the one there is. None keeps the rule
    fixed before the gate search: any of its events near any covered epoch.
    """
    if tces.empty or not epochs:
        return None
    promoted = tces[tces["promotion"].astype(str).str.contains("promoted")]
    tolerance = fraction * duration_days
    best, gap = None, tolerance
    for row in promoted.to_dict("records"):
        events = [float(row["t0_btjd"])]
        second = row.get("t0_2_btjd")
        if second is not None and np.isfinite(float(second)):
            events.append(float(second))
        if str(row["kind"]) == "periodic":
            period = float(row["period_days"])
            events = [float(row["t0_btjd"]) + n * period for n in range(-200, 201)]
            if periodic is not None:
                if period_ratio(period, periodic) is None:
                    continue
                hits = sum(min(abs(t - e) for t in events) < tolerance for e in epochs)
                if hits < min(2, len(epochs)):  # two epochs fix the ephemeris
                    continue
        for t in events:
            near = min(abs(t - e) for e in epochs)
            if near < gap:
                best, gap = {str(k): v for k, v in row.items()}, near
    return best


def match_duo(
    epochs: Sequence[float], tces: pd.DataFrame, duration_days: float, fraction: float
) -> dict[str, Any] | None:
    """Return the promoted duo TCE whose two events fall on the two covered epochs, if any.

    Each event must lie within ``fraction`` of the duration of a different
    epoch (the same tolerance as ``match``); among several such TCEs, the one
    whose larger offset is smallest. None unless exactly two epochs are given.
    """
    if tces.empty or len(epochs) != 2:  # noqa: PLR2004 - a duo has two epochs
        return None
    first, last = sorted(float(e) for e in epochs)
    promoted = tces[tces["promotion"].astype(str).str.contains("promoted")]
    best, gap = None, fraction * duration_days
    for row in promoted.to_dict("records"):
        second = row.get("t0_2_btjd")
        if str(row["kind"]) != "duo" or second is None or not np.isfinite(float(second)):
            continue
        early, late = sorted((float(row["t0_btjd"]), float(second)))
        offset = max(abs(early - first), abs(late - last))
        if offset < gap:
            best, gap = {str(k): v for k, v in row.items()}, offset
    return best


def propagated_t0(row: Mapping[str, Any], near: float) -> tuple[float, float]:
    """Return the literature mid-time nearest ``near`` and its propagated uncertainty."""
    t0, period = float(row["t0_btjd"]), float(row["period_days"])
    n = round((near - t0) / period)
    sigma = float(np.hypot(float(row["t0_err_days"]), n * float(row["period_err_days"])))
    return t0 + n * period, sigma


def z_rows(obj: Mapping[str, Any], fit: Mapping[str, Any]) -> dict[str, float]:
    """Return z per gate parameter for one archive-confirmed object and its fit.

    T0 is skipped for objects with a known TTV (``ttv_flag``); the period only
    for periodic fits; the duration is T14 on both sides (the archive's
    pl_trandur, in hours).
    """
    values, errors = fit["values"], fit["errors"]
    out: dict[str, float] = {}

    def z(ours: float, ours_err: float, lit: float, lit_err: float) -> float:
        scale = float(np.hypot(ours_err, lit_err))
        return (ours - lit) / scale if scale > 0 and np.isfinite(lit) else float("nan")

    if not bool(obj.get("ttv_flag", False)):
        lit_t0, lit_err = propagated_t0(obj, float(values["t0_btjd"]))
        out["t0_btjd"] = z(values["t0_btjd"], errors["t0_btjd"], lit_t0, lit_err)
    out["radius_ratio"] = z(
        values["radius_ratio"],
        errors["radius_ratio"],
        float(obj.get("radius_ratio", np.nan)),
        float(obj.get("radius_ratio_err", np.nan)),
    )
    out["duration_days"] = z(
        values["duration_days"],
        errors["duration_days"],
        float(obj.get("duration_hours", np.nan)) / HOURS_PER_DAY,
        float(obj.get("duration_err_hours", np.nan)) / HOURS_PER_DAY,
    )
    if "period_days" in values:
        out["period_days"] = z(
            values["period_days"],
            errors["period_days"],
            float(obj["period_days"]),
            float(obj.get("period_err_days", np.nan)),
        )
    return out


def alias_contains(tce: Mapping[str, Any], period: float, rel_tolerance: float) -> bool:
    """Return whether a surviving alias of a duo TCE matches the literature period."""
    aliases = tce.get("aliases")
    if aliases is None:
        return False
    surviving = [float(a["period_days"]) for a in aliases if not bool(a["pruned"])]
    return any(abs(p - period) <= rel_tolerance * period for p in surviving)
