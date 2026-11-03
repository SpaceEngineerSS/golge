"""Expected transit duration and the detrending window it implies."""

from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
from astropy import constants as const
from astropy import units as u

SECONDS_PER_DAY = 86400.0


# a / R_sun for M = 1 M_sun and P = 1 d, from Kepler's third law with the
# astropy constants; evaluated once, since unit arithmetic per call dominated
# the alias weighting (about 36,000 calls per noisy null realization).
_A_RSUN_1MSUN_1DAY = float(
    ((const.G * const.M_sun * (1.0 * u.day) ** 2 / (4 * np.pi**2)) ** (1 / 3) / const.R_sun)
    .decompose()
    .value
)


def semi_major_axis_rsun(period_days: float, mass_msun: float) -> float:
    """Return the orbital semi-major axis in solar radii, from Kepler's third law."""
    return float(_A_RSUN_1MSUN_1DAY * (mass_msun * period_days**2) ** (1.0 / 3.0))


def t14_days(
    period_days: float, radius_rsun: float, mass_msun: float, rp_rs: float, b: float = 0.0
) -> float:
    """Return the total transit duration for a circular orbit.

    Seager & Mallen-Ornelas (2003, ApJ 585, 1038), Eq. 3:
    T = (P / pi) * arcsin[(R*/a) * sqrt((1 + k)^2 - b^2) / sin i], with
    cos i = b R*/a.

    Returns
    -------
    float
        Duration in days; 0 when the planet does not transit.
    """
    a_over_r = semi_major_axis_rsun(period_days, mass_msun) / radius_rsun
    chord = (1.0 + rp_rs) ** 2 - b**2
    if chord <= 0.0 or b >= a_over_r:
        return 0.0
    sin_i = np.sqrt(1.0 - (b / a_over_r) ** 2)
    argument = min(1.0, np.sqrt(chord) / (a_over_r * sin_i))
    return float(period_days / np.pi * np.arcsin(argument))


def window_days(t14_max_days: float, k: float, floor_days: float, cap_days: float) -> float:
    """Return the biweight window: k times the longest duration, clipped to limits."""
    return float(np.clip(k * t14_max_days, floor_days, cap_days))


def k_for(product: str, k: float | Mapping[str, float]) -> float:
    """Return the window factor for a product; one value applies to every product."""
    return float(k[product]) if isinstance(k, Mapping) else float(k)


def windows_by_duration(
    durations: Sequence[float],
    product_by_sector: Mapping[int, str],
    cfg: Mapping[str, Any],
) -> dict[int, list[float]]:
    """Return, per sector, the window for each trial duration: clip(k * d, floor, cap).

    ``cfg`` is the ``[window]`` table of ``configs/detrend.toml``; k is taken
    for the sector's product.
    """
    limits = float(cfg["floor_days"]), float(cfg["cap_days"])
    return {
        sector: [window_days(d, k_for(product, cfg["k"]), *limits) for d in durations]
        for sector, product in product_by_sector.items()
    }
