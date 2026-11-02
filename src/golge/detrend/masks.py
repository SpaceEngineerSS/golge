"""Cadence masks before detrending, with the fraction each one removes."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np

from golge.search.stitch import StarLightCurve

HOURS_PER_DAY = 24.0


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


def build_masks(lc: StarLightCurve, cfg: Mapping[str, Any]) -> MaskResult:
    """Apply the quality, momentum-dump and orbit-edge masks of ``[masks]``.

    Parameters
    ----------
    lc
        Stitched light curve.
    cfg
        The ``[masks]`` table of ``configs/detrend.toml``.
    """
    n = lc.time.size
    bad_bits = np.array([int(cfg["bad_bits"].get(str(p), 0)) for p in lc.product], dtype=np.int64)
    quality = (lc.quality & bad_bits) != 0

    dump = (lc.quality & int(cfg["dump_bit"])) != 0
    near_dump = np.zeros(n, dtype=bool)
    buffer = float(cfg["dump_buffer_hours"]) / HOURS_PER_DAY
    for t in lc.time[dump]:
        near_dump |= np.abs(lc.time - t) <= buffer

    orbit = orbit_ids(lc.time, float(cfg["orbit_gap_days"]))
    trim = float(cfg["edge_trim_hours"]) / HOURS_PER_DAY
    edge = np.zeros(n, dtype=bool)
    for index in np.unique(orbit):
        members = orbit == index
        start, stop = lc.time[members].min(), lc.time[members].max()
        edge |= members & ((lc.time < start + trim) | (lc.time > stop - trim))

    finite = ~np.isfinite(lc.flux)
    good = ~(quality | near_dump | edge | finite)
    denominator = max(n, 1)
    removed = {
        "quality": float(quality.sum() / denominator),
        "momentum_dump": float(near_dump.sum() / denominator),
        "orbit_edge": float(edge.sum() / denominator),
        "non_finite": float(finite.sum() / denominator),
        "total": float((~good).sum() / denominator),
    }
    return MaskResult(good=good, removed=removed, orbit_id=orbit)
