"""Periodic search per season: TLS (Hippke & Heller 2019) with a BLS cross-check.

A season is a run of sectors with gaps below ``[stitch].season_gap_days``.
Within a season, TLS searches periods from ``period_min_days`` to half the
season span, so every candidate has at least ``n_transits_min`` transits in
the data. Pairs of events across seasons are handled by the duo search.
"""

import contextlib
import io
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np
from astropy.timeseries import BoxLeastSquares
from transitleastsquares import transitleastsquares

MINUTES_PER_DAY = 1440.0


@dataclass(frozen=True, slots=True)
class PeriodicResult:
    """The best TLS signal of one season, with the BLS cross-check."""

    season: tuple[int, ...]
    sde: float
    snr: float
    period_days: float
    period_err_days: float
    t0_btjd: float
    duration_days: float
    depth: float
    depth_err: float
    transit_count: int
    distinct_transit_count: int
    odd_depth: float
    even_depth: float
    bls_period_days: float
    bls_power: float


def seasons(sector_starts: Mapping[int, float], gap_days: float) -> list[tuple[int, ...]]:
    """Group sectors into seasons from their start times."""
    ordered = sorted(sector_starts, key=sector_starts.__getitem__)
    groups: list[list[int]] = []
    for sector in ordered:
        if groups and sector_starts[sector] - sector_starts[groups[-1][-1]] <= gap_days:
            groups[-1].append(sector)
        else:
            groups.append([sector])
    return [tuple(g) for g in groups]


def bin_flux(
    time: np.ndarray, flux: np.ndarray, bin_days: float
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Average finite cadences in fixed time bins; return time, flux and error of the mean."""
    finite = np.isfinite(flux)
    t, f = time[finite], flux[finite]
    if t.size == 0:
        return t, f, f
    index = np.floor((t - t.min()) / bin_days).astype(int)
    counts = np.bincount(index)
    keep = counts > 0
    mean_t = np.bincount(index, weights=t)[keep] / counts[keep]
    mean_f = np.bincount(index, weights=f)[keep] / counts[keep]
    scatter = float(1.4826 * np.median(np.abs(f - np.median(f))))
    err = scatter / np.sqrt(counts[keep])
    return mean_t, mean_f, err


def search_season(
    time: np.ndarray,
    flux: np.ndarray,
    season: tuple[int, ...],
    stellar: Mapping[str, float],
    cfg: Mapping[str, Any],
) -> PeriodicResult | None:
    """Run TLS and BLS on one season; None when the season is too short."""
    t, f, err = bin_flux(time, flux, float(cfg["bin_minutes"]) / MINUTES_PER_DAY)
    if t.size < 50:  # noqa: PLR2004
        return None
    span = float(t.max() - t.min())
    period_max = span / float(cfg["n_transits_min"])
    period_min = float(cfg["period_min_days"])
    if span < float(cfg["min_span_days"]) or period_max <= period_min:
        return None
    with contextlib.redirect_stdout(io.StringIO()):
        result = transitleastsquares(t, f, err).power(
            period_min=period_min,
            period_max=period_max,
            n_transits_min=int(cfg["n_transits_min"]),
            R_star=stellar["radius_rsun"],
            R_star_min=stellar["radius_min_rsun"],
            R_star_max=stellar["radius_max_rsun"],
            M_star=stellar["mass_msun"],
            M_star_min=stellar["mass_min_msun"],
            M_star_max=stellar["mass_max_msun"],
            use_threads=int(cfg["use_threads"]),
            show_progress_bar=False,
        )
    # No transit fitted at any period (ADR 0001, addition of 2026-12-31).
    if not np.isfinite(result.distinct_transit_count):
        return None
    bls = BoxLeastSquares(t, f, dy=err)
    durations = np.array([d for d in (0.05, 0.1, 0.2, 0.4) if d < period_min])
    bls_result = bls.power(np.asarray(result.periods), durations)
    best = int(np.nanargmax(bls_result.power))
    depth = 1.0 - float(result.depth)
    return PeriodicResult(
        season=season,
        sde=float(result.SDE),
        snr=float(result.snr),
        period_days=float(result.period),
        period_err_days=float(result.period_uncertainty),
        t0_btjd=float(result.T0),
        duration_days=float(result.duration),
        depth=depth,
        depth_err=float(np.nanmedian(err)) / np.sqrt(max(int(result.distinct_transit_count), 1)),
        transit_count=int(result.transit_count),
        distinct_transit_count=int(result.distinct_transit_count),
        odd_depth=1.0 - float(result.depth_mean_odd[0]),
        even_depth=1.0 - float(result.depth_mean_even[0]),
        bls_period_days=float(bls_result.period[best]),
        bls_power=float(bls_result.power[best]),
    )
