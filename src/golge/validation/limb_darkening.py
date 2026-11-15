"""Per-star quadratic limb darkening for the gate's injections and fits (operator, 2026-11-15).

Injection and recovery share one limb-darkening model: the same per-star
coefficients go into the injected transits and centre the fits' priors. The
coefficients come from a grid of (Teff, log g, [Fe/H]) -> (u1, u2), the
Claret (2017) TESS-band table (``configs/validation.toml [limb_darkening]``);
its reader maps that table to the grid columns used here. Stellar parameters
come from the TIC through the catalog adapter (``Teff``, ``logg``, ``MH``).
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd
from scipy.interpolate import LinearNDInterpolator, NearestNDInterpolator

GRID_COLUMNS = ("teff", "logg", "feh", "u1", "u2")


class LimbDarkeningError(ValueError):
    """A star's limb darkening cannot be computed (missing parameters, outside the grid)."""


@dataclass(frozen=True, slots=True)
class StarParameters:
    """The atmospheric parameters a limb-darkening grid needs, and whether [Fe/H] was assumed."""

    teff: float
    logg: float
    feh: float
    feh_assumed: bool


def star_parameters(row: Mapping[str, Any], cfg: Mapping[str, Any]) -> StarParameters:
    """Return Teff, log g and [Fe/H] from a TIC row (``Teff``, ``logg``, ``MH``).

    A missing [Fe/H] (common in the TIC) takes ``feh_default`` and is marked
    as assumed. A missing Teff or log g raises: the coefficients would be a
    guess.
    """

    def value(key: str) -> float:
        raw = row.get(key)
        return float("nan") if raw is None else float(raw)

    teff, logg, feh = value("Teff"), value("logg"), value("MH")
    if not (np.isfinite(teff) and np.isfinite(logg)):
        msg = f"TIC {row.get('ID')}: Teff or log g missing; no limb darkening"
        raise LimbDarkeningError(msg)
    assumed = not np.isfinite(feh)
    return StarParameters(teff, logg, float(cfg["feh_default"]) if assumed else feh, assumed)


class GridModel:
    """Quadratic coefficients interpolated linearly in a (Teff, log g, [Fe/H]) grid.

    Teff is scaled by ``teff_scale`` so that one unit of each axis is
    comparable in the interpolation. Points outside the grid's convex hull
    raise, unless they are within the grid's bounds on every axis, where the
    nearest grid point is used (edges of an irregular grid).
    """

    def __init__(self, grid: pd.DataFrame, teff_scale: float) -> None:
        missing = [c for c in GRID_COLUMNS if c not in grid.columns]
        if missing:
            msg = f"limb-darkening grid lacks columns {missing}"
            raise ValueError(msg)
        self._scale = teff_scale
        points = np.column_stack(
            [grid["teff"].to_numpy(float) / teff_scale, grid["logg"], grid["feh"]]
        )
        values = grid[["u1", "u2"]].to_numpy(float)
        self._linear = LinearNDInterpolator(points, values)
        self._nearest = NearestNDInterpolator(points, values)
        self._low, self._high = points.min(axis=0), points.max(axis=0)

    def coefficients(self, star: StarParameters) -> tuple[float, float]:
        """Return (u1, u2) for a star."""
        point = np.array([star.teff / self._scale, star.logg, star.feh])
        if np.any(point < self._low) or np.any(point > self._high):
            msg = f"star {star} lies outside the limb-darkening grid"
            raise LimbDarkeningError(msg)
        u = np.asarray(self._linear(point)).ravel()
        if not np.all(np.isfinite(u)):
            u = np.asarray(self._nearest(point)).ravel()
        return float(u[0]), float(u[1])


def fit_prior(
    model: GridModel, star: StarParameters, cfg: Mapping[str, Any]
) -> dict[str, tuple[float, float]]:
    """Return the fits' Gaussian priors on u1 and u2, centred on the star's coefficients."""
    u1, u2 = model.coefficients(star)
    sigma = float(cfg["prior_sigma"])
    return {"u1": (u1, sigma), "u2": (u2, sigma)}
