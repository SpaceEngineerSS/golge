"""The periods one event allows: the grid, what the data exclude and the posterior mass (F2, F3).

Pre-registered in ``docs/reports/p3-vetting.md`` (Part D, D3 and D4); levels
in ``configs/exploratory.toml [followup]``. A period P puts the other events
at t0 + nP, n a nonzero integer. A time t falls within T14 / 2 of one of them
exactly when P lies in [(|t - t0| - T14/2) / m, (|t - t0| + T14/2) / m] for
some m >= 1, so every datum marks a set of period intervals, accumulated on
the grid with difference arrays.
"""

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
import pandas as pd

CHUNK_PAIRS = 4_000_000  # (datum, m) pairs held at once while accumulating


def grid(
    period_min: float, period_max: float, t14: float, span: float, fraction: float
) -> np.ndarray:
    """Return periods log-spaced so that a predicted time moves by at most ``fraction`` x T14.

    Between neighbouring periods P and P e^h the n-th predicted time moves by
    about n P h, at most span x h: h = fraction x T14 / span.
    """
    step = fraction * t14 / span
    return np.exp(np.arange(np.log(period_min), np.log(period_max) + step, step))


def _ranges(
    periods: np.ndarray, near: np.ndarray, far: np.ndarray, pad: float
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return, for each datum and every m, the grid index range [lo, hi) of [near/m, far/m].

    ``pad`` widens each interval by that fraction in ln P (half a grid step
    for a covered interval, so that one shorter than a grid step still marks
    its nearest period). Also returns the datum each range belongs to.
    """
    p_min = float(periods[0])
    counts = np.floor(far / p_min).astype(np.int64)
    counts = np.where(near > 0, counts, 0)
    owner = np.repeat(np.arange(len(near)), counts)
    starts = np.cumsum(counts) - counts
    m = np.arange(int(counts.sum()), dtype=np.int64) - np.repeat(starts, counts) + 1
    lo = np.searchsorted(periods, near[owner] / m * np.exp(-pad), side="left")
    hi = np.searchsorted(periods, far[owner] / m * np.exp(pad), side="right")
    return lo, hi, owner


def _chunks(far: np.ndarray, p_min: float) -> list[slice]:
    """Return slices of the data holding about ``CHUNK_PAIRS`` (datum, m) pairs each."""
    pairs = np.cumsum(np.floor(far / p_min).astype(np.int64))
    out, start = [], 0
    while start < len(far):
        base = pairs[start - 1] if start else 0
        stop = int(np.searchsorted(pairs, base + CHUNK_PAIRS, side="right"))
        stop = max(stop, start + 1)
        out.append(slice(start, stop))
        start = stop
    return out


def exclude(
    periods: np.ndarray, t0: float, spans: Sequence[tuple[float, float]], pad: float
) -> np.ndarray:
    """Return the grid periods that put a predicted time inside any of ``spans`` (BTJD)."""
    if not spans:
        return np.zeros(len(periods), dtype=bool)
    bounds = np.array(spans, dtype=float) - t0
    keep = ~((bounds[:, 0] <= 0) & (bounds[:, 1] >= 0))
    bounds = bounds[keep]
    near = np.minimum(np.abs(bounds[:, 0]), np.abs(bounds[:, 1]))
    far = np.maximum(np.abs(bounds[:, 0]), np.abs(bounds[:, 1]))
    marks = np.zeros(len(periods) + 1, dtype=np.int64)
    for part in _chunks(far, float(periods[0])):
        lo, hi, _ = _ranges(periods, near[part], far[part], pad)
        np.add.at(marks, lo, 1)
        np.add.at(marks, hi, -1)
    return np.cumsum(marks)[:-1] > 0


@dataclass(frozen=True, slots=True)
class Folded:
    """Each grid period's in-transit points: count, weighted mean flux and its error."""

    count: np.ndarray
    mean: np.ndarray
    error: np.ndarray


def fold(  # noqa: PLR0913, PLR0917 - one light curve, its errors and the event
    periods: np.ndarray,
    time: np.ndarray,
    flux: np.ndarray,
    sigma: np.ndarray,
    t0: float,
    t14: float,
) -> Folded:
    """Return, per grid period, the points within T14 / 2 of a predicted time (D4).

    ``sigma`` is each point's error (red noise included). Points within
    T14 / 2 of the event itself are left out.
    """
    apart = np.abs(np.asarray(time, dtype=float) - t0)
    near, far = apart - 0.5 * t14, apart + 0.5 * t14
    good = (near > 0) & np.isfinite(flux) & np.isfinite(sigma) & (sigma > 0)
    near, far = near[good], far[good]
    weight = 1.0 / np.asarray(sigma, dtype=float)[good] ** 2
    weighted = weight * np.asarray(flux, dtype=float)[good]
    count = np.zeros(len(periods) + 1)
    total_w = np.zeros(len(periods) + 1)
    total_wf = np.zeros(len(periods) + 1)
    for part in _chunks(far, float(periods[0])):
        lo, hi, owner = _ranges(periods, near[part], far[part], 0.0)
        for target, values in (
            (count, np.ones(len(owner))),
            (total_w, weight[part][owner]),
            (total_wf, weighted[part][owner]),
        ):
            np.add.at(target, lo, values)
            np.add.at(target, hi, -values)
    n, w, wf = (np.cumsum(a)[:-1] for a in (count, total_w, total_wf))
    n = np.rint(n)
    with np.errstate(divide="ignore", invalid="ignore"):
        mean = np.where(w > 0, wf / w, np.nan)
        error = np.where(w > 0, 1.0 / np.sqrt(w), np.nan)
    return Folded(n.astype(np.int64), mean, error)


def nearest_index(periods: np.ndarray, values: np.ndarray) -> np.ndarray:
    """Return, for each value, the index of the grid period nearest it in ln P."""
    log_p, log_v = np.log(periods), np.log(np.clip(values, periods[0], periods[-1]))
    upper = np.clip(np.searchsorted(log_p, log_v), 1, len(periods) - 1)
    return np.asarray(upper - ((log_v - log_p[upper - 1]) < (log_p[upper] - log_v)), dtype=np.int64)


def allowed_ranges(periods: np.ndarray, excluded: np.ndarray, samples: np.ndarray) -> pd.DataFrame:
    """Return the maximal runs of allowed grid periods with their posterior mass (D3).

    ``samples`` are posterior period samples; a sample belongs to the grid
    period nearest it in ln P. ``mass`` is the share of all samples in the
    range, ``mass_allowed`` the share among samples on allowed periods.
    """
    columns = [
        "period_min_days",
        "period_max_days",
        "grid_periods",
        "samples",
        "mass",
        "mass_allowed",
    ]
    allowed = ~excluded
    if not allowed.any():
        return pd.DataFrame(columns=columns)
    edges = np.flatnonzero(np.diff(np.concatenate([[0], allowed.astype(np.int8), [0]])))
    starts, stops = edges[::2], edges[1::2]
    nearest = nearest_index(periods, samples)
    inside = np.isfinite(samples) & (samples >= periods[0]) & (samples <= periods[-1])
    per_grid = np.bincount(nearest[inside], minlength=len(periods))
    total = max(len(samples), 1)
    on_allowed = max(int(per_grid[allowed].sum()), 1)
    rows = []
    for a, b in zip(starts, stops, strict=True):
        n = int(per_grid[a:b].sum())
        rows.append(
            {
                "period_min_days": float(periods[a]),
                "period_max_days": float(periods[b - 1]),
                "grid_periods": int(b - a),
                "samples": n,
                "mass": n / total,
                "mass_allowed": n / on_allowed,
            }
        )
    return pd.DataFrame(rows, columns=columns)


def sample_mass(periods: np.ndarray, mask: np.ndarray, samples: np.ndarray) -> float:
    """Return the share of the samples whose nearest grid period is in ``mask``."""
    if len(samples) == 0:
        return float("nan")
    return float(np.mean(mask[nearest_index(periods, samples)]))
