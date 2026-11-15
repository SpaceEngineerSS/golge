"""Per-star quadratic limb darkening for the gate's injections and fits (operator, 2026-11-15).

Injection and recovery share one limb-darkening model: the same per-star
coefficients go into the injected transits and centre the fits' priors. The
coefficients come from the Claret (2017) TESS-band grid
(``golge.catalog.claret``; ``configs/validation.toml [limb_darkening]``) by
linear interpolation on the table's own Teff, log g and [Fe/H] axes. A star
outside the grid takes the nearest edge, and a point whose grid cell lacks a
model takes the nearest grid point with a model; both are flagged. Stellar
parameters come from the TIC through the catalog adapter (Teff, logg, MH).
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd
from scipy.interpolate import RegularGridInterpolator

GRID_COLUMNS = ("teff", "logg", "feh", "u1", "u2")


class LimbDarkeningError(ValueError):
    """A star's limb darkening cannot be computed (missing Teff or log g)."""


@dataclass(frozen=True, slots=True)
class StarParameters:
    """The atmospheric parameters the grid needs, and whether [Fe/H] was assumed."""

    teff: float
    logg: float
    feh: float
    feh_assumed: bool


@dataclass(frozen=True, slots=True)
class Coefficients:
    """Quadratic (u1, u2) for one star and how they were obtained.

    ``flag`` is empty for a plain interpolation; otherwise it says that the
    star lay outside the grid (nearest edge) or that its grid cell lacked a
    model (nearest grid point).
    """

    u1: float
    u2: float
    flag: str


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
    """Linear interpolation of (u1, u2) on the grid's own (Teff, log g, [Fe/H]) axes."""

    def __init__(self, grid: pd.DataFrame) -> None:
        missing = [c for c in GRID_COLUMNS if c not in grid.columns]
        if missing:
            msg = f"limb-darkening grid lacks columns {missing}"
            raise ValueError(msg)
        self._axes = tuple(np.unique(grid[c].to_numpy(float)) for c in ("teff", "logg", "feh"))
        shape = tuple(axis.size for axis in self._axes)
        self._values = np.full((*shape, 2), np.nan)
        index = tuple(
            np.searchsorted(axis, grid[c].to_numpy(float))
            for axis, c in zip(self._axes, ("teff", "logg", "feh"), strict=True)
        )
        self._values[index] = grid[["u1", "u2"]].to_numpy(float)
        self._interp = RegularGridInterpolator(
            self._axes, self._values, method="linear", bounds_error=False, fill_value=np.nan
        )
        self._known = np.argwhere(np.isfinite(self._values[..., 0]))

    def coefficients(self, star: StarParameters) -> Coefficients:
        """Return (u1, u2) for a star, with a flag when the grid could not be used as is."""
        point = np.array([star.teff, star.logg, star.feh])
        low = np.array([axis[0] for axis in self._axes])
        high = np.array([axis[-1] for axis in self._axes])
        clipped = np.clip(point, low, high)
        flag = "outside the grid: nearest edge" if np.any(clipped != point) else ""
        u = np.asarray(self._interp(clipped)).ravel()
        if not np.all(np.isfinite(u)):
            # Distance in grid steps, so that one step weighs alike on every axis.
            position = np.array(
                [
                    np.interp(v, axis, np.arange(axis.size))
                    for v, axis in zip(clipped, self._axes, strict=True)
                ]
            )
            nearest = self._known[np.argmin(np.sum((self._known - position) ** 2, axis=1))]
            u = self._values[tuple(nearest)]
            flag = (flag + "; " if flag else "") + "grid cell without a model: nearest grid point"
        return Coefficients(float(u[0]), float(u[1]), flag)


def fit_prior(coefficients: Coefficients, cfg: Mapping[str, Any]) -> dict[str, tuple[float, float]]:
    """Return the fits' Gaussian priors on u1 and u2, centred on the star's coefficients."""
    sigma = float(cfg["prior_sigma"])
    return {"u1": (coefficients.u1, sigma), "u2": (coefficients.u2, sigma)}
