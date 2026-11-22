"""Period aliases of a duo-transit: enumeration, pruning and weighting.

Two events dT apart allow the periods P_n = dT / n for every n with
P_n >= p_min_days. The alias predicts transits at t_m = t1 + m P_n, which is
t_m = (1 - m/n) t1 + (m/n) t2, so with independent event-time errors
sigma_m^2 = (1 - m/n)^2 sigma_1^2 + (m/n)^2 sigma_2^2 (``epoch_sigma``).

An alias is pruned only by an epoch whose timing window, t_m +/- timing_z
sigma_m extended by half a duration on each side, is covered by the light
curve to at least prune_min_coverage, and in which no box of the event's
duration centred anywhere in the window reaches (1 - depth_tolerance) of the
event depth within prune_n_sigma sigma (sigma with the red-noise term of Pont
et al. 2006).
Epochs whose window is only partly covered are counted as constrained in
place but not in time and never prune; epochs in sectors with FFI coverage
but no light curve are unconstrained and never prune.
Surviving aliases are weighted by how well the observed duration matches the
duration expected from the stellar density (Seager & Mallen-Ornelas 2003;
the method of Osborn et al. 2016) times the geometric transit probability,
which scales as P^(-2/3).

Cross-product epochs (operator decision 2026-11-16, before any gate search;
``configs/search.toml [aliases]``). Products measure different depths for
the same transit (``scripts/p3_product_depths.py``). The required depth at
an epoch is the events' depth carried to the epoch's product with
``product_depth_scale`` (each depth over its product's scale, times the
epoch product's scale), and when that product differs from the events' the
duo test's cross-product term (``[duo] cross_product_depth_frac`` times the
depth) joins the box's sigma in quadrature. When the events share one product
and that product's own light curve covers the epoch, the epoch is tested on
it instead, with neither term.
"""

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np

from golge.detrend.window import t14_days
from golge.search.noise import median, red_noise, robust_sigma
from golge.search.single import box_statistics, cumulative_sum


@dataclass(frozen=True, slots=True)
class Alias:
    """One candidate period of a duo-transit."""

    n: int
    period_days: float
    pruned: bool
    n_constrained: int
    n_unconstrained: int
    n_partial: int
    duration_likelihood: float
    geometric_prior: float
    weight: float


def predicted_epochs(t1: float, period: float, start: float, stop: float) -> np.ndarray:
    """Return transit times t1 + m P inside [start, stop], excluding none."""
    m_min = int(np.ceil((start - t1) / period))
    m_max = int(np.floor((stop - t1) / period))
    return t1 + period * np.arange(m_min, m_max + 1)


def duration_likelihood(
    duration: tuple[float, float],
    period_days: float,
    stellar: Mapping[str, float],
    rp_rs: float,
    n_b: int = 21,
) -> float:
    """Mean Gaussian likelihood of the observed duration over impact parameters.

    The impact parameter is uniform on [0, 1 + rp_rs); radius and mass are
    taken at the catalog value and at their one-sigma extremes, which spans
    the stellar-density uncertainty without a full integral. ``duration`` is
    the observed (value, uncertainty) in days.
    """
    duration_days, duration_err_days = duration
    values = []
    for radius, mass in (
        (stellar["radius_rsun"], stellar["mass_msun"]),
        (stellar["radius_min_rsun"], stellar["mass_max_msun"]),
        (stellar["radius_max_rsun"], stellar["mass_min_msun"]),
    ):
        for b in np.linspace(0.0, 1.0 + rp_rs, n_b, endpoint=False):
            model = t14_days(period_days, radius, mass, rp_rs, b)
            if model <= 0:
                continue
            values.append(np.exp(-0.5 * ((duration_days - model) / duration_err_days) ** 2))
    return float(np.mean(values)) if values else 0.0


def epoch_sigma(m: np.ndarray, n: int, sigmas: tuple[float, float]) -> np.ndarray:
    """Return the timing uncertainty of the predicted epochs t1 + m (t2 - t1) / n."""
    ratio = np.asarray(m, dtype=float) / n
    return np.sqrt((1.0 - ratio) ** 2 * sigmas[0] ** 2 + ratio**2 * sigmas[1] ** 2)


def _epoch_test(  # noqa: PLR0913 - one epoch of one alias, and the residual's running sum
    data: tuple[np.ndarray, np.ndarray, np.ndarray],
    epoch: tuple[float, float],
    event: tuple[float, float],
    noise: tuple[float, float],
    cfg: Mapping[str, Any],
    *,
    cumulative: np.ndarray | None = None,
    extra_sigma: float = 0.0,
) -> str:
    """Classify one predicted epoch as "prunes", "allows", "partial" or "none".

    ``cumulative`` is ``cumulative_sum`` of the residual, shared by all the
    epochs of a duo instead of recomputed for each (profile, 2026-11-04).
    ``extra_sigma`` (depth units) joins the box sigma in quadrature: the
    cross-product depth term.
    """
    t_good, residual, cadence = data
    centre, sigma_m = epoch
    duration, depth = event
    half = float(cfg["timing_z"]) * sigma_m
    lo, hi = centre - half - duration / 2, centre + half + duration / 2
    first, last = np.searchsorted(t_good, [lo, hi])
    if last <= first:
        return "none"
    step_days = median(cadence[first:last])
    covered = (last - first) * step_days / (hi - lo)
    if covered < float(cfg["prune_min_coverage"]):
        return "partial"
    step = max(duration * float(cfg["scan_step_fraction"]), 1e-4)
    centres = np.arange(centre - half, centre + half + step / 2, step)
    mean, count = box_statistics(t_good, residual, centres, duration, cumulative)
    sigma_w, sigma_r = noise
    sigma = np.sqrt(sigma_w**2 / np.maximum(count, 1) + sigma_r**2 + extra_sigma**2)
    usable = count * step_days / duration >= float(cfg["prune_min_coverage"])
    if not usable.any():
        return "partial"
    reach = -mean[usable] + float(cfg["prune_n_sigma"]) * sigma[usable]
    needed = (1.0 - float(cfg["depth_tolerance"])) * depth
    return "allows" if bool(np.any(reach >= needed)) else "prunes"


EpochRule = Callable[[float, float], tuple[str, float, float] | None]


def epoch_outcomes(  # noqa: PLR0913 - one alias, and the residual's running sum
    data: tuple[np.ndarray, np.ndarray, np.ndarray],
    timing: tuple[tuple[float, float], tuple[float, float]],
    n: int,
    event_noise: tuple[tuple[float, float], tuple[float, float]],
    cfg: Mapping[str, Any],
    *,
    cumulative: np.ndarray | None = None,
    rule: EpochRule | None = None,
) -> list[tuple[int, float, float, str]]:
    """Return (m, t_m, sigma_m, outcome) for every predicted epoch of alias n.

    timing is ((t1, t2), (sigma_1, sigma_2)) of the two events.

    ``outcome`` is "prunes", "allows", "partial" or "none" (``_epoch_test``).
    Epochs span the data and one period beyond each end; m = 0 and m = n are
    the events themselves and are left out. ``rule(t_m, sigma_m)``, when
    given, decides an epoch itself (the cross-product rule of
    ``enumerate_aliases``) and returns (outcome, depth, extra sigma), or None
    to test it as here.
    """
    t_good = data[0]
    (t1, t2), sigmas = timing
    period = (t2 - t1) / n
    if t_good.size:
        m_lo = int(np.floor((float(t_good.min()) - period - t1) / period))
        m_hi = int(np.ceil((float(t_good.max()) + period - t1) / period))
    else:
        m_lo = m_hi = 0
    ms = np.array([m for m in range(m_lo, m_hi + 1) if m not in (0, n)])
    sigma_m = epoch_sigma(ms, n, sigmas) if ms.size else np.zeros(0)
    event, noise = event_noise
    if cumulative is None:
        cumulative = cumulative_sum(data[1])
    out = []
    for m, sm in zip(ms, sigma_m, strict=True):
        centre = float(t1 + m * period)
        decided = rule(centre, float(sm)) if rule is not None else None
        outcome = (
            decided[0]
            if decided is not None
            else _epoch_test(data, (centre, float(sm)), event, noise, cfg, cumulative=cumulative)
        )
        out.append((int(m), centre, float(sm), outcome))
    return out


def _noise_of(time: np.ndarray, residual: np.ndarray, duration: float) -> tuple[float, float]:
    sigma_w = float(robust_sigma(residual)) if residual.size else float("nan")
    sigma_r = red_noise(time, residual, duration, sigma_w) if residual.size else 0.0
    return sigma_w, float(sigma_r) if np.isfinite(sigma_r) else 0.0


def _cross_product_rule(
    events: tuple[Mapping[str, Any], Mapping[str, Any]],
    coverage: Mapping[str, Any],
    duration_noise: tuple[float, tuple[float, float]],
    cfg: Mapping[str, Any],
) -> EpochRule | None:
    """Return the per-epoch rule for products (module docstring), or None without product labels.

    ``coverage["scale_key"]`` labels each cadence with its depth-scale key
    (``product_depth_scale``), each event carries its own ``scale_key``, and
    ``coverage["own"]`` (optional) is the events' product's own light curve
    (time, flux, cadence_days) where they share one product.
    """
    scale = cfg.get("product_depth_scale")
    labels = coverage.get("scale_key")
    keys = [e.get("scale_key") for e in events]
    if scale is None or labels is None or any(k is None for k in keys):
        return None
    duration, noise = duration_noise
    reference = 0.5 * sum(
        float(e["depth"]) / float(scale[str(k)]) for e, k in zip(events, keys, strict=True)
    )
    event_keys = {str(k) for k in keys}
    finite = np.isfinite(coverage["flux"])
    t_good = coverage["time"][finite]
    data = (t_good, coverage["flux"][finite] - 1.0, coverage["cadence_days"][finite])
    running = cumulative_sum(data[1])
    good_labels = np.asarray(labels, dtype=object)[finite]
    # Labels as integer codes once (np.unique sorts them), and the epoch
    # window by binary search on the times, which are sorted: the majority
    # label of a window is then a bincount over a slice, with ties going to
    # the first label in sorted order as before (performance, 2026-11-22:
    # a mask and np.unique per epoch made CVZ stars take hours).
    names, codes = np.unique(good_labels.astype(str), return_inverse=True)
    ordered = bool(np.all(np.diff(t_good) >= 0))
    frac = float(cfg["cross_product_depth_frac"])
    own = coverage.get("own")
    own_test = None
    if own is not None and len(event_keys) == 1:
        ok = np.isfinite(own["flux"])
        own_data = (own["time"][ok], own["flux"][ok] - 1.0, own["cadence_days"][ok])
        own_noise = _noise_of(own_data[0], own_data[1], duration)
        own_running = cumulative_sum(own_data[1])
        own_depth = reference * float(scale[next(iter(event_keys))])

        def own_test(centre: float, sigma_m: float) -> str:
            return _epoch_test(
                own_data,
                (centre, sigma_m),
                (duration, own_depth),
                own_noise,
                cfg,
                cumulative=own_running,
            )

    def rule(centre: float, sigma_m: float) -> tuple[str, float, float] | None:
        if own_test is not None:
            outcome = own_test(centre, sigma_m)
            if outcome in ("prunes", "allows"):
                return outcome, own_depth, 0.0
        half = float(cfg["timing_z"]) * sigma_m + duration / 2
        if ordered:
            lo = int(np.searchsorted(t_good, centre - half, side="left"))
            hi = int(np.searchsorted(t_good, centre + half, side="right"))
            if hi <= lo:
                return None
            counts = np.bincount(codes[lo:hi], minlength=len(names))
        else:
            window = (t_good >= centre - half) & (t_good <= centre + half)
            if not window.any():
                return None
            counts = np.bincount(codes[window], minlength=len(names))
        key = str(names[int(np.argmax(counts))])
        depth = reference * float(scale[key])
        extra = 0.0 if key in event_keys else frac * depth
        outcome = _epoch_test(
            data,
            (centre, sigma_m),
            (duration, depth),
            noise,
            cfg,
            cumulative=running,
            extra_sigma=extra,
        )
        return outcome, depth, extra

    return rule


def enumerate_aliases(
    events: tuple[Mapping[str, float], Mapping[str, float]],
    coverage: Mapping[str, np.ndarray],
    unconstrained_spans: Iterable[tuple[float, float]],
    stellar: Mapping[str, float],
    cfg: Mapping[str, Any],
) -> list[Alias]:
    """Return every alias of a duo with its pruning status and weight.

    Parameters
    ----------
    events
        The two events: ``t0_btjd``, ``t0_err_days``, ``duration_days``,
        ``duration_err_days``, ``depth``, ``depth_err``.
    coverage
        Light-curve coverage: ``time`` and detrended ``flux`` (NaN where
        masked), and ``cadence_days`` per cadence.
    unconstrained_spans
        (start, stop) of sectors with FFI coverage but no light curve.
    stellar
        Radius and mass with one-sigma limits, in solar units.
    cfg
        The ``[aliases]`` table of ``configs/search.toml``.
    """
    first_event, second_event = sorted(events, key=lambda e: e["t0_btjd"])
    t1, t2 = float(first_event["t0_btjd"]), float(second_event["t0_btjd"])
    sigmas = (float(first_event["t0_err_days"]), float(second_event["t0_err_days"]))
    gap = t2 - t1
    duration = 0.5 * (first_event["duration_days"] + second_event["duration_days"])
    duration_err = max(first_event["duration_err_days"], second_event["duration_err_days"])
    depth = 0.5 * (first_event["depth"] + second_event["depth"])
    rp_rs = float(np.sqrt(max(depth, 0.0)))
    time = coverage["time"]
    finite = np.isfinite(coverage["flux"])
    t_good = time[finite]
    residual = coverage["flux"][finite] - 1.0
    cadence = coverage["cadence_days"][finite]
    spans = list(unconstrained_spans)
    sigma_w = float(robust_sigma(residual)) if residual.size else float("nan")
    sigma_r = red_noise(t_good, residual, duration, sigma_w) if residual.size else 0.0
    noise = (sigma_w, float(sigma_r) if np.isfinite(sigma_r) else 0.0)
    rule = _cross_product_rule((first_event, second_event), coverage, (duration, noise), cfg)
    n_max = int(np.floor(gap / float(cfg["p_min_days"])))
    out: list[Alias] = []
    data = (t_good, residual, cadence)
    running = cumulative_sum(residual)
    for n in range(1, n_max + 1):
        period = gap / n
        table = epoch_outcomes(
            data,
            ((t1, t2), sigmas),
            n,
            ((duration, depth), noise),
            cfg,
            cumulative=running,
            rule=rule,
        )
        epochs = np.array([row[1] for row in table])
        outcomes = [row[3] for row in table]
        pruned = "prunes" in outcomes
        constrained = sum(o in ("prunes", "allows") for o in outcomes)
        partial = outcomes.count("partial")
        unconstrained = sum(
            int(np.sum((epochs >= start) & (epochs <= stop))) for start, stop in spans
        )
        likelihood = duration_likelihood((duration, duration_err), period, stellar, rp_rs)
        prior = period ** (-2.0 / 3.0)
        out.append(
            Alias(n, period, pruned, constrained, unconstrained, partial, likelihood, prior, 0.0)
        )
    total = sum(a.duration_likelihood * a.geometric_prior for a in out if not a.pruned)
    return [
        Alias(
            a.n,
            a.period_days,
            a.pruned,
            a.n_constrained,
            a.n_unconstrained,
            a.n_partial,
            a.duration_likelihood,
            a.geometric_prior,
            0.0 if a.pruned or total == 0 else a.duration_likelihood * a.geometric_prior / total,
        )
        for a in out
    ]
