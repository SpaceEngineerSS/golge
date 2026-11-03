"""Period aliases of a duo-transit: enumeration, pruning and weighting.

Two events dT apart allow the periods P_n = dT / n for every n with
P_n >= p_min_days. An alias is pruned when it predicts a transit inside
light-curve coverage that shows no such dip. Epochs that fall in sectors with
FFI coverage but no light curve are counted as unconstrained and never prune.
Surviving aliases are weighted by how well the observed duration matches the
duration expected from the stellar density (Seager & Mallen-Ornelas 2003;
the method of Osborn et al. 2016) times the geometric transit probability,
which scales as P^(-2/3).
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np

from golge.detrend.window import t14_days
from golge.search.single import box_statistics


@dataclass(frozen=True, slots=True)
class Alias:
    """One candidate period of a duo-transit."""

    n: int
    period_days: float
    pruned: bool
    n_constrained: int
    n_unconstrained: int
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
        The two events: ``t0_btjd``, ``duration_days``, ``duration_err_days``,
        ``depth``, ``depth_err``.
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
    event1, event2 = events
    t1, t2 = sorted((event1["t0_btjd"], event2["t0_btjd"]))
    gap = t2 - t1
    duration = 0.5 * (event1["duration_days"] + event2["duration_days"])
    duration_err = max(event1["duration_err_days"], event2["duration_err_days"])
    depth = 0.5 * (event1["depth"] + event2["depth"])
    rp_rs = float(np.sqrt(max(depth, 0.0)))
    time = coverage["time"]
    finite = np.isfinite(coverage["flux"])
    t_good = time[finite]
    residual = coverage["flux"][finite] - 1.0
    cadence = coverage["cadence_days"][finite]
    spans = list(unconstrained_spans)
    # The residual scatter is the same for every alias, so it is computed once.
    sigma_w = (
        float(1.4826 * np.median(np.abs(residual - np.median(residual))))
        if residual.size
        else float("nan")
    )
    n_max = int(np.floor(gap / float(cfg["p_min_days"])))
    out: list[Alias] = []
    for n in range(1, n_max + 1):
        period = gap / n
        span = (float(time.min()) - period, float(time.max()) + period)
        epochs = predicted_epochs(t1, period, *span)
        epochs = epochs[(np.abs(epochs - t1) > duration) & (np.abs(epochs - t2) > duration)]
        pruned = False
        constrained = 0
        if epochs.size and t_good.size:
            mean, count = box_statistics(t_good, residual, epochs, duration)
            index = np.clip(np.searchsorted(t_good, epochs), 0, t_good.size - 1)
            cov = count * cadence[index] / duration
            in_data = cov >= float(cfg["prune_min_coverage"])
            constrained = int(in_data.sum())
            if constrained:
                sigma = sigma_w / np.sqrt(np.maximum(count[in_data], 1))
                measured = -mean[in_data]
                pruned = bool(np.any(measured < depth - float(cfg["prune_n_sigma"]) * sigma))
        unconstrained = sum(
            int(np.sum((epochs >= start) & (epochs <= stop))) for start, stop in spans
        )
        likelihood = duration_likelihood((duration, duration_err), period, stellar, rp_rs)
        prior = period ** (-2.0 / 3.0)
        out.append(Alias(n, period, pruned, constrained, unconstrained, likelihood, prior, 0.0))
    total = sum(a.duration_likelihood * a.geometric_prior for a in out if not a.pruned)
    return [
        Alias(
            a.n,
            a.period_days,
            a.pruned,
            a.n_constrained,
            a.n_unconstrained,
            a.duration_likelihood,
            a.geometric_prior,
            0.0 if a.pruned or total == 0 else a.duration_likelihood * a.geometric_prior / total,
        )
        for a in out
    ]
