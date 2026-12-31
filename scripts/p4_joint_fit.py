# ruff: noqa: E501 - table rows and reasons are kept on one line each
"""The joint shape test T3J for stars whose dips share one period (docs/reports/p4-joint-fit.md).

Usage: python scripts/p4_joint_fit.py test [<workers>]
       python scripts/p4_joint_fit.py star <TIC>

``test`` runs J6b, the second and last test: 120 made-up systems in real light
curves, fitted and judged by the same functions as a real star. It writes
``<data>/previews/joint_fit/test2/`` (``draws.jsonl``, ``systems.jsonl``,
``result.json``) and goes on where it stopped. The first test (J6, not passed)
was run with this file at commit ``a4eb17e``; its results stay in ``test/`` and
its 120 stars are left out here. ``star`` refuses to run until
``result.json`` says that the test was passed; it reads the star's vetting
under ``previews/vetting2@<tag>/`` and writes ``previews/joint_fit/<TIC>/``.

J2 finds the period, J3 fits all dips with one transit model, J4 looks for the
signs of an eclipsing binary and J5 judges with T3's own levels. The values of
the rule stand here and in the file above, not in ``configs/``, which the
carry-over rule (ADR 0001) fixes. What the rule left to the code, settled
before any fit was run:

- The dips of a period are its covered epochs of at least ``DIP_SIGMA``. A
  covered epoch below that which is not too shallow agrees with the period but
  is not counted and not fitted.
- "The added ones together" is the weighted mean depth over its error.
- The errors of J4 are those of J2.

Every output is exploratory; nothing is called a planet.
"""

import json
import math
import sys
import time
from collections.abc import Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import batman
import dynesty
import numpy as np
import pandas as pd
from scipy.special import betaincinv, ndtr, ndtri

sys.path.insert(0, str(Path(__file__).resolve().parent))

from golge.campaign import prereg2
from golge.campaign.explore import RSUN_IN_RJUP, preview_dir
from golge.config import load_config
from golge.data.atomic import write_text
from golge.paths import data_dir
from golge.search.stitch import choose_products
from golge.vetting import aliases, neighbours, shape

LABEL = "exploratory; joint fit, post hoc for the stars it was written after"
PASS, FAIL, INCONCLUSIVE = prereg2.PASS, prereg2.FAIL, prereg2.INCONCLUSIVE
# J2
COVERAGE_MIN = 0.7
SHIFT_T14 = 0.25
STEPS_PER_T14 = 8
DIP_SIGMA = 4.0
TOGETHER_SIGMA = 7.0
MIN_DIPS = 3
PERIOD_MIN_DAYS = 1.0
MAX_ERROR_OF_DEPTH = 1.0 / 3.0
# J3: the eccentricity prior of Kipping (2013)
ECC_BETA = (0.867, 3.03)
NAMES = ("t0", "period", "k", "b", "rho", "u1", "u2", "ecc", "omega")
# J6b: the first test (J6) had the seed 20261231 and the folder "test"
SEED = 20270101
FIRST_TEST, TEST = "test", "test2"
EACH_KIND = 60
RADII_RJUP = {"planet": (0.5, 1.5), "companion": (2.5, 6.0)}
PERIODS_DAYS = (10.0, 60.0)
MAX_K = 0.5
DIPS = (3, 5)
TIME_ERROR_T14 = 0.1
DURATION_ERROR = 0.1
MIN_INTERVAL_SHARE = 0.9
MAX_COMPANIONS_PASSED = 3


# --- J2: the box depths and the period ----------------------------------------


@dataclass(frozen=True, slots=True)
class Boxes:
    """Box depths on a grid of ``STEPS_PER_T14`` centres per T14; NaN where not covered."""

    start: float
    step: float
    depth: np.ndarray
    error: np.ndarray
    # The largest depth within SHIFT_T14 of each centre: its index on the grid.
    best: np.ndarray
    stop: float

    def at(self, times: np.ndarray) -> np.ndarray:
        """Return the grid index of the largest depth near each time, -1 where none is covered."""
        i = np.rint((np.asarray(times) - self.start) / self.step).astype(np.int64)
        ok = (i >= 0) & (i < len(self.best))
        return np.where(ok, self.best[np.clip(i, 0, len(self.best) - 1)], -1)


def box_depths(points: pd.DataFrame, t14: float) -> Boxes:
    """Measure the box depths of width ``t14`` along every sector (J2.1)."""
    step = t14 / STEPS_PER_T14
    start = float(points["time_btjd"].min())
    n = int((float(points["time_btjd"].max()) - start) / step) + 2
    depth, error = np.full(n, np.nan), np.full(n, np.nan)
    for _, part in points.groupby("sector"):
        series = aliases.Series.of(part)
        lo = int((series.time[0] - start) / step)
        hi = min(n - 1, int((series.time[-1] - start) / step) + 1)
        d, e = np.full(hi - lo + 1, np.nan), np.full(hi - lo + 1, np.nan)
        for j in range(hi - lo + 1):
            seen = aliases.window(series, start + (lo + j) * step, t14)
            if seen is not None and seen.coverage >= COVERAGE_MIN and np.isfinite(seen.depth):
                d[j], e[j] = seen.depth, seen.error
        if not np.isfinite(d).any():
            continue
        spread = 1.4826 * float(np.nanmedian(np.abs(d - np.nanmedian(d))))
        depth[lo : hi + 1], error[lo : hi + 1] = d, np.fmax(e, spread)
    reach = round(SHIFT_T14 * STEPS_PER_T14)
    padded = np.pad(np.where(np.isfinite(depth), depth, -np.inf), reach, constant_values=-np.inf)
    near = np.lib.stride_tricks.sliding_window_view(padded, 2 * reach + 1)
    best = np.arange(n) - reach + np.argmax(near, axis=1)
    best = np.where(np.isfinite(near.max(axis=1)), best, -1)
    return Boxes(start, step, depth, error, best, start + (n - 1) * step)


@dataclass
class Ephemeris:
    """An accepted period with its dips: cycle numbers, times, depths and errors."""

    t0: float
    period: float
    cycles: list[int]
    times: list[float]
    depths: list[float]
    errors: list[float]


def _judge(  # noqa: PLR0913, PLR0917 - one ephemeris and what J2.4 reads
    boxes: Boxes, t0: float, period: float, vetted: Sequence[float], depth0: float, t14: float
) -> Ephemeris | str:
    """Apply J2.4 to one ephemeris; return it with its dips, or the condition that fails."""
    n = np.arange(
        math.ceil((boxes.start - t0) / period), math.floor((boxes.stop - t0) / period) + 1
    )
    i = boxes.at(t0 + n * period)
    n, i = n[i >= 0], i[i >= 0]
    d, e = boxes.depth[i], boxes.error[i]
    own = [int(np.rint((v - t0) / period)) for v in vetted]
    if any(abs(v - t0 - m * period) > SHIFT_T14 * t14 for v, m in zip(vetted, own, strict=True)):
        return "a vetted event lies off the epochs"
    mine = np.isin(n, own)
    tells = mine | (e < MAX_ERROR_OF_DEPTH * depth0)
    n, i, d, e, mine = n[tells], i[tells], d[tells], e[tells], mine[tells]
    if np.any(~mine & (depth0 - d > float(levels()["alias_sigma"]) * e)):
        return "a covered epoch without a dip"
    dip = mine | (d >= DIP_SIGMA * e)
    n, i, d, e, mine = n[dip], i[dip], d[dip], e[dip], mine[dip]
    if len(n) < MIN_DIPS or (~mine).sum() < 1:
        return "fewer than three dips"
    w = 1.0 / e**2
    added = ~mine
    if np.sum(d[added] * w[added]) / np.sqrt(np.sum(w[added])) < TOGETHER_SIGMA:
        return "the added dips together below the level"
    mean, mean_error = float(np.sum(w * d) / np.sum(w)), float(1.0 / np.sqrt(np.sum(w)))
    if np.any(np.abs(d - mean) > float(levels()["agree_sigma"]) * np.hypot(e, mean_error)):
        return "the depths disagree"
    times = boxes.start + i * boxes.step
    return Ephemeris(t0, period, n.tolist(), times.tolist(), d.tolist(), e.tolist())


def _refit(found: Ephemeris, vetted: Sequence[float]) -> tuple[float, float]:
    """Return the epoch and period fitted to the dips' times (the vetted ones as measured)."""
    n, t = np.array(found.cycles, dtype=float), np.array(found.times)
    for v in vetted:
        t[int(np.argmin(np.abs(t - v)))] = v
    slope, intercept = np.polyfit(n, t - t[0], 1)
    return float(intercept + t[0]), float(slope)


def find_period(boxes: Boxes, vetted: Sequence[float], t14: float) -> tuple[Ephemeris | None, str]:  # noqa: C901 - J2.2 to J2.5 in their order
    """Return the accepted period with the most dips (J2.2 to J2.5), or None and the reason."""
    ref = boxes.at(np.array([vetted[0]]))[0]
    if ref < 0:
        return None, "the vetted event is not covered"
    depth0, t0 = float(boxes.depth[ref]), float(vetted[0])
    reach = max(boxes.stop - t0, t0 - boxes.start)
    ratio = 1.0 + SHIFT_T14 * t14 / reach
    trials = PERIOD_MIN_DAYS * ratio ** np.arange(
        int(math.log(reach / PERIOD_MIN_DAYS) / math.log(ratio)) + 1
    )
    snr = np.where(boxes.best >= 0, boxes.depth[boxes.best] / boxes.error[boxes.best], np.nan)
    d = np.where(boxes.best >= 0, boxes.depth[boxes.best], np.nan)
    e = np.where(boxes.best >= 0, boxes.error[boxes.best], np.nan)
    blind = ~(e < MAX_ERROR_OF_DEPTH * depth0)
    # 1: a dip; -1: an epoch without one; 0: says nothing.
    vote = np.where(
        blind,
        0,
        np.where(
            depth0 - d > float(levels()["alias_sigma"]) * e, -1, np.where(snr >= DIP_SIGMA, 1, 0)
        ),
    )
    keep: list[float] = []
    lo = 0
    while lo < len(trials):
        size = max(1, min(4000, int(2e6 * trials[lo] / (boxes.stop - boxes.start))))
        part = trials[lo : lo + size]
        first = math.ceil((boxes.start - t0) / part[0])
        last = math.floor((boxes.stop - t0) / part[0])
        n = np.array([m for m in range(first, last + 1) if m != 0])
        if n.size:
            i = np.rint((t0 + part[:, None] * n[None, :] - boxes.start) / boxes.step).astype(
                np.int64
            )
            inside = (i >= 0) & (i < len(vote))
            v = np.where(inside, vote[np.clip(i, 0, len(vote) - 1)], 0)
            good = ~(v == -1).any(axis=1) & ((v == 1).sum(axis=1) >= MIN_DIPS - 1)
            keep.extend(part[good].tolist())
        lo += size
    accepted: dict[tuple[tuple[int, float], ...], Ephemeris] = {}
    for period in keep:
        found = _judge(boxes, t0, period, vetted, depth0, t14)
        for _ in range(3):  # the fitted period can bring in or lose a dip
            if isinstance(found, str):
                break
            found = _judge(boxes, *_refit(found, vetted), vetted, depth0, t14)
        if not isinstance(found, str):
            key = tuple((c, round(t / t14)) for c, t in zip(found.cycles, found.times, strict=True))
            accepted.setdefault(key, found)
    if not accepted:
        return None, "no period is accepted"
    most = max(len(f.cycles) for f in accepted.values())
    fullest = [f for f in accepted.values() if len(f.cycles) == most]
    longest = max(fullest, key=lambda f: f.period)
    span = max(longest.times) - min(longest.times)
    for other in fullest:
        m = max(1, round(longest.period / other.period))
        if abs(longest.period / m - other.period) * span / other.period > 0.5 * t14:
            return None, f"two periods fit: {longest.period:.4f} and {other.period:.4f} d"
    return longest, ""


# --- J3: the fit --------------------------------------------------------------


@dataclass
class JointResult:
    """Posterior summaries of the joint fit."""

    percentiles: dict[str, list[float]]
    grazing_probability: float
    radius_rjup_p2_5: float
    radius_rjup_p97_5: float
    log_evidence: float
    ncall: int
    samples: dict[str, np.ndarray] = field(repr=False, default_factory=dict)


class Curves:
    """The transit model on the cadences of every dip, one batman model per exposure time."""

    def __init__(self, dips: Sequence[shape.Data], t0: float, period: float) -> None:
        self.params = batman.TransitParams()
        p = self.params
        p.t0, p.per, p.rp, p.a, p.inc = t0, period, 0.1, 30.0, 90.0
        p.ecc, p.w, p.u, p.limb_dark = 0.0, 90.0, [0.4, 0.2], "quadratic"
        self.groups: list[tuple[Any, list[tuple[int, slice]]]] = []
        for cadence in sorted({round(d.cadence_days, 6) for d in dips}):
            members, times, at = [], [], 0
            for j, d in enumerate(dips):
                if round(d.cadence_days, 6) == cadence:
                    members.append((j, slice(at, at + len(d.time))))
                    times.append(d.time)
                    at += len(d.time)
            extra: dict[str, Any] = {}
            if cadence > shape.SUPERSAMPLE_ABOVE_DAYS:
                extra = {"supersample_factor": shape.SUPERSAMPLE, "exp_time": cadence}
            self.groups.append((batman.TransitModel(p, np.concatenate(times), **extra), members))
        self.count = len(dips)

    def flux(self, theta: Sequence[float] | np.ndarray) -> list[np.ndarray] | None:
        """Return the model of every dip, None for an orbit that touches the star or misses it."""
        t0, period, k, b, rho, u1, u2, ecc, omega = (float(v) for v in theta)
        a = float(shape.a_over_rstar(rho, period))
        if a * (1.0 - ecc) <= 1.0 + k:
            return None
        cos_i = b / a * (1.0 + ecc * math.sin(omega)) / (1.0 - ecc**2)
        if cos_i >= 1.0:
            return None
        p = self.params
        p.t0, p.per, p.rp, p.a, p.inc = t0, period, k, a, math.degrees(math.acos(cos_i))
        p.ecc, p.w, p.u = ecc, math.degrees(omega), [u1, u2]
        out: list[np.ndarray] = [np.empty(0)] * self.count
        for model, members in self.groups:
            curve = model.light_curve(p)
            for j, where in members:
                out[j] = curve[where]
        return out


def _chi2(data: shape.Data, model: np.ndarray, powers: np.ndarray) -> float:
    """Return the chi-square after the best quadratic baseline that multiplies the model."""
    design = powers * model
    normal, right = design @ design.T, design @ data.flux
    try:
        coef = np.linalg.solve(normal, right)
    except np.linalg.LinAlgError:
        return 1e300
    resid = data.flux - coef @ design
    return float(resid @ resid) / data.sigma**2


def joint_fit(
    dips: Sequence[shape.Data],
    found: Ephemeris,
    star: shape.Star,
    t14: float,
    cfg: Mapping[str, Any],
) -> JointResult:
    """Fit every dip with one transit model and summarise the posterior (J3)."""
    span = max(1, max(found.cycles) - min(found.cycles))
    first = found.t0 + min(found.cycles) * found.period
    half_period = 0.5 * t14 / span
    curves = Curves(dips, first, found.period)
    powers = []
    for d in dips:
        x = (d.time - d.time.mean()) / t14
        powers.append(np.vstack([np.ones_like(x), x, x**2]))
    known = np.isfinite(star.rho_solar) and star.rho_error_solar > 0
    floor = float(ndtr(-star.rho_solar / star.rho_error_solar)) if known else 0.0

    def transform(cube: np.ndarray) -> np.ndarray:
        k = MAX_K * cube[2]
        if known:
            rho = star.rho_solar + star.rho_error_solar * float(
                ndtri(floor + cube[4] * (1.0 - floor))
            )
        else:
            rho = 10.0 ** (-2.0 + 4.0 * cube[4])
        return np.array(
            [
                first + (cube[0] - 0.5) * t14,
                found.period + (2.0 * cube[1] - 1.0) * half_period,
                k,
                cube[3] * (1.0 + k),
                max(rho, 1e-6),
                star.u1 + star.ld_sigma * float(ndtri(cube[5])),
                star.u2 + star.ld_sigma * float(ndtri(cube[6])),
                float(betaincinv(*ECC_BETA, cube[7])),
                2.0 * math.pi * cube[8],
            ]
        )

    def loglike(theta: np.ndarray) -> float:
        flux = curves.flux(theta)
        if flux is None:
            return -1e300
        return -0.5 * sum(_chi2(d, m, x) for d, m, x in zip(dips, flux, powers, strict=True))

    rng = np.random.default_rng(int(cfg["fit_seed"]))
    sampler = dynesty.NestedSampler(
        loglike, transform, len(NAMES), nlive=int(cfg["fit_nlive"]), sample="rslice", rstate=rng
    )
    sampler.run_nested(dlogz=float(cfg["fit_dlogz"]), print_progress=False)
    results = sampler.results
    weights = np.exp(results.logwt - results.logz[-1])
    samples = dynesty.utils.resample_equal(results.samples, weights / weights.sum(), rstate=rng)
    col = {name: samples[:, i] for i, name in enumerate(NAMES)}
    a = shape.a_over_rstar(col["rho"], col["period"])
    speed = np.sqrt(1.0 - col["ecc"] ** 2) / (1.0 + col["ecc"] * np.sin(col["omega"]))
    circular, flat = shape.durations(col["period"], a, col["k"], col["b"])
    full, inner = circular * speed, flat * speed
    radius_rsun = rng.normal(star.radius_rsun, max(star.radius_error_rsun, 0.0), len(col["k"]))
    radius = col["k"] * radius_rsun * RSUN_IN_RJUP
    derived = {
        **col,
        "a_over_rstar": a,
        "t14_days": full,
        "t12_over_t14": np.divide(
            0.5 * (full - inner), full, out=np.full_like(full, np.nan), where=full > 0
        ),
        "radius_rjup": radius,
    }
    return JointResult(
        percentiles={
            n: [float(v) for v in np.nanpercentile(c, [16.0, 50.0, 84.0])]
            for n, c in derived.items()
        },
        grazing_probability=float(np.mean(col["b"] > 1.0 - col["k"])),
        radius_rjup_p2_5=float(np.nanpercentile(radius, 2.5)),
        radius_rjup_p97_5=float(np.nanpercentile(radius, 97.5)),
        log_evidence=float(results.logz[-1]),
        ncall=int(sampler.ncall),
        samples=col,
    )


# --- J4 and J5 ----------------------------------------------------------------


def levels() -> dict[str, Any]:
    """Return ``[vetting]`` of the configuration, whose levels the rule reuses."""
    if not _CFG:
        _CFG.update(load_config("exploratory")["vetting"])
    return _CFG


_CFG: dict[str, Any] = {}


def _mean(depths: np.ndarray, errors: np.ndarray) -> tuple[float, float]:
    w = 1.0 / errors**2
    return float(np.sum(w * depths) / np.sum(w)), float(1.0 / np.sqrt(np.sum(w)))


def binary_signs(boxes: Boxes, found: Ephemeris) -> dict[str, Any]:
    """Compare odd with even dips and look for a secondary at half a period (J4)."""
    n, d, e = np.array(found.cycles), np.array(found.depths), np.array(found.errors)
    odd = n % 2 == 1
    out: dict[str, Any] = {"odd": int(odd.sum()), "even": int((~odd).sum()), "odd_even_sigma": None}
    if min(out["odd"], out["even"]) > 0:
        (d1, e1), (d2, e2) = _mean(d[odd], e[odd]), _mean(d[~odd], e[~odd])
        out["odd_even_sigma"] = abs(d1 - d2) / math.hypot(e1, e2)
    judged = min(out["odd"], out["even"]) >= 2  # noqa: PLR2004 - J4
    out["odd_even_differ"] = bool(judged and out["odd_even_sigma"] > float(levels()["agree_sigma"]))
    m = np.arange(
        math.ceil((boxes.start - found.t0) / found.period),
        math.floor((boxes.stop - found.t0) / found.period) + 1,
    )
    i = np.rint((found.t0 + (m + 0.5) * found.period - boxes.start) / boxes.step).astype(int)
    i = i[(i >= 0) & (i < len(boxes.depth))]
    i = i[np.isfinite(boxes.depth[i])]
    out["secondary_windows"], out["secondary_sigma"] = len(i), None
    if len(i):
        depth, error = _mean(boxes.depth[i], boxes.error[i])
        out |= {
            "secondary_depth": depth,
            "secondary_error": error,
            "secondary_sigma": depth / error,
        }
    out["secondary_seen"] = bool(
        len(i) and out["secondary_sigma"] > float(levels()["secondary_sigma"])
    )
    return out


def judge(result: JointResult, signs: Mapping[str, Any], factor: float) -> tuple[str, str]:
    """Return T3J and its reason (J4, J5)."""
    cfg = levels()
    if signs["odd_even_differ"]:
        return FAIL, f"odd and even dips differ by {signs['odd_even_sigma']:.1f} sigma"
    if signs["secondary_seen"]:
        return FAIL, f"a secondary eclipse at half a period, {signs['secondary_sigma']:.1f} sigma"
    r, ratio = result.percentiles["radius_rjup"], result.percentiles["t12_over_t14"][1]
    low, high = result.radius_rjup_p2_5, result.radius_rjup_p97_5
    text = (
        f"radius {r[1]:.2f} (+{r[2] - r[1]:.2f}/-{r[1] - r[0]:.2f}) R_Jup, 95 % {low:.2f} to {high:.2f}; "
        f"P(grazing) {result.grazing_probability:.2f}; T12/T14 {ratio:.2f}"
    )
    if low > float(cfg["max_radius_rjup"]):
        return FAIL, text
    if result.grazing_probability > float(cfg["grazing_probability"]) or ratio > float(
        cfg["v_shape_ratio"]
    ):
        return INCONCLUSIVE, "grazing or V-shaped; " + text
    if not (low > 0 and high / low <= factor):
        return INCONCLUSIVE, f"95 % interval wider than a factor {factor:g}; " + text
    return PASS, text


def dip_data(
    points: pd.DataFrame, sector: int, t0: float, t14: float
) -> tuple[shape.Data | None, dict[str, Any]]:
    """Return a dip's flux as T3 takes it, or None without flux on both sides (A4)."""
    cfg = levels()
    window = float(cfg["fit_window_t14"])
    p = points[
        (points["sector"] == sector) & (points["quality"] == 0) & np.isfinite(points["flux_norm"])
    ]
    p = p[(p["time_btjd"] - t0).abs() <= window * t14].sort_values("time_btjd")
    if len(p) < MIN_DIPS:
        return None, {"coverage_ok": False}
    when, flux = p["time_btjd"].to_numpy(dtype=float), p["flux_norm"].to_numpy(dtype=float)
    beside = np.abs(when - t0) > t14
    spread = flux[beside] if beside.sum() > 2 else flux  # noqa: PLR2004 - as T3
    sigma = float(1.4826 * np.median(np.abs(spread - np.median(spread))))
    cadence = float(np.median(p["cadence_s"].to_numpy(dtype=float))) / 86400.0
    rule = load_config("exploratory")["prereg2"]["t3"]
    cover = prereg2.t3_side_coverage(when, t0, t14, cadence, rule, window)
    data = shape.Data(when, flux, sigma, cadence)
    return (data if cover["coverage_ok"] and sigma > 0 else None), cover


def usable_dips(
    points: pd.DataFrame, found: Ephemeris, t14: float, use: Sequence[int]
) -> tuple[list[shape.Data], list[int], list[int]]:
    """Return the dips that J3 can fit, their cycles, and the cycles left out."""
    dips, fitted, left = [], [], []
    for n, t in zip(found.cycles, found.times, strict=True):
        near = (points["time_btjd"] - t).abs()
        data, _ = dip_data(
            points,
            int(points["sector"].to_numpy()[int(np.argmin(near.to_numpy()))]),
            found.t0 + n * found.period,
            t14,
        )
        if n not in use or data is None:
            left.append(n)
        else:
            dips.append(data)
            fitted.append(n)
    return dips, fitted, left


def fit_and_judge(  # noqa: PLR0913, PLR0917 - a star's data and its dips
    points: pd.DataFrame,
    boxes: Boxes,
    found: Ephemeris,
    star: shape.Star,
    t14: float,
    use: Sequence[int],
) -> dict[str, Any]:
    """Run J3 to J5 on the dips whose cycles are in ``use``."""
    signs = binary_signs(boxes, found)
    dips, fitted, left = usable_dips(points, found, t14, use)
    out: dict[str, Any] = {"signs": signs, "fitted_cycles": fitted, "left_out": left}
    if len(dips) < MIN_DIPS:
        return out | {
            "T3J": INCONCLUSIVE,
            "reason": "fewer than three dips with flux on both sides",
        }
    result = joint_fit(dips, found, star, t14, levels())
    factor = float(load_config("exploratory")["prereg2"]["t3"]["max_radius_width_factor"])
    verdict, reason = judge(result, signs, factor)
    summary = {k: v for k, v in asdict(result).items() if k != "samples"}
    return out | {"T3J": verdict, "reason": reason, "fit": summary}


# --- J6: made-up systems ------------------------------------------------------


def searched(points: pd.DataFrame, segments: pd.DataFrame) -> pd.DataFrame:
    """Return the points of the product searched in each sector."""
    products = choose_products(segments, list(load_config("search")["stitch"]["priority"]))
    keep = np.zeros(len(points), dtype=bool)
    for sector, product in products.items():
        keep |= (
            (points["sector"] == int(sector)) & (points["source_product"] == str(product))
        ).to_numpy()
    return points[keep].reset_index(drop=True)


def hosts() -> list[tuple[str, int]]:
    """Return every star of campaigns 21 to 108 with a light curve and no surviving event."""
    out: list[tuple[str, int]] = []
    for number in range(21, 109):
        name = f"campaign-{number}"
        folder = data_dir() / "campaigns" / name / "lightcurves"
        table = preview_dir("joint_fit").parent / name / "triage2" / "triage2_tces.csv"
        taken: set[int] = set()
        if table.is_file():
            frame = pd.read_csv(table, usecols=["tic_id", "survives"])
            taken = {int(t) for t in frame.loc[frame["survives"].astype(bool), "tic_id"]}
        for path in folder.glob("tic*_points.parquet"):
            tic = int(path.name[3:].split("_")[0])
            if tic not in taken:
                out.append((name, tic))
    return sorted(set(out))


def host_star(campaign: str, tic: int) -> shape.Star | None:
    """Return the star as the fit is given it, None when the TIC lacks a radius or a mass."""
    import p3_vetting as stage1  # noqa: PLC0415 - pulls in matplotlib and astroquery

    table = pd.read_parquet(data_dir() / "campaigns" / campaign / "tic_params.parquet")
    column = "ID" if "ID" in table.columns else "tic_id"
    rows = table[table[column].astype("int64") == tic]
    if rows.empty:
        return None
    row = {str(k): v for k, v in rows.iloc[0].to_dict().items()}
    blank = stage1.Star(tic, row, {}, "", campaign, pd.DataFrame(), {}, "")
    star = stage1.fit_star(blank)
    good = np.isfinite([star.rho_solar, star.rho_error_solar, star.radius_rsun])
    return star if good.all() and star.rho_error_solar > 0 else None


def inject(points: pd.DataFrame, theta: Sequence[float]) -> tuple[pd.DataFrame, float]:
    """Multiply the light curve by the transits of ``theta``; return it and the largest dimming."""
    flux, deepest = points["flux_norm"].to_numpy(dtype=float).copy(), 0.0
    for cadence, part in points.groupby("cadence_s"):
        at = part.index.to_numpy()
        when = part["time_btjd"].to_numpy(dtype=float)
        data = shape.Data(when, np.ones(len(at)), 1.0, float(str(cadence)) / 86400.0)
        model = Curves([data], float(theta[0]), float(theta[1])).flux(theta)
        if model is None:
            return points, float("nan")
        flux[at] *= model[0]
        deepest = max(deepest, float(1.0 - np.min(model[0])))
    return points.assign(flux_norm=flux), deepest


def draw(job: tuple[int, str, int]) -> dict[str, Any]:  # noqa: C901, PLR0911, PLR0912, PLR0915 - one return per reason for refusal
    """Make one system and run J2 on it; ``refused`` says why it cannot take part (J6)."""
    index, campaign, tic = job
    kind = "planet" if index % 2 == 0 else "companion"
    out: dict[str, Any] = {
        "index": index,
        "campaign": campaign,
        "tic_id": tic,
        "kind": kind,
        "refused": "",
    }
    rng = np.random.default_rng([SEED, index])
    root = data_dir() / "campaigns" / campaign / "lightcurves"
    star = host_star(campaign, tic)
    if star is None:
        return out | {"refused": "no stellar parameters"}
    points = searched(
        pd.read_parquet(root / f"tic{tic}_points.parquet"),
        pd.read_parquet(root / f"tic{tic}_segments.parquet"),
    )
    if points.empty:
        return out | {"refused": "no points"}
    rho, radius = -1.0, -1.0
    while rho <= 0:
        rho = float(rng.normal(star.rho_solar, star.rho_error_solar))
    while radius <= 0:
        radius = float(rng.normal(star.radius_rsun, star.radius_error_rsun))
    size = float(rng.uniform(*RADII_RJUP[kind]))
    k = size / (radius * RSUN_IN_RJUP)
    period = float(np.exp(rng.uniform(*np.log(PERIODS_DAYS))))
    b = float(rng.uniform(0.0, 1.0 + k))
    ecc, omega = float(rng.beta(*ECC_BETA)), float(rng.uniform(0.0, 2.0 * math.pi))
    t0 = float(points["time_btjd"].min()) + float(rng.uniform(0.0, period))
    u1, u2 = float(rng.normal(star.u1, star.ld_sigma)), float(rng.normal(star.u2, star.ld_sigma))
    theta = [t0, period, k, b, rho, u1, u2, ecc, omega]
    noise = rng.normal(size=2)
    out["truth"] = {
        "radius_rjup": size,
        "stellar_radius_rsun": radius,
        **dict(zip(NAMES, theta, strict=True)),
    }
    if k > MAX_K:
        return out | {"refused": "k above 0.5"}
    a = float(shape.a_over_rstar(rho, period))
    if a * (1.0 - ecc) <= 1.0 + k:
        return out | {"refused": "the orbit touches the star"}
    speed = math.sqrt(1.0 - ecc**2) / (1.0 + ecc * math.sin(omega))
    t14 = (
        float(
            shape.durations(np.array([period]), np.array([a]), np.array([k]), np.array([b]))[0][0]
        )
        * speed
    )
    changed, deepest = inject(points, theta)
    if not np.isfinite(deepest) or deepest <= 0 or t14 <= 0:
        return out | {"refused": "no transit in the data"}
    out["truth"] |= {"t14_days": t14, "depth": deepest, "grazing": bool(b > 1.0 - k)}
    if math.sqrt(deepest) * star.radius_rsun * RSUN_IN_RJUP > float(levels()["max_radius_rjup"]):
        return out | {"refused": "depth of a star"}
    given = t14 * max(0.5, 1.0 + DURATION_ERROR * float(noise[0]))
    good = changed["quality"].to_numpy() == 0
    if not good.any():
        return out | {"refused": "no good points"}
    boxes = box_depths(changed, given)
    n = np.arange(0, int((boxes.stop - t0) / period) + 1)
    i = boxes.at(t0 + n * period)
    i = i[i >= 0]
    if not DIPS[0] <= len(i) <= DIPS[1]:
        return out | {"refused": "not three to five covered dips", "covered": len(i)}
    snr = boxes.depth[i] / boxes.error[i]
    if snr.min() < DIP_SIGMA:
        return out | {"refused": "a dip below 4 sigma"}
    strongest = boxes.start + float(i[int(np.argmax(snr))]) * boxes.step
    centre = t0 + round((strongest - t0) / period) * period
    vetted = centre + TIME_ERROR_T14 * t14 * float(noise[1])
    found, why = find_period(boxes, [vetted], given)
    if found is None:
        return out | {"refused": f"J2: {why.split(':')[0]}"}
    span = max(found.times) - min(found.times)
    if abs(found.period - period) * span / period > 0.5 * t14:
        return out | {"refused": "J2: another period", "taken_period": found.period}
    if len(usable_dips(changed, found, given, found.cycles)[0]) < MIN_DIPS:
        return out | {"refused": "fewer than three dips with flux on both sides"}
    return out | {"given": {"t0": vetted, "t14": given}, "found": asdict(found)}


def solve(drawn: Mapping[str, Any]) -> dict[str, Any]:
    """Fit and judge one drawn system as a real star is."""
    began = time.time()
    root = data_dir() / "campaigns" / drawn["campaign"] / "lightcurves"
    tic, truth = drawn["tic_id"], drawn["truth"]
    points = searched(
        pd.read_parquet(root / f"tic{tic}_points.parquet"),
        pd.read_parquet(root / f"tic{tic}_segments.parquet"),
    )
    changed, _ = inject(points, [truth[n] for n in NAMES])
    star = host_star(drawn["campaign"], tic)
    if star is None:
        msg = f"TIC {tic} lost its parameters"
        raise RuntimeError(msg)
    found = Ephemeris(**drawn["found"])
    t14 = float(drawn["given"]["t14"])
    judged = fit_and_judge(changed, box_depths(changed, t14), found, star, t14, found.cycles)
    fit = judged.get("fit")
    held = (
        None
        if fit is None
        else bool(fit["radius_rjup_p2_5"] <= truth["radius_rjup"] <= fit["radius_rjup_p97_5"])
    )
    return {**drawn, **judged, "interval_holds_truth": held, "run_s": round(time.time() - began, 1)}


def summarise(
    systems: Sequence[Mapping[str, Any]], draws: Sequence[Mapping[str, Any]]
) -> dict[str, Any]:
    """Return the numbers of J6 and whether T3J may be used."""
    fitted = [s for s in systems if s["interval_holds_truth"] is not None]
    counts: dict[str, dict[str, int]] = {}
    for s in systems:
        for name in (
            s["kind"],
            f"{s['kind']}, {'grazing' if s['truth']['grazing'] else 'not grazing'}",
        ):
            row = counts.setdefault(
                name,
                {PASS: 0, INCONCLUSIVE: 0, FAIL: 0, "fitted": 0, "interval holds the truth": 0},
            )
            row[s["T3J"]] += 1
            row["fitted"] += s["interval_holds_truth"] is not None
            row["interval holds the truth"] += s["interval_holds_truth"] is True
    held = sum(bool(s["interval_holds_truth"]) for s in fitted)
    slipped = counts.get("companion", {}).get(PASS, 0)
    refused = pd.Series(
        [f"{d['kind']}: {d['refused']}" for d in draws if d["refused"]], dtype=object
    )
    complete = all(sum(s["kind"] == kind for s in systems) == EACH_KIND for kind in RADII_RJUP)
    share = held / len(systems) if systems else 0.0
    return {
        "label": LABEL,
        "systems": len(systems),
        "drawn": len(draws),
        "refused": refused.value_counts().to_dict(),
        "counts": counts,
        "interval_share": share,
        "companions_passed": slipped,
        "complete": complete,
        "passed": bool(
            complete and share >= MIN_INTERVAL_SHARE and slipped <= MAX_COMPANIONS_PASSED
        ),
    }


def _lines(path: Path) -> list[dict[str, Any]]:
    return (
        [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        if path.is_file()
        else []
    )


def run_test(workers: int) -> dict[str, Any]:
    """Run J6b, going on where an earlier run stopped."""
    out = preview_dir("joint_fit") / TEST
    out.mkdir(parents=True, exist_ok=True)
    listing = out / "hosts.csv"
    if not listing.is_file():
        used = _lines(preview_dir("joint_fit") / FIRST_TEST / "systems.jsonl")
        if len(used) != 2 * EACH_KIND:
            msg = f"the first test's systems are needed to leave their stars out: {len(used)} found"
            raise SystemExit(msg)
        first = {int(s["tic_id"]) for s in used}
        rest = [h for h in hosts() if h[1] not in first]
        write_text(listing, pd.DataFrame(rest, columns=["campaign", "tic_id"]).to_csv(index=False))
    stars = [(str(c), int(t)) for c, t in pd.read_csv(listing).itertuples(index=False)]
    order = np.random.default_rng(SEED).permutation(len(stars))
    draws = _lines(out / "draws.jsonl")
    with ProcessPoolExecutor(workers) as pool:
        while True:
            chosen = {
                k: [d for d in draws if d["kind"] == k and not d["refused"]][:EACH_KIND]
                for k in RADII_RJUP
            }
            if min(len(v) for v in chosen.values()) >= EACH_KIND or len(draws) >= len(order):
                break
            batch = [
                (i, *stars[order[i]])
                for i in range(len(draws), min(len(order), len(draws) + 40 * workers))
            ]
            fresh = list(pool.map(draw, batch, chunksize=4))
            with (out / "draws.jsonl").open("a", encoding="utf-8") as handle:
                handle.writelines(json.dumps(d) + "\n" for d in fresh)
            draws += fresh
            print(
                time.strftime("%H:%M:%S"),
                len(draws),
                "drawn,",
                {k: sum(d["kind"] == k and not d["refused"] for d in draws) for k in RADII_RJUP},
                flush=True,
            )
        # Only the draws up to the one that completed both kinds are reported.
        last = max(v[-1]["index"] for v in chosen.values() if v)
        draws = [d for d in draws if d["index"] <= last]
        systems = _lines(out / "systems.jsonl")
        done = {s["index"] for s in systems}
        todo = [d for v in chosen.values() for d in v if d["index"] not in done]
        for solved in pool.map(solve, sorted(todo, key=lambda d: d["index"])):
            systems.append(solved)
            with (out / "systems.jsonl").open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(solved) + "\n")
            print(
                time.strftime("%H:%M:%S"),
                len(systems),
                "of",
                2 * EACH_KIND,
                solved["kind"],
                solved["T3J"],
                solved["interval_holds_truth"],
                f"{solved['run_s']} s",
                flush=True,
            )
    result = summarise(systems, draws)
    write_text(out / "result.json", json.dumps(result, indent=1))
    return result


# --- a real star --------------------------------------------------------------


def run_star(tic: int) -> dict[str, Any]:  # noqa: PLR0915 - J1 to J5 in their order
    """Run J1 to J5 on a vetted star and write its page."""
    import p3_vetting as stage1  # noqa: PLC0415 - only this step needs the vetting
    import p4_vetting as stage2  # noqa: PLC0415

    test = preview_dir("joint_fit") / TEST / "result.json"
    if not (test.is_file() and json.loads(test.read_text(encoding="utf-8"))["passed"]):
        msg = "the test of J6b has not been passed: T3J is not used"
        raise SystemExit(msg)
    pages = sorted(
        preview_dir("joint_fit").parent.glob(f"vetting2*/{tic}/vetting.json"),
        key=lambda p: p.stat().st_mtime,
    )
    if not pages:
        msg = f"TIC {tic} has no stage-2 verdict"
        raise SystemExit(msg)
    before = json.loads(pages[-1].read_text(encoding="utf-8"))
    others = {k: v for k, v in before["results"].items() if k in {"T1", "T6", "T7"}}
    if set(others.values()) != {PASS} or before["results"]["T3"] != INCONCLUSIVE:
        msg = f"TIC {tic} does not meet J1: {before['results']}"
        raise SystemExit(msg)
    cfg = levels()
    out = preview_dir("joint_fit") / str(tic)
    out.mkdir(parents=True, exist_ok=True)
    # The snapshot stands beside the star's page, under the tag it was vetted with.
    kept = pages[-1].parent.parent / "runs" / before["run"] / "snapshot"
    taken = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in kept.glob("*.json")}
    star = stage2.load_star(tic, taken, out)
    points = stage1.searched_points(star).reset_index(drop=True)
    t14 = float(star.tce["duration_days"])
    vetted = [e.t0 for e in star.events]
    boxes = box_depths(points, t14)
    found, why = find_period(boxes, vetted, t14)
    summary: dict[str, Any] = {
        "label": LABEL,
        "tic_id": tic,
        "tests_of_T3J": "first test (J6) not passed; second and last test (J6b) passed",
        "verdict_of_the_original_rules": before["verdict"],
        "original_results": before["results"],
        "t14_days": t14,
        "vetted_events": vetted,
    }
    if found is None:
        summary |= {"T3J": INCONCLUSIVE, "reason": f"J2: {why}", "verdict": before["verdict"]}
    else:
        gaia, target, _ = stage2.gaia_frame(tic, taken)
        table = neighbours.neighbour_table(
            gaia, target, float(star.tce["depth"]), float(cfg["max_needed_depth"])
        )
        cone = [
            (int(i), float(a), float(d)) for i, a, d in taken["tic"]["answer"][str(tic)]["cone"]
        ]
        rows = []
        for index, (n, t) in enumerate(zip(found.cycles, found.times, strict=True), start=1):
            own = min(abs(t - v) for v in vetted) <= 0.5 * t14
            near = (points["time_btjd"] - t).abs()
            sector = int(points["sector"].to_numpy()[int(np.argmin(near.to_numpy()))])
            row: dict[str, Any] = {
                "cycle": n,
                "time": found.t0 + n * found.period,
                "sector": sector,
                "depth": found.depths[index - 1],
                "error": found.errors[index - 1],
                "vetted": own,
            }
            if own:
                row |= {"T1": before["results"]["T1"], "T1_reason": "as vetted"}
            else:
                cut = stage1.tesscut(
                    float(star.row["ra"]),
                    float(star.row["dec"]),
                    sector,
                    int(cfg["cutout_px"]),
                    tic,
                )
                placed = stage1.stars_on(cut, gaia, target, cone)
                event = stage1.Event(index, row["time"], sector, star.products.get(sector, ""))
                row["T1"], row["T1_reason"], *_ = stage1.pixel_test(
                    cut, event, t14, placed, table, cfg
                )
            rows.append(row)
        summary |= {"ephemeris": asdict(found), "dips": rows}
        t7, t7_reason, _ = stage2.binarity(tic, [r["time"] for r in rows], taken)
        summary["T7"] = [t7, t7_reason]
        if any(r["T1"] == FAIL for r in rows):
            summary |= {"T3J": FAIL, "reason": "T1 fails on an added dip"}
        else:
            use = [r["cycle"] for r in rows if r["T1"] == PASS]
            summary |= fit_and_judge(points, boxes, found, stage1.fit_star(star), t14, use)
        good = summary["T3J"] == PASS and t7 == PASS
        bad = FAIL in {summary["T3J"], t7}
        summary["verdict"] = (
            "candidate (joint fit, post hoc)"
            if good
            else "not a candidate (joint fit)"
            if bad
            else "TCE, vetting inconclusive"
        )
    summary["written_utc"] = stage1.now()
    write_text(out / "joint_fit.json", json.dumps(stage1.plain(summary), indent=1, default=str))
    return summary


def main() -> None:
    """Run the test or one star."""
    match sys.argv[1:]:
        case ["test", *rest]:
            print(json.dumps(run_test(int(rest[0]) if rest else 4), indent=1))
        case ["star", tic]:
            print(json.dumps(run_star(int(tic)), indent=1, default=str))
        case _:
            raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
