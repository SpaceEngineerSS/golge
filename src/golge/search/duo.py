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


def pair_events(
    events: Sequence[SingleEvent],
    season_of: Mapping[int, int],
    single_cfg: Mapping[str, Any],
    duo_cfg: Mapping[str, Any],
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
    """
    step = float(single_cfg["step_factor"])
    pairs: list[DuoPair] = []
    ordered = sorted(events, key=lambda e: e.t0_btjd)
    for i, first in enumerate(ordered):
        for second in ordered[i + 1 :]:
            if season_of[first.sector] == season_of[second.sector]:
                continue
            cross = first.product != second.product
            extra = float(duo_cfg["cross_product_depth_frac"]) * 0.5 * (first.depth + second.depth)
            depth_sigma = np.sqrt(
                first.depth_err**2 + second.depth_err**2 + (extra if cross else 0.0) ** 2
            )
            depth_z = abs(first.depth - second.depth) / depth_sigma
            dur_sigma = np.hypot(duration_err(first, step), duration_err(second, step))
            duration_z = abs(first.duration_days - second.duration_days) / dur_sigma
            if depth_z <= float(duo_cfg["depth_z_max"]) and duration_z <= float(
                duo_cfg["duration_z_max"]
            ):
                pairs.append(DuoPair(first, second, float(depth_z), float(duration_z), cross))
    return pairs
