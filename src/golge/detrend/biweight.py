"""Biweight detrending (Hippke et al. 2019, AJ 158, 143) per sector."""

import numpy as np
from wotan import flatten


def detrend(
    time: np.ndarray, flux: np.ndarray, good: np.ndarray, sector: np.ndarray, window_days: float
) -> np.ndarray:
    """Return flux divided by a time-windowed biweight trend, NaN where masked.

    Each sector is detrended on its own good cadences, so a gap between sectors
    never bridges two trends.
    """
    out = np.full(flux.shape, np.nan)
    for value in np.unique(sector):
        members = (sector == value) & good
        if members.sum() < 3:  # noqa: PLR2004
            continue
        flat = flatten(time[members], flux[members], method="biweight", window_length=window_days)
        out[members] = flat
    return out
