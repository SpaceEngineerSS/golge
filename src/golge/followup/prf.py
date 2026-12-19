"""Shares of a dip between two stars from a PRF fit of TESS images (F4).

Pre-registered in ``docs/reports/p3-vetting.md`` (Part D, D5). The SPOC PRF
models (MAST ``missions/tess/models/prf_fitsfiles``, README read 2026-12-19)
are supersampled images, 9 samples per TESS pixel over 13 x 13 pixels, the
centre of the central pixel at sample 58 (``CRPIX`` 59, 1-based), given on a
5 x 5 grid of CCD positions (``CCD_RREF``, ``CCD_CREF``) and interpolated
bilinearly between them. A star's pixel values are the model read at 9
samples per pixel offset from the star. Reimplemented rather than taken from
``lkprf``, which requires numpy < 2 (docs/decisions/0007-followup-sources.md).
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
from scipy.ndimage import map_coordinates
from scipy.optimize import minimize

SAMPLES_PER_PIXEL = 9
CENTRE_SAMPLE = 58.0
SUPPORT_PIXELS = 13


@dataclass(frozen=True, slots=True)
class Model:
    """One PRF model image and the CCD row and column it is valid at."""

    row: float
    col: float
    image: np.ndarray


def interpolate(models: Sequence[Model], row: float, col: float) -> np.ndarray:
    """Return the model at a CCD position, bilinear between the four surrounding grid models."""
    rows = np.unique([m.row for m in models])
    cols = np.unique([m.col for m in models])
    by_place = {(m.row, m.col): m.image for m in models}

    def bracket(values: np.ndarray, x: float) -> tuple[float, float, float]:
        i = int(np.clip(np.searchsorted(values, x) - 1, 0, max(len(values) - 2, 0)))
        lo, hi = float(values[i]), float(values[min(i + 1, len(values) - 1)])
        w = 0.0 if hi == lo else float(np.clip((x - lo) / (hi - lo), 0.0, 1.0))
        return lo, hi, w

    r0, r1, wr = bracket(rows, row)
    c0, c1, wc = bracket(cols, col)
    return np.asarray(
        (1 - wr) * (1 - wc) * by_place[(r0, c0)]
        + (1 - wr) * wc * by_place[(r0, c1)]
        + wr * (1 - wc) * by_place[(r1, c0)]
        + wr * wc * by_place[(r1, c1)]
    )


def render(image: np.ndarray, shape: tuple[int, int], col: float, row: float) -> np.ndarray:
    """Return a star's share of flux in each pixel of a cutout, the star at (col, row) in pixels."""
    rows, cols = np.indices(shape, dtype=float)
    at = np.array(
        [
            CENTRE_SAMPLE + SAMPLES_PER_PIXEL * (rows - row),
            CENTRE_SAMPLE + SAMPLES_PER_PIXEL * (cols - col),
        ]
    )
    values = map_coordinates(image, at.reshape(2, -1), order=1, mode="constant", cval=0.0)
    half = SUPPORT_PIXELS // 2
    offsets = np.arange(-half, half + 1, dtype=float)
    whole_r, whole_c = np.meshgrid(
        offsets + round(row) - row, offsets + round(col) - col, indexing="ij"
    )
    full = map_coordinates(
        image,
        np.array(
            [
                CENTRE_SAMPLE + SAMPLES_PER_PIXEL * whole_r,
                CENTRE_SAMPLE + SAMPLES_PER_PIXEL * whole_c,
            ]
        ).reshape(2, -1),
        order=1,
        mode="constant",
        cval=0.0,
    )
    total = float(full.sum())
    return np.asarray(values.reshape(shape) / total) if total > 0 else np.zeros(shape)


@dataclass(frozen=True, slots=True)
class Fit:
    """A weighted linear fit of star fluxes and a constant background to one image."""

    fluxes: np.ndarray
    background: float
    chi2_reduced: float


def fit_fluxes(
    image: np.ndarray, weight: np.ndarray, stars: Sequence[np.ndarray], mask: np.ndarray
) -> Fit:
    """Return the fluxes of ``stars`` (rendered PRFs) and the background that best fit ``image``."""
    use = mask & np.isfinite(image) & np.isfinite(weight) & (weight > 0)
    design = np.column_stack([*(s[use] for s in stars), np.ones(int(use.sum()))])
    root = np.sqrt(weight[use])
    coef, *_ = np.linalg.lstsq(design * root[:, None], image[use] * root, rcond=None)
    resid = (image[use] - design @ coef) * root
    dof = max(int(use.sum()) - design.shape[1], 1)
    return Fit(np.asarray(coef[:-1]), float(coef[-1]), float(resid @ resid / dof))


def central_mask(shape: tuple[int, int], centre: tuple[float, float], size: int) -> np.ndarray:
    """Return the ``size`` x ``size`` pixels around ``centre`` (col, row)."""
    out = np.zeros(shape, dtype=bool)
    half = size // 2
    c, r = round(centre[0]), round(centre[1])
    out[max(r - half, 0) : r + half + 1, max(c - half, 0) : c + half + 1] = True
    return out


def fit_shift(  # noqa: PLR0913, PLR0917 - one image, the stars and where to fit
    image: np.ndarray,
    weight: np.ndarray,
    model: np.ndarray,
    positions: Sequence[tuple[float, float]],
    mask: np.ndarray,
    max_shift: float,
) -> tuple[float, float]:
    """Return the common (col, row) shift of all star positions that best fits ``image``."""

    def chi2(shift: np.ndarray) -> float:
        stars = [render(model, image.shape, c + shift[0], r + shift[1]) for c, r in positions]
        return fit_fluxes(image, weight, stars, mask).chi2_reduced

    best = minimize(chi2, np.zeros(2), method="L-BFGS-B", bounds=[(-max_shift, max_shift)] * 2)
    return float(best.x[0]), float(best.x[1])


def shares(drops: np.ndarray) -> tuple[float, float, float]:
    """Return the target's and the neighbour's share of the summed drop, and the sum."""
    total = float(drops[0] + drops[1])
    if total == 0:
        return float("nan"), float("nan"), total
    return float(drops[0] / total), float(drops[1] / total), total


def verdict(
    share_target: float, sigma: float, total: float, total_error: float, cfg: Mapping[str, Any]
) -> str:
    """Return where the dip is, by the rule of D5."""
    level = float(cfg["prf_sigma"])
    share_neighbour = 1.0 - share_target
    if not (np.isfinite(share_target) and np.isfinite(sigma)) or total <= level * total_error:
        return "not decided"
    target_dims = share_target > level * sigma
    neighbour_dims = share_neighbour > level * sigma
    if target_dims and not neighbour_dims:
        return "on the target"
    if target_dims and neighbour_dims:
        return "shared"
    if neighbour_dims:
        return "on the neighbour"
    return "not decided"
