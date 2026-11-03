"""Ensemble cotrending basis for one CCD-sector, and its fit to a star (ADR 0004).

Stars of the cotrending sample on one sector, camera and CCD share cadence
times, so their residuals (flux / median - 1, NaN where masked) form a matrix
R with one row per star. Two bases are built from R:

- SysRem (Tamuz, Mazeh & Zucker 2005, MNRAS 356, 1466): effects c_i a_j found
  one at a time by alternating weighted least squares, each removed before the
  next; missing points have zero weight.
- PCA: the leading right singular vectors of R with missing points set to 0.

A star is corrected by fitting the basis vectors (time series) to its own
residuals on its usable cadences, with iterative clipping, and subtracting the
fit. Cadences can be excluded from the fit (a candidate transit in the masked
pass); the model is still evaluated there. Stars never build the basis they
are corrected with (the sample excludes campaign stars).
"""

from collections.abc import Sequence

import numpy as np

from golge.search.flags import binned


def residual_matrix(fluxes: Sequence[np.ndarray]) -> np.ndarray:
    """Return flux / median - 1 per row, NaN kept, from rows on one time grid."""
    rows = []
    for flux in fluxes:
        f = np.asarray(flux, dtype=float)
        median = np.nanmedian(f)
        rows.append(
            f / median - 1.0 if np.isfinite(median) and median > 0 else np.full(f.size, np.nan)
        )
    return np.vstack(rows)


def _row_sigma(matrix: np.ndarray) -> np.ndarray:
    sigma = 1.4826 * np.nanmedian(np.abs(matrix - np.nanmedian(matrix, axis=1)[:, None]), axis=1)
    return np.where(np.isfinite(sigma) & (sigma > 0), sigma, np.inf)


MIN_ROW_FRACTION = 0.5


def _undefined(matrix: np.ndarray) -> np.ndarray:
    """Return the cadences where fewer than MIN_ROW_FRACTION of the stars have data."""
    return np.isfinite(matrix).mean(axis=0) < MIN_ROW_FRACTION


def sysrem(matrix: np.ndarray, n_components: int, n_iter: int = 20) -> np.ndarray:
    """Return SysRem time vectors a_j (n_components x n_times), unit RMS each.

    Cadences where fewer than half the stars have data are NaN in every vector.
    """
    r = np.where(np.isfinite(matrix), matrix, 0.0)
    weight = np.where(np.isfinite(matrix), 1.0, 0.0) / _row_sigma(matrix)[:, None] ** 2
    vectors = []
    for _ in range(n_components):
        a = np.nanmedian(np.where(weight > 0, r, np.nan), axis=0)
        a = np.where(np.isfinite(a), a, 0.0)
        c = np.zeros(r.shape[0])
        for _ in range(n_iter):
            c = (weight * r * a[None, :]).sum(axis=1) / np.maximum(
                (weight * a[None, :] ** 2).sum(axis=1), 1e-30
            )
            a = (weight * r * c[:, None]).sum(axis=0) / np.maximum(
                (weight * c[:, None] ** 2).sum(axis=0), 1e-30
            )
        r = r - np.outer(c, a)
        rms = float(np.sqrt(np.mean(a**2)))
        vectors.append(a / rms if rms > 0 else a)
    out = np.vstack(vectors) if vectors else np.zeros((0, matrix.shape[1]))
    out[:, _undefined(matrix)] = np.nan
    return out


def pca(matrix: np.ndarray, n_components: int) -> np.ndarray:
    """Return the leading right singular vectors (n_components x n_times).

    Cadences where fewer than half the stars have data are NaN in every vector.
    """
    r = np.where(np.isfinite(matrix), matrix, 0.0) / np.minimum(_row_sigma(matrix), 1e30)[:, None]
    r = np.where(np.isfinite(r), r, 0.0)
    _, _, vt = np.linalg.svd(r, full_matrices=False)
    vectors = vt[:n_components]
    rms = np.sqrt(np.mean(vectors**2, axis=1))
    out = vectors / np.where(rms > 0, rms, 1.0)[:, None]
    out[:, _undefined(matrix)] = np.nan
    return out


def fit(
    basis: np.ndarray,
    residual: np.ndarray,
    exclude: np.ndarray | None = None,
    clip_sigma: float = 4.0,
    n_iter: int = 3,
) -> np.ndarray:
    """Return the basis model of one star's residuals.

    NaN where the star has no data or the basis is undefined; those cadences
    cannot be corrected and are dropped by the caller.
    """
    defined = np.all(np.isfinite(basis), axis=0) if basis.shape[0] else np.ones(residual.size, bool)
    use = np.isfinite(residual) & defined
    if exclude is not None:
        use &= ~exclude
    model = np.full(residual.shape, np.nan)
    if basis.shape[0] == 0 or use.sum() <= basis.shape[0] + 2:
        return np.where(np.isfinite(residual) & defined, 0.0, np.nan)
    design = np.vstack([np.ones(residual.size), np.where(np.isfinite(basis), basis, 0.0)]).T
    keep = use.copy()
    coef = np.zeros(design.shape[1])
    for _ in range(n_iter):
        coef, *_ = np.linalg.lstsq(design[keep], residual[keep], rcond=None)
        resid = residual - design @ coef
        sigma = 1.4826 * np.median(np.abs(resid[keep] - np.median(resid[keep])))
        keep = use & (np.abs(resid) < clip_sigma * sigma)
    model = design[:, 1:] @ coef[1:]
    return np.where(np.isfinite(residual) & defined, model, np.nan)


def median_cross_correlation(
    time: np.ndarray, matrix: np.ndarray, bin_hours: float, max_pairs: int, seed: int
) -> float:
    """Return the median |rank correlation| of binned residuals over random star pairs."""
    series = [binned(time, row, bin_hours) for row in matrix]
    rng = np.random.default_rng(seed)
    n = len(series)
    if n < 2:  # noqa: PLR2004
        return float("nan")
    pairs = {tuple(sorted(rng.choice(n, 2, replace=False))) for _ in range(max_pairs * 2)}
    values = []
    for i, j in list(pairs)[:max_pairs]:
        a, b = series[i], series[j]
        common = a.index.intersection(b.index)
        if len(common) < 20:  # noqa: PLR2004
            continue
        x, y = a.loc[common].rank().to_numpy(), b.loc[common].rank().to_numpy()
        values.append(abs(float(np.corrcoef(x, y)[0, 1])))
    return float(np.median(values)) if values else float("nan")


def beta(time: np.ndarray, residual: np.ndarray, hours: Sequence[float]) -> float:
    """Return the median time-averaging factor (Winn et al. 2008, Eq. 2) over bin sizes."""
    finite = np.isfinite(residual)
    t, r = time[finite], residual[finite]
    values = []
    for h in hours:
        index = np.floor((t - t.min()) * 24.0 / h).astype(int) if t.size else np.zeros(0, int)
        counts = np.bincount(index) if index.size else np.zeros(0)
        if not counts.size:
            continue
        full = np.flatnonzero(counts >= max(2, int(0.8 * np.median(counts[counts > 0]))))
        if len(full) < 4:  # noqa: PLR2004
            continue
        means = np.bincount(index, weights=r)[full] / counts[full]
        n_per = float(np.median(counts[full]))
        m = len(full)
        expected = np.std(r) / np.sqrt(n_per) * np.sqrt(m / (m - 1))
        values.append(float(np.std(means) / expected) if expected > 0 else np.nan)
    return float(np.nanmedian(values)) if values else float("nan")
