"""Minimal transit fits for the gate (Phase 3 plan P3.3, decision Q2): batman with dynesty.

A single, duo or periodic transit is fitted to a detrended light curve with a
Gaussian likelihood, giving posteriors for the gate's parameters: period,
mid-time, radius ratio and duration (T14). The full Phase 5 fits stay in
Phase 5.

Limb darkening enters through Gaussian priors on the quadratic coefficients
(u1, u2), given by the caller; the gate uses the Claret (2017) TESS tables
through the catalog adapter (Phase 3 plan, correction 5), which this module
does not read.
"""

import math
import time as clock
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import batman
import numpy as np
from scipy.stats import norm

# Period used for single events: long enough that one transit is in the data,
# so the model has one event; it does not enter any reported value.
SINGLE_PERIOD_DAYS = 1.0e4


@dataclass(frozen=True, slots=True)
class FitResult:
    """Posterior medians and standard deviations of the gate parameters."""

    kind: str
    values: dict[str, float]
    errors: dict[str, float]
    log_evidence: float
    n_samples: int
    converged: bool = True
    ncall: int = 0


def light_curve(time: np.ndarray, t0: float, period: float, shape: Sequence[float]) -> np.ndarray:
    """Return a batman quadratic limb-darkened transit; ``shape`` is (T14, k, b, u1, u2).

    a/R* follows from T14, k, b and P (Winn 2010, eq. 14, small-angle form,
    as in golge.search.t0_calibration).
    """
    t14, k, b, u1, u2 = (float(v) for v in shape)
    params = batman.TransitParams()
    params.t0, params.per, params.rp = t0, period, k
    chord = math.sqrt(max((1 + k) ** 2 - b**2, 1e-12))
    params.a = max(period * chord / (math.pi * t14), 1.0 + 1e-6)
    params.inc = math.degrees(math.acos(min(b / params.a, 1.0)))
    params.ecc, params.w = 0.0, 90.0
    params.u, params.limb_dark = [u1, u2], "quadratic"
    return np.asarray(batman.TransitModel(params, time).light_curve(params))


def t23_from_t14(t14: float, k: float, b: float) -> float:
    """Return the flat-bottom duration T23 from T14 (Winn 2010, eqs. 14-15, small-angle form).

    Used where a literature duration is T23 and ours is T14 (Phase 3 plan,
    correction 4). NaN for a grazing transit, which has no flat bottom.
    """
    outer, inner = (1 + k) ** 2 - b**2, (1 - k) ** 2 - b**2
    if inner <= 0 or outer <= 0:
        return float("nan")
    return float(t14 * math.sqrt(inner / outer))


@dataclass(frozen=True, slots=True)
class Start:
    """Starting values (from the search) that centre the priors."""

    kind: str
    t0: float
    t14: float
    depth: float
    period: float | None = None
    period_err: float | None = None
    t0_2: float | None = None
    period_half_width: float | None = None


@dataclass(frozen=True, slots=True)
class Ephemeris:
    """A linear ephemeris fitted to per-epoch event times (``refine_ephemeris``).

    ``t0`` is at epoch 0 of the start; ``half_width`` is the period prior's
    half-width; ``epochs`` and ``times`` are the events used.
    """

    t0: float
    period: float
    period_err: float
    half_width: float
    epochs: tuple[int, ...]
    times: tuple[float, ...]


# Passes of select-then-fit in refine_ephemeris: a cap against a selection
# that alternates between two sets; a stable selection ends the loop sooner.
MAX_REFINE_PASSES = 10


def linear_ephemeris(
    epochs: np.ndarray, times: np.ndarray, errors: np.ndarray
) -> tuple[float, float, float]:
    """Return (T0, P, sigma_P) of the weighted least-squares line time = T0 + epoch x P.

    The covariance is scaled by the reduced chi-square when it exceeds 1 and
    there are more than two epochs, so a scatter larger than the stated
    errors widens sigma_P; it is never narrowed.
    """
    weights = 1.0 / errors**2
    design = np.column_stack([np.ones(epochs.size), epochs.astype(float)])
    cov = np.linalg.inv(design.T @ (design * weights[:, None]))
    coef = cov @ (design.T @ (weights * times))
    dof = epochs.size - 2
    if dof > 0:
        chi2 = float(np.sum(weights * (times - design @ coef) ** 2))
        cov = cov * max(1.0, chi2 / dof)
    return float(coef[0]), float(coef[1]), float(np.sqrt(cov[1, 1]))


def _clipped_fit(
    n: np.ndarray, data: tuple[np.ndarray, np.ndarray], index: list[int], clip: float
) -> tuple[list[int], tuple[float, float, float]]:
    """Fit the line, dropping the worst event while it lies beyond ``clip`` of its errors.

    One event at a time, and never below two; returns the kept indices and the fit.
    """
    times, errors = data
    while True:
        at = np.asarray(index)
        fit = linear_ephemeris(n[at], times[at], errors[at])
        if len(index) <= 2:  # noqa: PLR2004 - a line needs two epochs
            return index, fit
        off = np.abs(times[at] - fit[0] - n[at] * fit[1]) / errors[at]
        worst = int(np.argmax(off))
        if off[worst] <= clip:
            return index, fit
        index = [i for k, i in enumerate(index) if k != worst]


def refine_ephemeris(
    events: tuple[np.ndarray, np.ndarray, np.ndarray],
    start: Start,
    cfg: Mapping[str, Any],
    step_fraction: float,
) -> Ephemeris | None:
    """Return a periodic start's ephemeris refined on the search's own per-epoch events.

    ``events``: (mid-time, mid-time error, SNR) of the search's recorded
    single events. An event belongs to the epoch n nearest it on the current
    ephemeris when it lies within ``period_refine_window_durations`` x T14 +
    ``period_refine_window_sigmas`` x |n| x sigma_P of it (at most half a
    period); per epoch the highest-SNR event is kept. The line is fitted
    (``linear_ephemeris``), events beyond ``period_refine_clip_sigmas`` of
    their errors from it dropped one at a time, and the selection repeated on the new ephemeris
    until it no longer changes. The prior half-width is
    ``period_prior_sigmas`` x sigma_P, floored at ``period_refine_floor_steps``
    search grid steps (``step_fraction`` x T14) over the epoch span, the
    period change that moves the outermost event by that much. None with
    fewer than two epochs: the start's prior is then kept.
    """
    times, errors, snrs = (np.asarray(a, dtype=float) for a in events)
    usable = np.isfinite(times) & np.isfinite(errors) & (errors > 0) & np.isfinite(snrs)
    times, errors, snrs = times[usable], errors[usable], snrs[usable]
    if start.period is None or times.size < 2:  # noqa: PLR2004 - a line needs two points
        return None
    t0, period = start.t0, float(start.period)
    period_err = float(start.period_err) if start.period_err is not None else 0.0
    period_err = period_err if np.isfinite(period_err) else 0.0
    chosen: tuple[int, ...] = ()
    kept: list[int] = []
    for _ in range(MAX_REFINE_PASSES):
        n = np.round((times - t0) / period)
        window = np.minimum(
            float(cfg["period_refine_window_durations"]) * start.t14
            + float(cfg["period_refine_window_sigmas"]) * np.abs(n) * period_err,
            0.5 * period,
        )
        best: dict[int, int] = {}
        for i in np.flatnonzero(np.abs(times - t0 - n * period) < window):
            epoch = int(n[i])
            if epoch not in best or snrs[i] > snrs[best[epoch]]:
                best[epoch] = int(i)
        selection = tuple(sorted(best.values()))
        if len(selection) < 2:  # noqa: PLR2004 - a line needs two epochs
            return None
        if selection == chosen:
            break
        chosen = selection
        kept, (t0, period, period_err) = _clipped_fit(
            n, (times, errors), list(chosen), float(cfg["period_refine_clip_sigmas"])
        )
    index = np.asarray(kept)
    epochs = np.round((times[index] - t0) / period).astype(int)
    span = int(epochs.max() - epochs.min())
    floor = float(cfg["period_refine_floor_steps"]) * step_fraction * start.t14 / span
    return Ephemeris(
        t0=t0,
        period=period,
        period_err=period_err,
        half_width=max(float(cfg["period_prior_sigmas"]) * period_err, floor),
        epochs=tuple(int(e) for e in epochs),
        times=tuple(float(t) for t in times[index]),
    )


def window_durations(cfg: Mapping[str, Any]) -> float:
    """Return the half-width of a fit's data window, in search durations.

    Half the longest duration the T14 prior allows (``t14_prior_factor``
    search durations) plus ``baseline_durations`` of out-of-transit data on
    each side, so the window follows the prior.
    """
    return 0.5 * float(cfg["t14_prior_factor"]) + float(cfg["baseline_durations"])


def wall_limit(cfg: Mapping[str, Any], n_points: int) -> float:
    """Return the wall-time safety limit of a fit of ``n_points`` points, in seconds.

    ``wall_seconds`` up to ``wall_reference_points`` points, and in proportion
    to the number of points above that (a likelihood call costs time in
    proportion to the points). Without the reference, ``wall_seconds``;
    without either, no limit. ``maxcall`` stays the primary budget.
    """
    if "wall_seconds" not in cfg:
        return math.inf
    scale = (
        max(1.0, n_points / float(cfg["wall_reference_points"]))
        if ("wall_reference_points" in cfg)
        else 1.0
    )
    return float(cfg["wall_seconds"]) * scale


# Fewer out-of-window points than this in a sector: its noise is not measured.
MIN_NOISE_POINTS = 20


def measured_error(  # noqa: PLR0913 - one sector's data, its events and three scales
    time: np.ndarray,
    flux: np.ndarray,
    events: Sequence[float],
    *,
    duration_days: float,
    half_width_days: float,
    cadence_days: float,
) -> dict[str, float] | None:
    """Return a sector's per-point error from its own scatter, inflated for red noise.

    The likelihood is white. Correlated noise at the transit timescale then
    makes the posterior too narrow (Pont, Zucker & Queloz 2006, MNRAS 373,
    231; UNVERIFIED reference, from memory). The standard remedy is used
    (the "time-averaging" factor of Winn et al. 2008, ApJ 683, 1076;
    UNVERIFIED reference, from memory): every point's error is
    sigma_w x beta, with beta = sqrt(1 + n sigma_r^2 / sigma_w^2), n the
    number of cadences in one duration, and sigma_w and sigma_r(duration)
    measured as the search measures them (``golge.search.noise``), on the
    sector's detrended flux outside ``half_width_days`` of every fitted
    event. None when too few such points remain or the scatter is not
    positive; the reported errors are then used.
    """
    from golge.search.noise import red_noise, robust_sigma  # noqa: PLC0415

    finite = np.isfinite(flux)
    t, residual = time[finite], flux[finite] - 1.0
    outside = np.ones(t.size, dtype=bool)
    for event in events:
        outside &= np.abs(t - event) >= half_width_days
    if outside.sum() < MIN_NOISE_POINTS:
        return None
    sigma_w = robust_sigma(residual[outside])
    if not np.isfinite(sigma_w) or sigma_w <= 0:
        return None
    sigma_r = red_noise(t[outside], residual[outside], duration_days, sigma_w)
    sigma_r = float(sigma_r) if np.isfinite(sigma_r) else 0.0
    n_in = max(1.0, duration_days / cadence_days)
    beta = float(np.sqrt(1.0 + n_in * sigma_r**2 / sigma_w**2))
    return {"sigma_w": float(sigma_w), "sigma_r": sigma_r, "beta": beta, "error": sigma_w * beta}


def _names(kind: str) -> list[str]:
    base = ["t0", "t14", "k", "b", "u1", "u2"]
    if kind == "periodic":
        return [*base, "period"]
    if kind == "duo":
        return [*base, "t0_2"]
    return base


def reference_epoch(time: np.ndarray, start: Start) -> int:
    """Return the epoch of a periodic start nearest the mean epoch of its in-transit points.

    The mid-time is sampled at this epoch, near the middle of the data, where
    it is least correlated with the period (0 for singles and duos, and for a
    periodic start without points near its transits).
    """
    if start.kind != "periodic" or not start.period:
        return 0
    epoch = np.round((time - start.t0) / start.period)
    near = np.abs(time - start.t0 - epoch * start.period) < start.t14
    return int(np.round(np.mean(epoch[near]))) if near.any() else 0


def prior_transform(
    start: Start,
    ld_prior: Mapping[str, tuple[float, float]],
    n_ref: int,
    t14_factor: float,
) -> Callable[[np.ndarray], np.ndarray]:
    """Return the prior transform (see ``fit_transit``).

    The mid-time is at epoch ``n_ref``; T14 is log-uniform within
    ``t14_factor`` of the start's duration, each way.
    """
    k_max = 2.0 * math.sqrt(max(start.depth, 1e-8))
    period = float(start.period) if start.period is not None else 0.0
    period_err = float(start.period_err) if start.period_err is not None else 0.01 * period
    half_width = (
        float(start.period_half_width) if start.period_half_width is not None else 5.0 * period_err
    )
    second = float(start.t0_2) if start.t0_2 is not None else 0.0
    centre = start.t0 + n_ref * period

    def transform(cube: np.ndarray) -> np.ndarray:
        x = np.empty(cube.size)
        x[0] = centre + (cube[0] - 0.5) * start.t14
        x[1] = start.t14 * t14_factor ** (2.0 * cube[1] - 1.0)
        x[2] = cube[2] * k_max
        x[3] = cube[3] * 0.999
        x[4] = norm.ppf(cube[4], *ld_prior["u1"])
        x[5] = norm.ppf(cube[5], *ld_prior["u2"])
        if start.kind == "periodic":
            x[6] = period + (cube[6] - 0.5) * 2.0 * half_width
        if start.kind == "duo":
            x[6] = second + (cube[6] - 0.5) * start.t14
        return x

    return transform


def _model(time: np.ndarray, kind: str) -> Callable[[np.ndarray], np.ndarray]:
    """Return the model flux for a parameter vector (see ``_names``)."""

    def model(x: np.ndarray) -> np.ndarray:
        shape = (x[1], x[2], x[3], x[4], x[5])
        if kind == "periodic":
            return light_curve(time, x[0], x[6], shape)
        out = light_curve(time, x[0], SINGLE_PERIOD_DAYS, shape)
        if kind == "duo":
            out = out * light_curve(time, x[6], SINGLE_PERIOD_DAYS, shape)
        return out

    return model


def fit_transit(
    data: tuple[np.ndarray, np.ndarray, np.ndarray],
    start: Start,
    ld_prior: Mapping[str, tuple[float, float]],
    cfg: Mapping[str, Any],
) -> FitResult:
    """Fit one TCE to (time, flux, flux_err); return the gate parameters' posteriors.

    Priors: mid-times uniform within half a duration of the start; T14
    log-uniform within the factor ``cfg`` t14_prior_factor of the start's;
    k uniform in (0, 2 sqrt(depth)); b uniform in [0, 1); u1, u2 Gaussian
    (``ld_prior``); the period of a periodic TCE uniform within 5 of its
    search errors, or within ``start.period_half_width`` when it is set
    (``refine_ephemeris``). A duo's period is not fitted: its alias set comes from the
    search.

    Sampler (``cfg``, optional): ``sample`` is dynesty's sampling method
    (default "auto": uniform within the ellipsoids for this model), and
    ``reference_epoch`` (default false) samples a periodic fit's mid-time at
    ``reference_epoch(time, start)`` instead of the start's epoch, with the
    same prior width. The reported mid-time is always at the start's epoch:
    each sample's T_ref - n_ref P.

    Budget (``cfg`` maxcall and wall_seconds, optional): a fit that passes
    either stops and is returned with ``converged`` False and no values. A fit
    within both follows the same sampler path as without them.
    """
    import dynesty  # noqa: PLC0415

    time, flux, flux_err = data
    names = _names(start.kind)
    model = _model(time, start.kind)
    deadline = clock.monotonic() + wall_limit(cfg, int(time.size))
    n_ref = reference_epoch(time, start) if bool(cfg.get("reference_epoch", False)) else 0

    def loglike(x: np.ndarray) -> float:
        if clock.monotonic() > deadline:
            raise _OverBudgetError
        if not (0.0 <= x[4] <= 1.0 and 0.0 <= x[4] + x[5] <= 1.0):
            return -1e300
        resid = (flux - model(x)) / flux_err
        return float(-0.5 * np.sum(resid**2))

    rng = np.random.default_rng(int(cfg["seed"]))
    maxcall = int(cfg["maxcall"]) if "maxcall" in cfg else None
    sampler = None
    try:
        sampler = dynesty.NestedSampler(
            loglike,
            prior_transform(start, ld_prior, n_ref, float(cfg["t14_prior_factor"])),
            len(names),
            nlive=int(cfg["nlive"]),
            sample=str(cfg.get("sample", "auto")),
            rstate=rng,
        )
        sampler.run_nested(dlogz=float(cfg["dlogz"]), maxcall=maxcall, print_progress=False)
    except _OverBudgetError:
        return _not_converged(start.kind, int(sampler.ncall) if sampler is not None else 0)
    if maxcall is not None and int(sampler.ncall) > maxcall:
        return _not_converged(start.kind, int(sampler.ncall))
    results = sampler.results
    weights = np.exp(results.logwt - results.logz[-1])
    samples = dynesty.utils.resample_equal(results.samples, weights / weights.sum(), rstate=rng)
    columns = {name: samples[:, i] for i, name in enumerate(names)}
    if n_ref:
        columns["t0"] = columns["t0"] - n_ref * columns["period"]
    gate = {
        "t0_btjd": columns["t0"],
        "duration_days": columns["t14"],
        "radius_ratio": columns["k"],
    }
    if start.kind == "periodic":
        gate["period_days"] = columns["period"]
    if start.kind == "duo":
        gate["t0_2_btjd"] = columns["t0_2"]
    return FitResult(
        kind=start.kind,
        values={k: float(np.median(v)) for k, v in gate.items()},
        errors={k: float(np.std(v)) for k, v in gate.items()},
        log_evidence=float(results.logz[-1]),
        n_samples=int(samples.shape[0]),
        ncall=int(sampler.ncall),
    )


class _OverBudgetError(Exception):
    """The fit passed its wall-time budget."""


def _not_converged(kind: str, ncall: int) -> FitResult:
    """Return the result of a fit stopped at its budget: no values."""
    return FitResult(
        kind=kind,
        values={},
        errors={},
        log_evidence=float("nan"),
        n_samples=0,
        converged=False,
        ncall=ncall,
    )
