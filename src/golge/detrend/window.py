"""Expected transit duration and the detrending window it implies."""

import numpy as np
from astropy import constants as const
from astropy import units as u

SECONDS_PER_DAY = 86400.0


def semi_major_axis_rsun(period_days: float, mass_msun: float) -> float:
    """Return the orbital semi-major axis in solar radii, from Kepler's third law."""
    period = period_days * u.day
    mass = mass_msun * const.M_sun
    a = (const.G * mass * period**2 / (4 * np.pi**2)) ** (1 / 3)
    return float((a / const.R_sun).decompose())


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
