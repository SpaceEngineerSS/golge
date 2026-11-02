"""Single-event search: a box matched filter over a duration grid.

For a box of duration d centred at t, the depth is the mean deficit of the
detrended flux inside the box, and its uncertainty follows Pont et al. (2006):
sigma = sqrt(sigma_w^2 / n + sigma_r(d)^2), with sigma_w and sigma_r(d)
measured per sector. SNR = depth / sigma.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

from golge.search.noise import red_noise, robust_sigma
from golge.search.stitch import StarLightCurve

HOURS_PER_DAY = 24.0


@dataclass(frozen=True, slots=True)
class SingleEvent:
    """A box-shaped dip found in one sector."""

    t0_btjd: float
    duration_days: float
    depth: float
    depth_err: float
    snr: float
    coverage: float
    n_points: int
    sector: int
    product: str
    sigma_w: float
    sigma_r: float


def duration_grid(cfg: Mapping[str, Any], t14_max_days: float) -> list[float]:
    """Return trial durations in days, log spaced from min_hours to T14_max."""
    durations = []
    d = float(cfg["min_hours"]) / HOURS_PER_DAY
    top = max(t14_max_days, d)
    while d <= top * 1.0001:
        durations.append(d)
        d *= float(cfg["step_factor"])
    return durations


def box_statistics(
    time: np.ndarray, residual: np.ndarray, centres: np.ndarray, duration_days: float
) -> tuple[np.ndarray, np.ndarray]:
    """Return the mean residual and the point count in boxes around each centre."""
    cumulative = np.concatenate([[0.0], np.cumsum(residual)])
    lo = np.searchsorted(time, centres - duration_days / 2, side="left")
    hi = np.searchsorted(time, centres + duration_days / 2, side="right")
    n = hi - lo
    sums = cumulative[hi] - cumulative[lo]
    with np.errstate(invalid="ignore", divide="ignore"):
        mean = np.where(n > 0, sums / np.maximum(n, 1), np.nan)
    return mean, n


def search_sector(
    time: np.ndarray,
    flux: np.ndarray,
    cadence_days: float,
    durations: Sequence[float],
    cfg: Mapping[str, Any],
) -> list[dict[str, float]]:
    """Return every trial above ``record_snr`` in one sector, before merging."""
    finite = np.isfinite(flux)
    t, residual = time[finite], flux[finite] - 1.0
    if t.size < 10:  # noqa: PLR2004
        return []
    sigma_w = robust_sigma(residual)
    trials: list[dict[str, float]] = []
    for d in durations:
        sigma_r = red_noise(t, residual, d, sigma_w)
        step = d * float(cfg["step_fraction"])
        centres = np.arange(t.min() + d / 2, t.max() - d / 2 + step / 2, step)
        if centres.size == 0:
            continue
        mean, n = box_statistics(t, residual, centres, d)
        coverage = n * cadence_days / d
        sigma = np.sqrt(sigma_w**2 / np.maximum(n, 1) + sigma_r**2)
        depth = -mean
        snr = depth / sigma
        keep = (coverage >= float(cfg["min_coverage"])) & (snr >= float(cfg["record_snr"]))
        trials.extend(
            {
                "t0_btjd": float(centres[index]),
                "duration_days": float(d),
                "depth": float(depth[index]),
                "depth_err": float(sigma[index]),
                "snr": float(snr[index]),
                "coverage": float(min(coverage[index], 1.0)),
                "n_points": int(n[index]),
                "sigma_w": sigma_w,
                "sigma_r": sigma_r,
            }
            for index in np.flatnonzero(keep)
        )
    return trials


def merge(trials: list[dict[str, float]], merge_durations: float) -> list[dict[str, float]]:
    """Keep the highest-SNR trial of every cluster of overlapping trials."""
    accepted: list[dict[str, float]] = []
    for trial in sorted(trials, key=lambda x: -x["snr"]):
        clash = any(
            abs(trial["t0_btjd"] - other["t0_btjd"])
            < merge_durations * max(trial["duration_days"], other["duration_days"])
            for other in accepted
        )
        if not clash:
            accepted.append(trial)
    return accepted


def search(
    lc: StarLightCurve,
    flux: np.ndarray,
    durations: Sequence[float],
    cfg: Mapping[str, Any],
) -> list[SingleEvent]:
    """Run the matched filter sector by sector and return merged events.

    Events are returned down to ``record_snr`` so the false-alarm curves can be
    built; detection applies ``snr_threshold`` downstream.
    """
    events: list[SingleEvent] = []
    for value in np.unique(lc.sector):
        members = lc.sector == value
        cadence_days = float(np.median(lc.cadence_s[members])) / 86400.0
        trials = search_sector(lc.time[members], flux[members], cadence_days, durations, cfg)
        name = str(lc.product[members][0])
        events.extend(
            SingleEvent(
                t0_btjd=t["t0_btjd"],
                duration_days=t["duration_days"],
                depth=t["depth"],
                depth_err=t["depth_err"],
                snr=t["snr"],
                coverage=t["coverage"],
                n_points=int(t["n_points"]),
                sector=int(value),
                product=name,
                sigma_w=t["sigma_w"],
                sigma_r=t["sigma_r"],
            )
            for t in merge(trials, float(cfg["merge_durations"]))
        )
    return events
