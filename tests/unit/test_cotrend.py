"""Ensemble cotrending basis on synthetic data built for these tests."""

import numpy as np
import pytest

from golge.cotrend.basis import beta, fit, median_cross_correlation, pca, residual_matrix, sysrem

RNG = np.random.default_rng(21)
TIME = np.arange(0, 27, 200 / 86400)
TRENDS = np.vstack(
    [
        3e-3 * np.sin(2 * np.pi * TIME / 2.2),
        2e-3 * ((TIME % 13.7) / 13.7 - 0.5) ** 2 * 8,
    ]
)


def _stars(n: int) -> np.ndarray:
    amplitudes = RNG.normal(0, 1, (n, 2))
    flux = 1 + amplitudes @ TRENDS + RNG.normal(0, 1e-3, (n, TIME.size))
    flux[:, 3000:3300] = np.nan
    return flux


@pytest.mark.parametrize("builder", [sysrem, pca])
def test_basis_removes_shared_trends_and_keeps_a_masked_transit(builder: object) -> None:
    basis = builder(residual_matrix(list(_stars(60))), 2)  # type: ignore[operator]
    star = 1 + np.array([1.2, -0.8]) @ TRENDS + RNG.normal(0, 1e-3, TIME.size)
    transit = np.abs(TIME - 13.0) < 0.25
    star[transit] -= 2e-3
    residual = star / np.nanmedian(star) - 1
    corrected = residual - fit(basis, residual, exclude=np.abs(TIME - 13.0) < 0.5)
    outside = ~(np.abs(TIME - 13.0) < 0.5) & np.isfinite(corrected)
    # Cadences where the basis stars have no data cannot be corrected.
    assert np.isnan(corrected[3000:3300]).all()
    assert np.std(corrected[outside]) == pytest.approx(1e-3, rel=0.1)
    depth = np.median(corrected[outside]) - np.mean(corrected[transit])
    assert depth == pytest.approx(2e-3, rel=0.1)


def test_correction_lowers_cross_correlation_and_beta() -> None:
    stars = residual_matrix(list(_stars(80)))
    build, test = stars[:40], stars[40:]
    basis = pca(build, 2)
    corrected = np.vstack([row - fit(basis, row) for row in test])
    before = median_cross_correlation(TIME, test, 6.0, 100, 1)
    after = median_cross_correlation(TIME, corrected, 6.0, 100, 1)
    assert before > 0.5
    assert after < 0.2
    assert beta(TIME, test[0], [6.0, 9.0, 12.0]) > 2 * beta(TIME, corrected[0], [6.0, 9.0, 12.0])
