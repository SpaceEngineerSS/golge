"""Injection-recovery completeness (Phase 3 plan P3.2): grids, injection, matching, maps.

Injected signals are labelled synthetic end to end: every injection record
and every light curve that carries one has ``synthetic=True``. Injections go
into the raw normalised flux, before cleaning, cotrending and detrending, so
the whole pipeline acts on them.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

import numpy as np
import pandas as pd
from astropy.constants import G
from scipy.stats import beta as beta_dist

from golge.search.stitch import StarLightCurve
from golge.search.t0_calibration import transit_model

MODES = ("periodic", "duo", "single")


@dataclass(frozen=True, slots=True)
class Injection:
    """One injected signal (labelled synthetic)."""

    tic_id: int
    mode: str
    period_days: float
    t0_btjd: float
    radius_ratio: float
    impact: float
    duration_days: float
    epochs: tuple[float, ...]
    synthetic: bool = True


def duration_days(
    period_days: float, radius_ratio: float, impact: float, density_g_cm3: float
) -> float:
    """Return the T14 duration of a circular orbit from the stellar density.

    a/R* = (G rho P^2 / (3 pi))^(1/3) and T14 = (P / pi) asin(sqrt((1 + k)^2 -
    b^2) / (a/R* sin i)) (Winn 2010, eq. 14; Seager & Mallen-Ornelas 2003,
    UNVERIFIED page reference). NaN when the planet would not transit.
    """
    g_cgs = float(G.cgs.value)
    period_s = period_days * 86400.0
    a_rs = (g_cgs * density_g_cm3 * period_s**2 / (3.0 * np.pi)) ** (1.0 / 3.0)
    cos_i = impact / a_rs
    chord = (1.0 + radius_ratio) ** 2 - impact**2
    if chord <= 0 or a_rs <= 1:
        return float("nan")
    arg = np.sqrt(chord) / (a_rs * np.sqrt(1.0 - cos_i**2))
    return float(period_days / np.pi * np.arcsin(min(arg, 1.0)))


@dataclass(frozen=True, slots=True)
class Star:
    """An injection star: its TIC, cadence times and stellar density (g/cm^3)."""

    tic_id: int
    time: np.ndarray
    density_g_cm3: float


def draw_grid(star: Star, cfg: Mapping[str, Any], rng: np.random.Generator) -> list[Injection]:
    """Return one star's periodic and duo injections (log-uniform P, uniform b).

    Periodic: ``periodic_per_star`` signals with any period in range. Duo:
    ``duo_per_star`` signals whose period is drawn so that exactly two epochs
    fall in the star's time span, so the mode reflects the data, not a label.
    """
    out: list[Injection] = []
    span = (float(np.min(star.time)), float(np.max(star.time)))
    tic_id, density_g_cm3 = star.tic_id, star.density_g_cm3
    lo, hi = np.log(float(cfg["period_min_days"])), np.log(float(cfg["period_max_days"]))
    for mode, n in (("periodic", int(cfg["periodic_per_star"])), ("duo", int(cfg["duo_per_star"]))):
        made = 0
        tries = 0
        while made < n and tries < 1000 * n:
            tries += 1
            period = float(np.exp(rng.uniform(lo, hi)))
            t0 = float(rng.uniform(span[0], span[0] + period))
            epochs = tuple(t for t in np.arange(t0, span[1], period) if t >= span[0])
            if (mode == "duo") != (len(epochs) == 2):  # noqa: PLR2004 - a duo has two events
                continue
            if mode == "periodic" and len(epochs) < 3:  # noqa: PLR2004 - TLS needs three
                continue
            k = float(rng.uniform(float(cfg["radius_ratio_min"]), float(cfg["radius_ratio_max"])))
            b = float(rng.uniform(0.0, 1.0))
            d = duration_days(period, k, b, density_g_cm3)
            if not np.isfinite(d):
                continue
            out.append(Injection(tic_id, mode, period, t0, k, b, d, epochs))
            made += 1
    return out


def single_runs(
    star: Star, cfg: Mapping[str, Any], min_gap_days: float, rng: np.random.Generator
) -> list[list[Injection]]:
    """Return ``single_runs_per_star`` runs of up to ``single_events_per_run`` lone events.

    Events of one run are more than ``min_gap_days`` apart (the plan's
    2 x (window + mask width)), so they cannot interact; each sits on a
    cadence of the light curve.
    """
    runs = []
    lo, hi = np.log(float(cfg["period_min_days"])), np.log(float(cfg["period_max_days"]))
    for _ in range(int(cfg["single_runs_per_star"])):
        chosen: list[float] = []
        for t in rng.permutation(star.time):
            if all(abs(float(t) - c) > min_gap_days for c in chosen):
                chosen.append(float(t))
            if len(chosen) == int(cfg["single_events_per_run"]):
                break
        run = []
        for t0 in sorted(chosen):
            period = float(np.exp(rng.uniform(lo, hi)))
            k = float(rng.uniform(float(cfg["radius_ratio_min"]), float(cfg["radius_ratio_max"])))
            b = float(rng.uniform(0.0, 1.0))
            d = duration_days(period, k, b, star.density_g_cm3)
            if np.isfinite(d):
                run.append(Injection(star.tic_id, "single", period, t0, k, b, d, (t0,)))
        runs.append(run)
    return runs


def signal_model(time: np.ndarray, injection: Injection) -> np.ndarray:
    """Return the injection's relative flux: a limb-darkened transit at each epoch.

    The model of the t0_err calibration (``golge.search.t0_calibration
    transit_model``: batman, quadratic limb darkening of the window
    benchmark), with depth k^2 and the injection's T14 and impact parameter.
    """
    model = np.ones(time.size)
    for t in injection.epochs:
        near = np.abs(time - t) < injection.duration_days
        if near.any():
            model[near] *= transit_model(
                time[near],
                t,
                injection.duration_days,
                injection.radius_ratio**2,
                injection.impact,
            )
    return model


def inject(lc: StarLightCurve, injections: Sequence[Injection]) -> StarLightCurve:
    """Return the light curve with the injections in its raw flux, labelled synthetic."""
    model = np.ones(lc.time.size)
    for injection in injections:
        model *= signal_model(lc.time, injection)
    return replace(lc, flux=lc.flux * model, synthetic=True)


def recovered(injection: Injection, tces: pd.DataFrame, fraction: float) -> bool:
    """Return whether any TCE matches the injection.

    A TCE matches when one of its events lies within ``fraction`` of the
    injected duration of an injected epoch: single and duo TCEs by their
    mid-times, periodic TCEs by their period and epoch.
    """
    tol = fraction * injection.duration_days
    for row in tces.to_dict("records"):
        times = [float(row["t0_btjd"])]
        if row.get("t0_2_btjd") is not None and np.isfinite(float(row["t0_2_btjd"])):
            times.append(float(row["t0_2_btjd"]))
        if str(row["kind"]) == "periodic":
            period = float(row["period_days"])
            hits = [
                abs(((e - float(row["t0_btjd"]) + period / 2) % period) - period / 2) < tol
                for e in injection.epochs
            ]
            if all(hits):
                return True
            continue
        if any(abs(t - e) < tol for t in times for e in injection.epochs):
            return True
    return False


def clopper_pearson(k: int, n: int, alpha: float = 0.05) -> tuple[float, float]:
    """Return the Clopper-Pearson interval of a binomial fraction k/n."""
    if n == 0:
        return (0.0, 1.0)
    lo = 0.0 if k == 0 else float(beta_dist.ppf(alpha / 2, k, n - k + 1))
    hi = 1.0 if k == n else float(beta_dist.ppf(1 - alpha / 2, k + 1, n - k))
    return (lo, hi)


def completeness(results: pd.DataFrame, by: Sequence[str]) -> pd.DataFrame:
    """Return recovered fractions with Clopper-Pearson intervals per group.

    ``results`` has one row per injection with ``recovered`` and the grouping
    columns (for example mode, product, tmag_bin, a period bin).
    """
    rows = []
    for key, group in results.groupby(list(by), sort=True):
        k, n = int(group["recovered"].sum()), len(group)
        lo, hi = clopper_pearson(k, n)
        values = key if isinstance(key, tuple) else (key,)
        rows.append(
            {
                **dict(zip(by, values, strict=True)),
                "n": n,
                "recovered": k,
                "fraction": k / n,
                "lo": lo,
                "hi": hi,
                "synthetic": True,
            }
        )
    return pd.DataFrame(rows)
