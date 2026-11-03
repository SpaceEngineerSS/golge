"""Star-level flag for photometry that shares a common-mode signal with other stars.

For every product listed in ``[cross_star] products`` (QLP), each star's
cleaned residuals are averaged in bins of ``bin_hours`` and correlated, sector
by sector, with those of every other star observed on the same sector, camera
and CCD. A sector is flagged when the largest |r| with any other star is at
least ``min_abs_r`` over at least ``min_common_bins`` shared bins; a star is
flagged when at least ``min_flagged_fraction`` of its tested sectors are.

The flag marks stars whose light curves carry a shared systematic, found in
the pilot for QLP stars at the south ecliptic pole (2026-11-03). It does not
remove stars; the correction is a re-extraction (ADR 0003, P3b). In the pilot
only stars that share a CCD with another pilot star can be tested.
"""

from collections.abc import Mapping, Sequence
from itertools import combinations
from typing import Any

import numpy as np
import pandas as pd


def binned(time: np.ndarray, residual: np.ndarray, bin_hours: float) -> pd.Series:
    """Return mean residuals in absolute time bins of ``bin_hours``, indexed by bin."""
    finite = np.isfinite(residual)
    index = np.floor(time[finite] * 24.0 / bin_hours).astype(np.int64)
    return pd.Series(residual[finite]).groupby(index).mean()


def sector_correlations(
    series: Mapping[tuple[int, int], pd.Series],
    placement: Mapping[tuple[int, int], tuple[int, int]],
    min_common_bins: int,
    method: str = "pearson",
) -> pd.DataFrame:
    """Return, per (star, sector), the largest |r| with another star on its CCD.

    Parameters
    ----------
    series
        Binned residuals per (tic_id, sector).
    placement
        (camera, ccd) per (tic_id, sector).
    min_common_bins
        Pairs with fewer shared bins are not compared.
    method
        "pearson", or "spearman" (Pearson on ranks, robust to a few extreme bins).
    """
    groups: dict[tuple[int, int, int], list[int]] = {}
    for (tic, sector), (camera, ccd) in placement.items():
        if (tic, sector) in series:
            groups.setdefault((sector, camera, ccd), []).append(tic)
    best: dict[tuple[int, int], tuple[float, int, int]] = {}
    for (sector, _, _), tics in groups.items():
        for a, b in combinations(sorted(tics), 2):
            joined = pd.concat([series[(a, sector)], series[(b, sector)]], axis=1).dropna()
            if len(joined) < min_common_bins:
                continue
            values = joined.to_numpy(dtype=float)
            if method == "spearman":
                values = np.column_stack(
                    [pd.Series(values[:, i]).rank().to_numpy() for i in range(2)]
                )
            r = float(np.corrcoef(values[:, 0], values[:, 1])[0, 1])
            for star, other in ((a, b), (b, a)):
                if abs(r) > best.get((star, sector), (-1.0, 0, 0))[0]:
                    best[(star, sector)] = (abs(r), other, len(joined))
    rows = [
        {"tic_id": t, "sector": s, "max_abs_r": v[0], "partner": v[1], "common_bins": v[2]}
        for (t, s), v in best.items()
    ]
    return pd.DataFrame(rows, columns=["tic_id", "sector", "max_abs_r", "partner", "common_bins"])


def star_flags(
    correlations: pd.DataFrame, tested: Sequence[int], cfg: Mapping[str, Any]
) -> pd.DataFrame:
    """Return one row per tested star with its flagged-sector fraction and flag."""
    rows = []
    for tic in tested:
        mine = correlations[correlations["tic_id"] == tic]
        flagged = mine["max_abs_r"] >= float(cfg["min_abs_r"])
        fraction = float(flagged.mean()) if len(mine) else float("nan")
        rows.append(
            {
                "tic_id": int(tic),
                "sectors_tested": len(mine),
                "sectors_flagged": int(flagged.sum()),
                "flagged_fraction": fraction,
                "max_abs_r": float(mine["max_abs_r"].max()) if len(mine) else float("nan"),
                "cross_star_flag": bool(
                    len(mine) and fraction >= float(cfg["min_flagged_fraction"])
                ),
            }
        )
    return pd.DataFrame(rows)
