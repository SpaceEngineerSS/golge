"""Two events of one object: agreement, allowed periods and the secondary eclipse (test T4).

Pre-registered in ``docs/reports/p3-vetting.md`` (A2, T4); levels in
``configs/exploratory.toml [vetting]``. ``points`` is one light curve per
sector (the searched product), with ``time_btjd``, ``flux_norm``,
``quality`` and ``sector``.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from golge.vetting.shape import implied_t14_days


@dataclass(frozen=True, slots=True)
class Window:
    """The flux in one predicted window: covered share, depth and its error."""

    coverage: float
    depth: float
    error: float


def agreement(
    first: tuple[float, float], second: tuple[float, float], sigma: float
) -> tuple[bool, float]:
    """Return whether two (value, error) agree within ``sigma`` combined errors, and by how much."""
    combined = float(np.hypot(first[1], second[1]))
    apart = abs(first[0] - second[0]) / combined if combined > 0 else float("inf")
    return apart <= sigma, apart


LISTED_PERIODS = 12

# The standard error of a median of normal values is sqrt(pi / 2) times that of a mean.
MEDIAN_ERROR_FACTOR = float(np.sqrt(np.pi / 2.0))


@dataclass(frozen=True, slots=True)
class Series:
    """A light curve sorted by time, with each point's sector cadence."""

    time: np.ndarray
    flux: np.ndarray
    good: np.ndarray
    cadence: np.ndarray

    @classmethod
    def of(cls, points: pd.DataFrame) -> "Series":
        """Build from a points table (``time_btjd``, ``flux_norm``, ``quality``, ``sector``)."""
        ordered = points.sort_values("time_btjd")
        cadence = ordered.groupby("sector")["time_btjd"].transform(
            lambda t: float(np.median(np.diff(np.sort(t.to_numpy())))) if len(t) > 1 else 0.0
        )
        flux = ordered["flux_norm"].to_numpy(dtype=float)
        return cls(
            time=ordered["time_btjd"].to_numpy(dtype=float),
            flux=flux,
            good=(ordered["quality"].to_numpy() == 0) & np.isfinite(flux),
            cadence=cadence.to_numpy(dtype=float),
        )


def window(series: Series, centre: float, t14: float) -> Window | None:
    """Return the flux in a T14 window and beside it, or None when no data lie near it.

    Coverage is the good cadences in the window times their sector's cadence,
    over T14. The depth is the median good flux between 1 and 3 T14 from the
    centre minus the mean good flux in the window.
    """
    lo, hi = np.searchsorted(series.time, [centre - 3.0 * t14, centre + 3.0 * t14])
    if hi <= lo:
        return None
    time, flux = series.time[lo:hi], series.flux[lo:hi]
    good, cadence = series.good[lo:hi], series.cadence[lo:hi]
    apart = np.abs(time - centre)
    inside = good & (apart <= 0.5 * t14)
    beside = good & (apart >= t14)
    coverage = min(1.0, float(cadence[inside].sum()) / t14) if t14 > 0 else 0.0
    if inside.sum() < 2 or beside.sum() < 2:  # noqa: PLR2004 - a mean and a scatter need two points
        return Window(coverage, float("nan"), float("nan"))
    depth = float(np.median(flux[beside]) - np.mean(flux[inside]))
    error = float(
        np.hypot(
            np.std(flux[inside], ddof=1) / np.sqrt(inside.sum()),
            MEDIAN_ERROR_FACTOR * np.std(flux[beside], ddof=1) / np.sqrt(beside.sum()),
        )
    )
    return Window(coverage, depth, error)


def periods(  # noqa: PLR0913, PLR0917 - the two events, their shape and the star
    points: pd.DataFrame,
    t0_first: float,
    t0_second: float,
    t14: float,
    depth: float,
    rho_solar: float,
    k: float,
    cfg: Mapping[str, Any],
) -> pd.DataFrame:
    """Return one row per period separation / n with its verdict and its secondary eclipse.

    Columns: ``n``, ``period_days``, ``observed_windows``, ``excluded``
    (a covered window shallower than ``depth`` by more than ``alias_sigma`` of
    its error), ``excluding_time``, ``implied_t14_days`` (b = 0, TIC density,
    circular orbit), ``t14_ratio``, ``secondary_depth``, ``secondary_error``,
    ``secondary_windows``, ``secondary_detected``.
    """
    separation = t0_second - t0_first
    series = Series.of(points)
    start, stop = float(series.time[0]), float(series.time[-1])
    coverage_min = float(cfg["alias_coverage"])
    rows = []
    n = 1
    while separation / n >= float(cfg["alias_min_days"]):
        period = separation / n
        first, last = (
            int(np.floor((start - t0_first) / period)),
            int(np.ceil((stop - t0_first) / period)),
        )
        observed, excluded, excluding = 0, False, float("nan")
        secondaries = []
        for epoch in range(first, last + 1):
            centre = t0_first + epoch * period
            if epoch not in (0, n):
                seen = window(series, centre, t14)
                if seen is not None and seen.coverage >= coverage_min and np.isfinite(seen.depth):
                    observed += 1
                    if depth - seen.depth > float(cfg["alias_sigma"]) * seen.error and not excluded:
                        excluded, excluding = True, centre
            half = window(series, centre + 0.5 * period, t14)
            if half is not None and half.coverage >= coverage_min and np.isfinite(half.depth):
                secondaries.append((half.depth, half.error))
        if secondaries:
            values = np.array(secondaries)
            weights = 1.0 / np.clip(values[:, 1], 1e-12, None) ** 2
            sec_depth = float(np.sum(weights * values[:, 0]) / np.sum(weights))
            sec_error = float(1.0 / np.sqrt(np.sum(weights)))
        else:
            sec_depth = sec_error = float("nan")
        implied = float(implied_t14_days(rho_solar, np.array([period]), k)[0])
        rows.append(
            {
                "n": n,
                "period_days": period,
                "observed_windows": observed,
                "excluded": excluded,
                "excluding_time": excluding,
                "implied_t14_days": implied,
                "t14_ratio": t14 / implied if implied > 0 else float("nan"),
                "secondary_depth": sec_depth,
                "secondary_error": sec_error,
                "secondary_windows": len(secondaries),
                "secondary_detected": bool(
                    np.isfinite(sec_depth) and sec_depth > float(cfg["secondary_sigma"]) * sec_error
                ),
            }
        )
        n += 1
    return pd.DataFrame(rows)


def verdict(agree: bool, table: pd.DataFrame) -> tuple[str, str]:  # noqa: FBT001
    """Return T4's result: disagreement or a secondary at every allowed period fails."""
    allowed = table[~table["excluded"]]
    with_secondary = allowed[allowed["secondary_detected"]]
    shown = ", ".join(f"{p:.2f}" for p in allowed["period_days"].head(LISTED_PERIODS))
    more = ", ..." if len(allowed) > LISTED_PERIODS else ""
    text = (
        f"events {'agree' if agree else 'disagree'}; "
        f"{len(allowed)} of {len(table)} periods allowed ({shown}{more} d); "
        f"secondary detected at {len(with_secondary)} of them"
    )
    if not agree:
        return "FAIL", text
    if len(allowed) and len(with_secondary) == len(allowed):
        return "FAIL", text
    if len(with_secondary):
        return "INCONCLUSIVE", text
    return "PASS", text
