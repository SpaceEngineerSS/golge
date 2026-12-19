"""Single-event search: a box matched filter over a duration grid.

For a box of duration d centred at t, the depth is the mean deficit of the
detrended flux inside the box, and its uncertainty follows Pont et al. (2006):
sigma = sqrt(sigma_w^2 / n + sigma_r(d)^2), with sigma_w and sigma_r(d)
measured per sector. SNR = depth / sigma.

The search pass detrends once per trial duration (window k * d, clipped), so
each duration is searched on its own residuals. Events at or above the
detection threshold are then measured again by ``refine`` on residuals from a
detrend that excludes the event from the trend fit (the masked pass).
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

from golge.search.noise import red_noise, robust_sigma
from golge.search.stitch import StarLightCurve

HOURS_PER_DAY = 24.0
MIN_POINTS = 10


@dataclass(frozen=True, slots=True)
class SingleEvent:
    """A box-shaped dip found in one sector."""

    t0_btjd: float
    duration_days: float
    depth: float
    depth_err: float
    snr: float
    coverage: float
    n_points: int
    sector: int
    product: str
    sigma_w: float
    sigma_r: float
    window_days: float
    t0_err_days: float = float("nan")


def duration_grid(cfg: Mapping[str, Any], t14_max_days: float) -> list[float]:
    """Return trial durations in days, log spaced from min_hours to T14_max."""
    durations = []
    d = float(cfg["min_hours"]) / HOURS_PER_DAY
    top = max(t14_max_days, d)
    while d <= top * 1.0001:
        durations.append(d)
        d *= float(cfg["step_factor"])
    return durations


def box_statistics(
    time: np.ndarray,
    residual: np.ndarray,
    centres: np.ndarray,
    duration_days: float,
    cumulative: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """Return the mean residual and the point count in boxes around each centre.

    ``cumulative`` (``cumulative_sum(residual)``) may be passed when one
    residual is boxed many times.
    """
    if cumulative is None:
        cumulative = cumulative_sum(residual)
    lo = np.searchsorted(time, centres - duration_days / 2, side="left")
    hi = np.searchsorted(time, centres + duration_days / 2, side="right")
    n = hi - lo
    sums = cumulative[hi] - cumulative[lo]
    with np.errstate(invalid="ignore", divide="ignore"):
        mean = np.where(n > 0, sums / np.maximum(n, 1), np.nan)
    return mean, n


def cumulative_sum(residual: np.ndarray) -> np.ndarray:
    """Return the running sum of a residual with a leading zero, for ``box_statistics``."""
    return np.concatenate([[0.0], np.cumsum(residual)])


def _box_trials(
    t: np.ndarray,
    residual: np.ndarray,
    noise: tuple[float, float],
    boxes: tuple[np.ndarray, float],
    cadence_days: float,
) -> dict[str, np.ndarray]:
    """Return depth, uncertainty, SNR, coverage and counts for boxes of one duration."""
    sigma_w, sigma_r = noise
    centres, d = boxes
    mean, n = box_statistics(t, residual, centres, d)
    sigma = np.sqrt(sigma_w**2 / np.maximum(n, 1) + sigma_r**2)
    depth = -mean
    return {
        "depth": depth,
        "sigma": sigma,
        "snr": depth / sigma,
        "coverage": n * cadence_days / d,
        "n": n,
    }


def _trial(
    box: Mapping[str, np.ndarray],
    index: int,
    centres: np.ndarray,
    d: float,
    noise: tuple[float, float],
) -> dict[str, float]:
    return {
        "t0_btjd": float(centres[index]),
        "duration_days": float(d),
        "depth": float(box["depth"][index]),
        "depth_err": float(box["sigma"][index]),
        "snr": float(box["snr"][index]),
        "coverage": float(min(box["coverage"][index], 1.0)),
        "n_points": int(box["n"][index]),
        "sigma_w": noise[0],
        "sigma_r": noise[1],
    }


def search_sector(
    time: np.ndarray,
    flux_by_duration: Sequence[np.ndarray],
    cadence_days: float,
    durations: Sequence[float],
    cfg: Mapping[str, Any],
) -> list[dict[str, float]]:
    """Return every trial above ``record_snr`` in one sector, before merging.

    ``flux_by_duration[i]`` is the sector's detrended flux for ``durations[i]``.
    """
    trials: list[dict[str, float]] = []
    min_duration = int(cfg["min_cadences"]) * cadence_days
    for d, flux in zip(durations, flux_by_duration, strict=True):
        if d < min_duration * (1.0 - 1e-9):
            continue
        finite = np.isfinite(flux)
        t, residual = time[finite], flux[finite] - 1.0
        if t.size < MIN_POINTS:
            continue
        sigma_w = robust_sigma(residual)
        noise = (sigma_w, red_noise(t, residual, d, sigma_w))
        step = d * float(cfg["step_fraction"])
        centres = np.arange(t.min() + d / 2, t.max() - d / 2 + step / 2, step)
        if centres.size == 0:
            continue
        box = _box_trials(t, residual, noise, (centres, d), cadence_days)
        keep = (box["coverage"] >= float(cfg["min_coverage"])) & (
            box["snr"] >= float(cfg["record_snr"])
        )
        trials.extend(_trial(box, int(i), centres, d, noise) for i in np.flatnonzero(keep))
    return trials


TRAPEZOID_INGRESS = 0.1


def _trapezoid(t: np.ndarray, t0: float, depth: float, duration: float) -> np.ndarray:
    """Return a trapezoid dip: full depth inside, linear ingress and egress of 10% each."""
    half = duration / 2
    edge = max(TRAPEZOID_INGRESS * duration, 1e-6)
    x = np.abs(t - t0)
    shape = np.clip((half - x) / edge, 0.0, 1.0)
    return np.asarray(-depth * shape, dtype=float)


def fit_t0(
    t: np.ndarray,
    residual: np.ndarray,
    guess: tuple[float, float, float],
    noise: tuple[float, float],
) -> tuple[float, float]:
    """Return a trapezoid least-squares mid-time and its uncertainty.

    Parameters
    ----------
    t, residual
        Cadences and residual flux (flux - 1) around the event.
    guess
        Starting mid-time, duration and depth.
    noise
        White and red noise (sigma_w, sigma_r at the event duration).

    Returns
    -------
    tuple of float
        Fitted mid-time and its one-sigma uncertainty, from the fit covariance
        with the residual scatter, inflated by the red-noise factor
        sqrt(1 + n sigma_r^2 / sigma_w^2) for n in-transit points; NaN when the
        fit fails or its uncertainty carries no information (below).

    Notes
    -----
    The fit holds the mid-time within one duration of its start. When no
    cadence, or a cadence on one ramp only, samples the trapezoid's ingress
    and egress (a one-hour event at the 10-minute cadence), a shift of the
    mid-time changes nothing in the model, J^T J loses rank, and its inverse
    is either an error (NaN here) or, when rounding leaves it barely
    invertible, a number of any size: 2.9e5 days for a promoted single TCE of
    campaign 2, and another number on another platform
    (docs/reports/p3-platform-equivalence.md). An uncertainty larger than the
    bound the fit itself imposes, one duration, is not a measurement: it is
    returned as NaN, the same as the failed inverse, and the caller applies
    its rule for a missing uncertainty (``refine``: half the box step).
    """
    from scipy.optimize import least_squares  # noqa: PLC0415

    t0, duration, depth = guess
    near = np.abs(t - t0) < 1.5 * duration
    if near.sum() < 5:  # noqa: PLR2004
        return float("nan"), float("nan")
    tt, rr = t[near], residual[near]

    def resid(params: np.ndarray) -> np.ndarray:
        return np.asarray(rr - _trapezoid(tt, params[0], params[1], params[2]), dtype=float)

    try:
        fit = least_squares(
            resid,
            x0=[t0, max(depth, 1e-6), duration],
            bounds=([t0 - duration, 0.0, 0.5 * duration], [t0 + duration, 1.0, 2.0 * duration]),
        )
        jac = fit.jac
        dof = max(rr.size - 3, 1)
        variance = float(np.sum(fit.fun**2) / dof)
        cov = np.linalg.inv(jac.T @ jac) * variance
    except (ValueError, np.linalg.LinAlgError):
        return float("nan"), float("nan")
    sigma_w, sigma_r = noise
    n_in = int(np.sum(np.abs(tt - fit.x[0]) < fit.x[2] / 2))
    beta = np.sqrt(1.0 + n_in * sigma_r**2 / sigma_w**2) if sigma_w > 0 else 1.0
    error = float(np.sqrt(max(cov[0, 0], 0.0)) * beta)
    # Beyond the fit's own bound on the mid-time (Notes): no information.
    if not error <= duration:
        return float(fit.x[0]), float("nan")
    return float(fit.x[0]), error


def refine(
    sector_data: tuple[np.ndarray, np.ndarray, float],
    event: SingleEvent,
    durations: Sequence[float],
    cfg: tuple[Mapping[str, Any], Mapping[str, Any]],
) -> dict[str, float] | None:
    """Measure an event again on masked-detrend flux of its sector.

    Parameters
    ----------
    sector_data
        The sector's cadences, its flux detrended with the event excluded from
        the trend fit, and its cadence in days.
    event
        The search-pass event.
    durations
        The search duration grid.
    cfg
        The ``[single]`` table of ``configs/search.toml`` and the ``[masked]``
        table of ``configs/detrend.toml``.

    Returns
    -------
    dict or None
        The highest-SNR box near the event, with its noise terms; None when no
        box has enough coverage or when the best box does not dim (SNR <= 0).
        Noise is measured outside the masked span, and every box stays inside it.
    """
    time, flux, _ = sector_data
    single_cfg, _ = cfg
    finite = np.isfinite(flux)
    t, residual = time[finite], flux[finite] - 1.0
    best: dict[str, float] | None = None
    for trial in _masked_boxes(sector_data, event, durations, cfg):
        if best is None or trial["snr"] > best["snr"]:
            best = trial
    if best is not None and not best["snr"] > 0:
        # No box near the event dims: the masked pass found no event, which the
        # caller counts as a failed measurement (docs/reports/p3-masked-pass-sign.md).
        return None
    if best is not None:
        # Mid-time uncertainty: trapezoid fit, floored at half the box step.
        _, err = fit_t0(
            t,
            residual,
            (best["t0_btjd"], best["duration_days"], best["depth"]),
            (best["sigma_w"], best["sigma_r"]),
        )
        floor = 0.5 * float(single_cfg["step_fraction"]) * best["duration_days"]
        best["t0_err_days"] = max(err, floor) if np.isfinite(err) else floor
    return best


def _masked_boxes(
    sector_data: tuple[np.ndarray, np.ndarray, float],
    event: SingleEvent,
    durations: Sequence[float],
    cfg: tuple[Mapping[str, Any], Mapping[str, Any]],
) -> list[dict[str, float]]:
    """Return the masked pass's best box at each trial duration near the event's.

    One box per duration of the grid within ``[masked] duration_steps`` of the
    event's: the highest-SNR one with enough coverage whose centre is within
    reach of the event and which stays inside the masked span. Noise is
    measured outside that span.
    """
    time, flux, cadence_days = sector_data
    single_cfg, masked_cfg = cfg
    finite = np.isfinite(flux)
    t, residual = time[finite], flux[finite] - 1.0
    half_width = 0.5 * float(masked_cfg["width_factor"]) * event.duration_days
    outside = np.abs(t - event.t0_btjd) >= half_width
    if outside.sum() < MIN_POINTS:
        return []
    sigma_w = robust_sigma(residual[outside])
    index = int(np.argmin(np.abs(np.asarray(durations) - event.duration_days)))
    steps = int(masked_cfg["duration_steps"])
    out = []
    for d in durations[max(0, index - steps) : index + steps + 1]:
        reach = min(float(masked_cfg["t0_half_width"]) * d, half_width - d / 2)
        if reach < 0:
            continue
        step = d * float(single_cfg["step_fraction"])
        centres = event.t0_btjd + np.arange(-reach, reach + step / 2, step)
        noise = (sigma_w, red_noise(t[outside], residual[outside], d, sigma_w))
        box = _box_trials(t, residual, noise, (centres, d), cadence_days)
        ok = box["coverage"] >= float(single_cfg["min_coverage"])
        if not ok.any():
            continue
        pick = int(np.flatnonzero(ok)[np.argmax(box["snr"][ok])])
        out.append(_trial(box, pick, centres, d, noise))
    return out


def duration_trials(
    sector_data: tuple[np.ndarray, np.ndarray, float],
    event: SingleEvent,
    durations: Sequence[float],
    cfg: tuple[Mapping[str, Any], Mapping[str, Any]],
) -> tuple[tuple[float, float, float, float], ...]:
    """Return (duration, depth, depth error, SNR) of the masked pass at each trial duration.

    The same boxes ``refine`` chooses its best from. The duo depth test
    compares two events at one common duration from these
    (``golge.search.duo.common_duration_depths``): a box wider than the
    transit measures a shallower depth, and the depth error holds noise only.
    """
    return tuple(
        (
            float(trial["duration_days"]),
            float(trial["depth"]),
            float(trial["depth_err"]),
            float(trial["snr"]),
        )
        for trial in _masked_boxes(sector_data, event, durations, cfg)
    )


def merge(trials: list[dict[str, float]], merge_durations: float) -> list[dict[str, float]]:
    """Keep the highest-SNR trial of every cluster of overlapping trials."""
    accepted: list[dict[str, float]] = []
    for trial in sorted(trials, key=lambda x: -x["snr"]):
        clash = any(
            abs(trial["t0_btjd"] - other["t0_btjd"])
            < merge_durations * max(trial["duration_days"], other["duration_days"])
            for other in accepted
        )
        if not clash:
            accepted.append(trial)
    return accepted


def search(
    lc: StarLightCurve,
    flux_by_duration: Sequence[np.ndarray],
    durations: Sequence[float],
    windows: Mapping[int, Sequence[float]],
    cfg: Mapping[str, Any],
) -> list[SingleEvent]:
    """Run the matched filter sector by sector and return merged events.

    ``flux_by_duration[i]`` is the star's detrended flux for ``durations[i]``
    and ``windows[sector][i]`` the window that produced it. Events are
    returned down to ``record_snr`` so the false-alarm curves can be built;
    detection applies the per-product ``snr_threshold`` downstream.
    """
    events: list[SingleEvent] = []
    for value in np.unique(lc.sector):
        members = lc.sector == value
        cadence_days = float(np.median(lc.cadence_s[members])) / 86400.0
        trials = search_sector(
            lc.time[members], [f[members] for f in flux_by_duration], cadence_days, durations, cfg
        )
        name = str(lc.product[members][0])
        window_of = dict(zip(durations, windows[int(value)], strict=True))
        events.extend(
            SingleEvent(
                t0_btjd=t["t0_btjd"],
                duration_days=t["duration_days"],
                depth=t["depth"],
                depth_err=t["depth_err"],
                snr=t["snr"],
                coverage=t["coverage"],
                n_points=int(t["n_points"]),
                sector=int(value),
                product=name,
                sigma_w=t["sigma_w"],
                sigma_r=t["sigma_r"],
                window_days=float(window_of[t["duration_days"]]),
            )
            for t in merge(trials, float(cfg["merge_durations"]))
        )
    return events
