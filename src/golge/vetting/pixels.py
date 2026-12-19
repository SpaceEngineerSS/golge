"""Pixel-level vetting of one event: difference image and centroid shift (test T1).

Pre-registered in ``docs/reports/p3-vetting.md`` (A2, T1); levels in
``configs/exploratory.toml [vetting]``. Works on a TESScut cube: one image per
cadence, with the cadences' times and quality flags.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

PEAK_HALF = 1  # the 3 x 3 pixels around the peak
CENTROID_RADIUS_PX = 3.0
BOOTSTRAP_DRAWS = 200


@dataclass(frozen=True, slots=True)
class Difference:
    """A difference image (out-of-event minus in-event) and what it measures."""

    image: np.ndarray
    error: np.ndarray
    peak: tuple[int, int]
    snr: float
    centroid: tuple[float, float]
    centroid_error: tuple[float, float]
    n_in: int
    n_out: int


def event_masks(
    time: np.ndarray, good: np.ndarray, t0: float, t14: float, cfg: Mapping[str, Any]
) -> tuple[np.ndarray, np.ndarray]:
    """Return the in-event and out-of-event cadences (A2, T1)."""
    apart = np.abs(time - t0)
    inside = good & (apart <= float(cfg["in_event_fraction"]) * t14)
    outside = (
        good & (apart >= float(cfg["out_inner"]) * t14) & (apart <= float(cfg["out_outer"]) * t14)
    )
    return inside, outside


def _difference(cube: np.ndarray, inside: np.ndarray, outside: np.ndarray) -> np.ndarray:
    return np.nanmean(cube[outside], axis=0) - np.nanmean(cube[inside], axis=0)


def centroid(image: np.ndarray, peak: tuple[int, int]) -> tuple[float, float]:
    """Return the flux-weighted (column, row) of the positive pixels within 3 pixels of the peak."""
    rows, cols = np.indices(image.shape)
    near = np.hypot(rows - peak[0], cols - peak[1]) <= CENTROID_RADIUS_PX
    weight = np.where(near & np.isfinite(image) & (image > 0), image, 0.0)
    total = float(weight.sum())
    if total <= 0:
        return float("nan"), float("nan")
    return float((weight * cols).sum() / total), float((weight * rows).sum() / total)


def difference(cube: np.ndarray, inside: np.ndarray, outside: np.ndarray, seed: int) -> Difference:
    """Return the difference image, its peak's signal-to-noise and the centroid with its error.

    The per-pixel error comes from the scatter of each pixel's in-event and
    out-of-event cadences; the centroid's from ``BOOTSTRAP_DRAWS`` draws of
    both sets of cadences with replacement.
    """
    image = _difference(cube, inside, outside)
    n_in, n_out = int(inside.sum()), int(outside.sum())
    error = np.sqrt(
        np.nanvar(cube[inside], axis=0, ddof=1) / max(n_in, 1)
        + np.nanvar(cube[outside], axis=0, ddof=1) / max(n_out, 1)
    )
    filled = np.where(np.isfinite(image), image, -np.inf)
    flat = np.unravel_index(int(np.argmax(filled)), image.shape)
    peak = (int(flat[0]), int(flat[1]))
    rows = slice(max(peak[0] - PEAK_HALF, 0), peak[0] + PEAK_HALF + 1)
    cols = slice(max(peak[1] - PEAK_HALF, 0), peak[1] + PEAK_HALF + 1)
    signal = float(np.nansum(image[rows, cols]))
    noise = float(np.sqrt(np.nansum(error[rows, cols] ** 2)))
    snr = signal / noise if noise > 0 else float("nan")
    where = centroid(image, peak)
    rng = np.random.default_rng(seed)
    in_idx, out_idx = np.flatnonzero(inside), np.flatnonzero(outside)
    draws = []
    for _ in range(BOOTSTRAP_DRAWS):
        drawn = np.nanmean(cube[rng.choice(out_idx, len(out_idx))], axis=0) - np.nanmean(
            cube[rng.choice(in_idx, len(in_idx))], axis=0
        )
        draws.append(centroid(drawn, peak))
    spread = np.nanstd(np.asarray(draws, dtype=float), axis=0, ddof=1)
    return Difference(
        image=image,
        error=error,
        peak=peak,
        snr=snr,
        centroid=where,
        centroid_error=(float(spread[0]), float(spread[1])),
        n_in=n_in,
        n_out=n_out,
    )


def offset(
    found: Difference, target_px: tuple[float, float], arcsec_per_px: float
) -> tuple[float, float]:
    """Return the centroid's distance from the target in arcsec and in units of its error."""
    dx = found.centroid[0] - target_px[0]
    dy = found.centroid[1] - target_px[1]
    distance = float(np.hypot(dx, dy))
    if distance == 0:
        return 0.0, 0.0
    # The error along the direction of the offset.
    sigma = float(
        np.hypot(found.centroid_error[0] * dx / distance, found.centroid_error[1] * dy / distance)
    )
    return distance * arcsec_per_px, distance / sigma if sigma > 0 else float("inf")


def verdict(
    found: Difference,
    offset_arcsec: float,
    offset_sigma: float,
    near_causers: Sequence[Any],
    cfg: Mapping[str, Any],
) -> tuple[str, str]:
    """Return T1's result and its reason.

    ``near_causers`` are the neighbours within ``centroid_min_arcsec`` of the
    centroid that could cause the event (T2: needed depth at most
    ``max_needed_depth``).
    """
    if not np.isfinite(found.snr) or found.snr < float(cfg["diff_min_snr"]):
        return (
            "INCONCLUSIVE",
            f"difference image at {found.snr:.1f} sigma, below {cfg['diff_min_snr']}",
        )
    shifted = offset_sigma > float(cfg["centroid_sigma"]) and offset_arcsec > float(
        cfg["centroid_min_arcsec"]
    )
    if not shifted:
        return (
            "PASS",
            f"centroid {offset_arcsec:.1f} arcsec ({offset_sigma:.1f} sigma) from the target",
        )
    if near_causers:
        return "FAIL", (
            f"centroid {offset_arcsec:.1f} arcsec ({offset_sigma:.1f} sigma) from the target, "
            f"on {', '.join(str(n) for n in near_causers)}"
        )
    return "INCONCLUSIVE", (
        f"centroid {offset_arcsec:.1f} arcsec ({offset_sigma:.1f} sigma) from the target, "
        "on no star that could cause the event"
    )
