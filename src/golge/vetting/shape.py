"""The shape of one event: a free transit fit with a stellar-density prior (test T3).

Pre-registered in ``docs/reports/p3-vetting.md`` (A2, T3); levels in
``configs/exploratory.toml [vetting]``. batman (Kreidberg 2015) with dynesty,
as the gate's fits (``golge.validation.fits``), but parametrised by the
stellar density and the period so that the TIC density enters as a prior:
a/R* = (G rho P^2 / (3 pi))^(1/3) for a circular orbit (Seager & Mallen-Ornelas
2003, eq. 8).
"""

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

import batman
import dynesty
import numpy as np
from astropy import constants as const
from astropy import units as u
from scipy.stats import norm, truncnorm

from golge.campaign.explore import RSUN_IN_RJUP

RHO_SUN_KG_M3 = float(
    (const.M_sun / (4.0 / 3.0 * math.pi * const.R_sun**3)).to(u.kg / u.m**3).value
)
G_SI = float(const.G.si.value)
SECONDS_PER_DAY = 86400.0
NAMES = ("t0", "k", "b", "period", "rho", "u1", "u2")
# Supersampling of long FFI exposures (Kipping 2010): 5 sub-exposures above
# this cadence, none below it.
SUPERSAMPLE_ABOVE_DAYS = 0.005
SUPERSAMPLE = 5


@dataclass(frozen=True, slots=True)
class Star:
    """The stellar quantities the fit needs."""

    rho_solar: float
    rho_error_solar: float
    radius_rsun: float
    radius_error_rsun: float
    u1: float
    u2: float
    ld_sigma: float


@dataclass(frozen=True, slots=True)
class Data:
    """One event's light curve: times, normalised flux and one error for every point."""

    time: np.ndarray
    flux: np.ndarray
    sigma: float
    cadence_days: float


@dataclass
class ShapeResult:
    """Posterior summaries of one event's fit."""

    percentiles: dict[str, list[float]]
    grazing_probability: float
    radius_rjup_p2_5: float
    log_evidence: float
    ncall: int
    model_time: np.ndarray = field(repr=False)
    model_flux: np.ndarray = field(repr=False)
    samples: dict[str, np.ndarray] = field(repr=False, default_factory=dict)
    # The 97.5th percentile, for T3 v2's width condition (pre-registration 2, A4).
    radius_rjup_p97_5: float = float("nan")


def a_over_rstar(rho_solar: np.ndarray | float, period_days: np.ndarray | float) -> np.ndarray:
    """Return a/R* of a circular orbit from the stellar density and the period."""
    rho = np.asarray(rho_solar, dtype=float) * RHO_SUN_KG_M3
    seconds = np.asarray(period_days, dtype=float) * SECONDS_PER_DAY
    return np.asarray(np.cbrt(G_SI * rho * seconds**2 / (3.0 * math.pi)))


def durations(
    period: np.ndarray, a: np.ndarray, k: np.ndarray, b: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """Return T14 and T23 in days (Winn 2010, eqs. 14 and 15; T23 is 0 when grazing)."""
    sin_i = np.sqrt(np.clip(1.0 - (b / a) ** 2, 1e-12, None))

    def chord(radius: np.ndarray) -> np.ndarray:
        inner = np.clip(radius**2 - b**2, 0.0, None)
        return np.asarray(
            period / math.pi * np.arcsin(np.clip(np.sqrt(inner) / (a * sin_i), 0.0, 1.0))
        )

    return chord(1.0 + k), chord(1.0 - k)


def implied_t14_days(rho_solar: float, period_days: np.ndarray, k: float) -> np.ndarray:
    """Return T14 of a central transit (b = 0) for each period at the given density."""
    a = a_over_rstar(rho_solar, period_days)
    t14, _ = durations(
        np.asarray(period_days, dtype=float), a, np.full_like(a, k), np.zeros_like(a)
    )
    return t14


class _Model:
    def __init__(self, data: Data, t0: float) -> None:
        params = batman.TransitParams()
        params.t0, params.per, params.rp, params.a, params.inc = t0, 100.0, 0.1, 50.0, 90.0
        params.ecc, params.w, params.u, params.limb_dark = 0.0, 90.0, [0.4, 0.2], "quadratic"
        extra: dict[str, Any] = {}
        if data.cadence_days > SUPERSAMPLE_ABOVE_DAYS:
            extra = {"supersample_factor": SUPERSAMPLE, "exp_time": data.cadence_days}
        self.params = params
        self.model = batman.TransitModel(params, data.time, **extra)

    def flux(self, theta: np.ndarray) -> np.ndarray | None:
        t0, k, b, period, rho, u1, u2 = (float(v) for v in theta)
        a = float(a_over_rstar(rho, period))
        if a <= 1.0 + k or b >= a:
            return None
        p = self.params
        p.t0, p.per, p.rp, p.a = t0, period, k, a
        p.inc = math.degrees(math.acos(b / a))
        p.u = [u1, u2]
        return np.asarray(self.model.light_curve(p))


def _baseline_chi2(data: Data, model: np.ndarray, t0: float) -> float:
    dt = data.time - t0
    design = model[:, None] * np.vstack([np.ones_like(dt), dt, dt**2]).T
    coef, *_ = np.linalg.lstsq(design, data.flux, rcond=None)
    resid = (data.flux - design @ coef) / data.sigma
    return float(resid @ resid)


def fit(
    data: Data,
    star: Star,
    guess: Mapping[str, float],
    cfg: Mapping[str, Any],
) -> ShapeResult:
    """Fit one event and summarise the posterior (A2, T3).

    ``guess`` holds the triage's ``t0_btjd`` and ``duration_days``; the
    mid-time prior is uniform within half a duration of it.
    """
    t0_guess, t14_guess = float(guess["t0_btjd"]), float(guess["duration_days"])
    log_pmin = math.log(float(cfg["period_min_days"]))
    log_pmax = math.log(float(cfg["period_max_days"]))
    if np.isfinite(star.rho_solar) and star.rho_error_solar > 0:
        low = (0.0 - star.rho_solar) / star.rho_error_solar
        rho_prior = truncnorm(low, np.inf, loc=star.rho_solar, scale=star.rho_error_solar)
        rho_of = rho_prior.ppf
    else:
        rho_of = lambda q: 10.0 ** (-2.0 + 4.0 * q)  # noqa: E731 - log-uniform 0.01 to 100 solar
    model = _Model(data, t0_guess)

    def transform(cube: np.ndarray) -> np.ndarray:
        k = 0.5 * cube[1]
        return np.array(
            [
                t0_guess + (cube[0] - 0.5) * t14_guess,
                k,
                cube[2] * (1.0 + k),
                math.exp(log_pmin + cube[3] * (log_pmax - log_pmin)),
                float(rho_of(cube[4])),
                norm.ppf(cube[5], star.u1, star.ld_sigma),
                norm.ppf(cube[6], star.u2, star.ld_sigma),
            ]
        )

    def loglike(theta: np.ndarray) -> float:
        flux = model.flux(theta)
        if flux is None:
            return -1e300
        return -0.5 * _baseline_chi2(data, flux, float(theta[0]))

    rng = np.random.default_rng(int(cfg["fit_seed"]))
    sampler = dynesty.NestedSampler(
        loglike, transform, len(NAMES), nlive=int(cfg["fit_nlive"]), sample="rslice", rstate=rng
    )
    sampler.run_nested(dlogz=float(cfg["fit_dlogz"]), print_progress=False)
    results = sampler.results
    weights = np.exp(results.logwt - results.logz[-1])
    samples = dynesty.utils.resample_equal(results.samples, weights / weights.sum(), rstate=rng)
    col = {name: samples[:, i] for i, name in enumerate(NAMES)}
    a = a_over_rstar(col["rho"], col["period"])
    t14, t23 = durations(col["period"], a, col["k"], col["b"])
    t12 = 0.5 * (t14 - t23)
    radius_rsun = rng.normal(star.radius_rsun, max(star.radius_error_rsun, 0.0), len(col["k"]))
    radius_rjup = col["k"] * radius_rsun * RSUN_IN_RJUP
    derived = {
        **col,
        "k_squared": col["k"] ** 2,
        "a_over_rstar": a,
        "t14_days": t14,
        "t12_days": t12,
        "t12_over_t14": np.divide(t12, t14, out=np.full_like(t14, np.nan), where=t14 > 0),
        "radius_rjup": radius_rjup,
    }
    percentiles = {
        name: [float(v) for v in np.nanpercentile(column, [16.0, 50.0, 84.0])]
        for name, column in derived.items()
    }
    best = np.array([np.median(col[name]) for name in NAMES])
    fine = np.linspace(data.time.min(), data.time.max(), 2000)
    curve = _Model(Data(fine, np.ones_like(fine), data.sigma, data.cadence_days), t0_guess).flux(
        best
    )
    return ShapeResult(
        percentiles=percentiles,
        grazing_probability=float(np.mean(col["b"] > 1.0 - col["k"])),
        radius_rjup_p2_5=float(np.nanpercentile(radius_rjup, 2.5)),
        log_evidence=float(results.logz[-1]),
        ncall=int(sampler.ncall),
        model_time=fine,
        model_flux=np.ones_like(fine) if curve is None else curve,
        samples=col,
        radius_rjup_p97_5=float(np.nanpercentile(radius_rjup, 97.5)),
    )


def verdict(result: ShapeResult, cfg: Mapping[str, Any]) -> tuple[str, str]:
    """Return T3's result and its reason."""
    radius = result.percentiles["radius_rjup"]
    ratio = result.percentiles["t12_over_t14"][1]
    text = (
        f"radius {radius[1]:.2f} (+{radius[2] - radius[1]:.2f}/-{radius[1] - radius[0]:.2f})"
        f" R_Jup, 2.5th percentile {result.radius_rjup_p2_5:.2f}; "
        f"P(grazing) {result.grazing_probability:.2f}; "
        f"T12/T14 {ratio:.2f}"
    )
    if result.radius_rjup_p2_5 > float(cfg["max_radius_rjup"]):
        return "FAIL", text
    if result.grazing_probability > float(cfg["grazing_probability"]) or ratio > float(
        cfg["v_shape_ratio"]
    ):
        return "INCONCLUSIVE", text
    return "PASS", text
