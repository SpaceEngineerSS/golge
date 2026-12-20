"""Every TESS light curve of a star: the times it covers and any second event (F1).

Pre-registered in ``docs/reports/p3-vetting.md`` (Part D, D2); levels in
``configs/exploratory.toml [followup]``. Windows are measured as the vetting's
period windows (``golge.vetting.aliases.window``): median good flux between 1
and 3 T14 from the centre minus the mean good flux within T14 / 2.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from golge.vetting.aliases import Series, window

TOUCH = 1e-6  # windows whose edges meet within rounding error are one interval


@dataclass(frozen=True, slots=True)
class Scan:
    """Windows of T14 across one light curve, and the same over 2 T14."""

    centre: np.ndarray
    coverage: np.ndarray
    depth: np.ndarray
    error: np.ndarray
    depth_long: np.ndarray
    error_long: np.ndarray


def scan(series: Series, t14: float, step_t14: float) -> Scan:
    """Return the windows centred every ``step_t14`` x T14 where the light curve has data."""
    if len(series.time) == 0:
        empty = np.array([], dtype=float)
        return Scan(empty, empty, empty, empty, empty, empty)
    step = step_t14 * t14
    centres = np.arange(series.time[0], series.time[-1] + step, step)
    rows = []
    for centre in centres:
        found = window(series, float(centre), t14)
        if found is None:
            continue
        long = window(series, float(centre), 2.0 * t14)
        rows.append(
            (
                centre,
                found.coverage,
                found.depth,
                found.error,
                np.nan if long is None else long.depth,
                np.nan if long is None else long.error,
            )
        )
    table = np.array(rows, dtype=float).reshape(-1, 6)
    return Scan(*(table[:, i] for i in range(6)))


def covered(found: Scan, depth: float, cfg: Mapping[str, Any]) -> np.ndarray:
    """Return the windows where an event of ``depth`` would have been seen (D2)."""
    usable = (found.coverage >= float(cfg["coverage_min"])) & np.isfinite(found.depth)
    shallower = depth - found.depth > float(cfg["cover_sigma"]) * found.error
    return np.asarray(usable & shallower, dtype=bool)


def intervals(centres: np.ndarray, half_width: float) -> list[tuple[float, float]]:
    """Return the union of [c - half_width, c + half_width] as sorted, disjoint intervals."""
    out: list[tuple[float, float]] = []
    for c in np.sort(centres):
        lo, hi = float(c) - half_width, float(c) + half_width
        if out and lo <= out[-1][1] + TOUCH * half_width:
            out[-1] = (out[-1][0], max(out[-1][1], hi))
        else:
            out.append((lo, hi))
    return out


def union_days(spans: list[tuple[float, float]]) -> float:
    """Return the days covered by the union of ``spans``, each overlap counted once.

    The light curves of one sector (TESS-SPOC and QLP) cover the same days, so
    summing their covered days would count a day once per product.
    """
    total, end = 0.0, -np.inf
    for lo, hi in sorted(spans):
        if lo > end:
            total += hi - lo
            end = hi
        elif hi > end:
            total += hi - end
            end = hi
    return float(total)


def events(  # noqa: PLR0913, PLR0917 - one scan and the event it is compared with
    found: Scan,
    t0: float,
    t14: float,
    depth: float,
    depth_error: float,
    cfg: Mapping[str, Any],
) -> pd.DataFrame:
    """Return the windows that are events, one per ``merge_days``, and whether each matches (D2)."""
    snr = np.divide(
        found.depth, found.error, out=np.full_like(found.depth, np.nan), where=found.error > 0
    )
    keep = (
        (found.coverage >= float(cfg["coverage_min"]))
        & (np.abs(found.centre - t0) >= t14)
        & (snr >= float(cfg["event_snr"]))
    )
    columns = ["time_btjd", "depth", "error", "snr", "depth_long", "error_long", "matches"]
    if not keep.any():
        return pd.DataFrame(columns=columns)
    idx = np.flatnonzero(keep)
    groups: list[list[int]] = []
    for i in idx:
        if groups and found.centre[i] - found.centre[groups[-1][-1]] <= float(cfg["merge_days"]):
            groups[-1].append(int(i))
        else:
            groups.append([int(i)])
    sigma = float(cfg["match_sigma"])
    rows = []
    for group in groups:
        best = max(group, key=lambda j: snr[j])
        same_depth = abs(found.depth[best] - depth) <= sigma * float(
            np.hypot(found.error[best], depth_error)
        )
        lasts_t14 = abs(found.depth_long[best] - 0.5 * depth) <= sigma * float(
            np.hypot(found.error_long[best], 0.5 * depth_error)
        )
        rows.append(
            {
                "time_btjd": float(found.centre[best]),
                "depth": float(found.depth[best]),
                "error": float(found.error[best]),
                "snr": float(snr[best]),
                "depth_long": float(found.depth_long[best]),
                "error_long": float(found.error_long[best]),
                "matches": bool(same_depth and lasts_t14),
            }
        )
    return pd.DataFrame(rows, columns=columns)
