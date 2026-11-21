"""Pairing of single events across seasons into duo-transit candidates."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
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

    Events with the same depth-scale key are compared as measured. Events of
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
        sigma = np.hypot(first.depth_err, second.depth_err)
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


def pair_events(
    events: Sequence[SingleEvent],
    season_of: Mapping[int, int],
    single_cfg: Mapping[str, Any],
    duo_cfg: Mapping[str, Any],
    from_sector: int | None = None,
) -> list[DuoPair]:
    """Return every consistent pair of detections in different seasons.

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
    """
    step = float(single_cfg["step_factor"])
    pairs: list[DuoPair] = []
    ordered = sorted(events, key=lambda e: e.t0_btjd)
    for i, first in enumerate(ordered):
        for second in ordered[i + 1 :]:
            if season_of[first.sector] == season_of[second.sector]:
                continue
            keys = (scale_key(first, from_sector), scale_key(second, from_sector))
            cross = keys[0] != keys[1]
            z_depth = depth_z((first, second), keys, duo_cfg)
            dur_sigma = np.hypot(duration_err(first, step), duration_err(second, step))
            duration_z = abs(first.duration_days - second.duration_days) / dur_sigma
            if z_depth <= float(duo_cfg["depth_z_max"]) and duration_z <= float(
                duo_cfg["duration_z_max"]
            ):
                pairs.append(DuoPair(first, second, z_depth, float(duration_z), cross))
    return pairs
