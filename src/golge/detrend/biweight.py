"""Biweight detrending (Hippke et al. 2019, AJ 158, 143) per sector."""

from collections.abc import Mapping

import numpy as np
from wotan import flatten


def detrend(  # noqa: PLR0913 - the arrays of one light curve, the window and the mask
    time: np.ndarray,
    flux: np.ndarray,
    good: np.ndarray,
    sector: np.ndarray,
    window_days: float | Mapping[int, float],
    *,
    exclude: np.ndarray | None = None,
) -> np.ndarray:
    """Return flux divided by a time-windowed biweight trend, NaN where masked.

    Each sector is detrended on its own good cadences, so a gap between sectors
    never bridges two trends.

    Parameters
    ----------
    window_days
        One window for every sector, or a window per sector.
    exclude
        Cadences left out of the trend fit (wotan ``mask``); the trend is still
        evaluated there, so an excluded transit keeps its full depth.
    """
    out = np.full(flux.shape, np.nan)
    for value in np.unique(sector):
        members = (sector == value) & good
        if members.sum() < 3:  # noqa: PLR2004
            continue
        window = (
            float(window_days[int(value)])
            if isinstance(window_days, Mapping)
            else float(window_days)
        )
        mask = None if exclude is None else exclude[members]
        if mask is not None and (~mask).sum() < 3:  # noqa: PLR2004
            continue
        flat = flatten(
            time[members], flux[members], method="biweight", window_length=window, mask=mask
        )
        out[members] = flat
    return out
