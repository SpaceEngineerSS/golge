"""White and red noise of detrended light curves (Pont, Zucker & Queloz 2006).

The uncertainty of a mean over n points spanning a duration d is
sigma^2 = sigma_w^2 / n + sigma_r(d)^2, with sigma_w the white noise and
sigma_r(d) the correlated noise on the timescale d (their Sec. 2.9).
"""

import numpy as np

MAD_TO_SIGMA = 1.4826


def median(values: np.ndarray) -> float:
    """Return the median of a non-empty array without NaN, exactly as ``np.median``.

    The same selection (``np.partition``) and, for an even count, the same
    mean of the two middle values in float64, without ``np.median``'s
    general-axis overhead, which dominated the many small calls of the
    search (profile, 2026-11-04).
    """
    data = np.asarray(values)
    if data.dtype.kind != "f":
        data = data.astype(np.float64)
    n = data.size
    k = n // 2
    if n % 2:
        return float(np.partition(data, k)[k])
    part = np.partition(data, (k - 1, k))
    return float((part[k - 1] + part[k]) / 2.0)


def robust_sigma(values: np.ndarray) -> float:
    """Return 1.4826 times the median absolute deviation (Gaussian-equivalent sigma)."""
    finite = values[np.isfinite(values)]
    if finite.size < 2:  # noqa: PLR2004
        return float("nan")
    return float(MAD_TO_SIGMA * median(np.abs(finite - median(finite))))


def red_noise(
    time: np.ndarray, residual: np.ndarray, duration_days: float, sigma_w: float
) -> float:
    """Return sigma_r at a timescale: binned scatter in excess of white noise.

    Residuals are averaged in consecutive bins of width ``duration_days``.
    sigma_r^2 = max(0, sigma_bin^2 - sigma_w^2 / n), with sigma_bin the robust
    scatter of the bin means and n the median number of points per bin.
    """
    finite = np.isfinite(residual)
    t, r = time[finite], residual[finite]
    if t.size < 4:  # noqa: PLR2004
        return float("nan")
    index = np.floor((t - t.min()) / duration_days).astype(int)
    counts = np.bincount(index)
    sums = np.bincount(index, weights=r)
    populated = counts >= max(2, int(median(counts[counts > 0]) // 2))
    if populated.sum() < 3:  # noqa: PLR2004
        return 0.0
    means = sums[populated] / counts[populated]
    sigma_bin = robust_sigma(means)
    n = median(counts[populated])
    excess = sigma_bin**2 - sigma_w**2 / n
    return float(np.sqrt(excess)) if excess > 0 else 0.0
