"""Pairing of single events across seasons into duo-transit candidates."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

import numpy as np

from golge.search.single import SingleEvent


@dataclass(frozen=True, slots=True)
class DuoPair:
    """Two single events in different seasons that agree in depth and duration."""

    first: SingleEvent
    second: SingleEvent
    depth_z: float
    duration_z: float
    cross_product: bool
    # The common trial duration the depths were compared at, or None when
    # they were compared as measured.
    depth_duration_days: float | None = None


def duration_err(event: SingleEvent, step_factor: float) -> float:
    """Return the duration uncertainty implied by the trial grid: half a grid step."""
    return event.duration_days * (step_factor - 1.0) / 2.0


def scale_key(event: SingleEvent, from_sector: int | None) -> str:
    """Return an event's depth-scale key: its product, "QLP S94+" for QLP from ``from_sector``."""
    if from_sector is not None and event.product == "QLP" and int(event.sector) >= from_sector:
        return "QLP S94+"
    return str(event.product)


def depth_z(
    pair: tuple[SingleEvent, SingleEvent],
    keys: tuple[str, str],
    duo_cfg: Mapping[str, Any],
) -> float:
    """Return the depth z-score of two events (operator decision 2026-11-16).

    Events with the same depth-scale key are compared as measured, with the
    same-product term (``same_product_depth_frac`` times the mean depth, the
    measured scatter between two transits of one planet) joining the errors
    in quadrature. Events of
    different keys are carried to the TESS-SPOC scale, each depth and its
    error divided by an end of its key's measured interval
    (``[duo] product_depth_scale_interval``); of the end pairs, the one with
    the smallest z (the most permissive). The cross-product term
    (``cross_product_depth_frac`` times the mean depth) joins the errors in
    quadrature. Without intervals the depths are compared unscaled with the
    term, as before.
    """
    first, second = pair
    if keys[0] == keys[1]:
        same = duo_cfg.get("same_product_depth_frac", 0.0)
        # One value, or one per depth-scale key.
        frac = float(same[keys[0]]) if isinstance(same, Mapping) else float(same)
        extra = frac * 0.5 * (first.depth + second.depth)
        sigma = np.sqrt(first.depth_err**2 + second.depth_err**2 + extra**2)
        return float(abs(first.depth - second.depth) / sigma)
    frac = float(duo_cfg["cross_product_depth_frac"])
    intervals = duo_cfg.get("product_depth_scale_interval")
    ends = (
        [(float(s1), float(s2)) for s1 in intervals[keys[0]] for s2 in intervals[keys[1]]]
        if intervals is not None
        else [(1.0, 1.0)]
    )
    best = float("inf")
    for s1, s2 in ends:
        d1, d2 = first.depth / s1, second.depth / s2
        e1, e2 = first.depth_err / s1, second.depth_err / s2
        extra = frac * 0.5 * (d1 + d2)
        best = min(best, float(abs(d1 - d2) / np.sqrt(e1**2 + e2**2 + extra**2)))
    return best


Trials = Sequence[tuple[float, float, float, float]]


def common_duration_depths(
    first: Trials, second: Trials
) -> tuple[float, tuple[float, float], tuple[float, float]] | None:
    """Return the common trial duration of two events and each one's depth and error there.

    ``first``, ``second``: each event's masked-pass boxes as (duration, depth,
    depth error, SNR) per trial duration (``golge.search.single.duration_trials``).
    Of the durations both events were measured at, the one with the largest
    combined SNR (the two SNRs in quadrature); None when they share none.
    """
    b_by = {round(d, 9): (depth, err, snr) for d, depth, err, snr in second}
    best: tuple[float, float, tuple[float, float], tuple[float, float]] | None = None
    for d, depth, err, snr in first:
        other = b_by.get(round(d, 9))
        if other is None:
            continue
        combined = float(np.hypot(snr, other[2]))
        if best is None or combined > best[0]:
            best = (combined, float(d), (depth, err), (other[0], other[1]))
    return None if best is None else (best[1], best[2], best[3])


def pair_events(  # noqa: PLR0913 - the events, their seasons, two config tables, two options
    events: Sequence[SingleEvent],
    season_of: Mapping[int, int],
    single_cfg: Mapping[str, Any],
    duo_cfg: Mapping[str, Any],
    from_sector: int | None = None,
    *,
    trials: Mapping[SingleEvent, Trials] | None = None,
) -> list[DuoPair]:
    """Return every consistent pair of detections in different seasons.

    With ``[duo] depth_at_common_duration`` and both events' ``trials``, the
    depth test compares the two depths re-measured at one common trial
    duration (``common_duration_depths``; design correction of 2026-12-01):
    each event's own best box has its own duration, and the depth of a box
    depends on its duration. A pair without a common duration, or without
    trials, is compared as measured. The duration test and the pair's
    reported values are unchanged.

    Parameters
    ----------
    events
        Single events at or above the detection threshold.
    season_of
        Sector to season index.
    single_cfg, duo_cfg
        The ``[single]`` and ``[duo]`` tables of ``configs/search.toml``.
    from_sector
        The sector from which QLP is TGLC-based (``configs/products.toml``
        [qlp] tglc_photometry_from_sector), with its own depth scale; None
        treats every QLP sector alike.
    trials
        Each event's masked-pass boxes per trial duration.
    """
    step = float(single_cfg["step_factor"])
    common = bool(duo_cfg.get("depth_at_common_duration", False)) and trials is not None
    pairs: list[DuoPair] = []
    ordered = sorted(events, key=lambda e: e.t0_btjd)
    for i, first in enumerate(ordered):
        for second in ordered[i + 1 :]:
            if season_of[first.sector] == season_of[second.sector]:
                continue
            keys = (scale_key(first, from_sector), scale_key(second, from_sector))
            cross = keys[0] != keys[1]
            compared, at = (first, second), None
            shared = (
                common_duration_depths(trials[first], trials[second])
                if common and trials is not None and first in trials and second in trials
                else None
            )
            if shared is not None:
                at, (d1, e1), (d2, e2) = shared
                compared = (
                    replace(first, depth=d1, depth_err=e1),
                    replace(second, depth=d2, depth_err=e2),
                )
            z_depth = depth_z(compared, keys, duo_cfg)
            dur_sigma = np.hypot(duration_err(first, step), duration_err(second, step))
            duration_z = abs(first.duration_days - second.duration_days) / dur_sigma
            if z_depth <= float(duo_cfg["depth_z_max"]) and duration_z <= float(
                duo_cfg["duration_z_max"]
            ):
                pairs.append(DuoPair(first, second, z_depth, float(duration_z), cross, at))
    return pairs
