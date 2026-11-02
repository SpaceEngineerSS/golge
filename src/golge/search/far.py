"""False-alarm curves from searches of null light curves.

For each null variant (``inverted``, ``orbit_shift``) the false-alarm rate at
a threshold is the number of detections at or above it per star searched. The
adopted curve is the larger of the variants at every threshold, and the
threshold is the lowest one whose adopted rate is at or below the target.
"""

from collections.abc import Mapping

import numpy as np
import pandas as pd


def far_curve(
    values: pd.DataFrame, value_column: str, thresholds: np.ndarray, n_stars: Mapping[str, int]
) -> pd.DataFrame:
    """Return false alarms per star against threshold, one column per variant.

    Parameters
    ----------
    values
        Detection statistics with a ``variant`` column.
    value_column
        Column holding the statistic (SNR or SDE).
    thresholds
        Thresholds to evaluate.
    n_stars
        Stars searched per variant.
    """
    out = pd.DataFrame({"threshold": thresholds})
    for variant, stars in n_stars.items():
        column = np.asarray(values.loc[values["variant"] == variant, value_column], dtype=float)
        out[variant] = [float(np.sum(column >= t)) / stars for t in thresholds]
    out["adopted"] = out[list(n_stars)].max(axis=1)
    return out


def choose_threshold(curve: pd.DataFrame, target: float) -> float:
    """Return the lowest threshold whose adopted rate is at or below the target."""
    passing = curve[curve["adopted"] <= target]
    return float(passing["threshold"].min()) if len(passing) else float("nan")
