"""Injection-recovery completeness (Phase 3 plan P3.2): grids, injection, matching, maps.

Injected signals are labelled synthetic end to end: every injection record
and every light curve that carries one has ``synthetic=True``. Injections go
into the raw normalised flux, before cleaning, cotrending and detrending, so
the whole pipeline acts on them.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from astropy.constants import G
from scipy.stats import beta as beta_dist

from golge.search.stitch import StarLightCurve
from golge.validation.fits import SINGLE_PERIOD_DAYS, light_curve

MODES = ("periodic", "duo", "single")
# Variant label of duos drawn on the data (``draw_duos``), and their own
# random stream (a definitional tag, not a tunable).
DUO_ON_DATA = "inj-duoc"
DUO_STREAM = 2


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
    u1: float
    u2: float
    synthetic: bool = True
    # The two covered epochs a duo was drawn on (``draw_duos``); empty otherwise.
    data_epochs: tuple[float, ...] = ()


def from_payload(payload: Mapping[str, Any]) -> Injection:
    """Return the injection of a job payload (lists back to tuples)."""
    return Injection(
        **{
            **payload,
            "epochs": tuple(payload["epochs"]),
            "data_epochs": tuple(payload.get("data_epochs") or ()),
        }
    )


def to_payload(injection: Injection) -> dict[str, Any]:
    """Return an injection as a job payload (tuples as lists)."""
    return {
        **asdict(injection),
        "epochs": list(injection.epochs),
        "data_epochs": list(injection.data_epochs),
    }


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
class Coverage:
    """A star's good cadences, in time order: what an epoch must fall on to be testable.

    ``time`` (BTJD), ``cadence_days``, ``sector`` and ``season`` (index of the
    sector's season, as the duo search groups them) of every cadence that
    passes the masks of the observed light curve.
    """

    time: np.ndarray
    cadence_days: np.ndarray
    sector: np.ndarray
    season: np.ndarray

    def fraction(self, epoch: float, duration_days: float) -> float:
        """Return the share of ``duration_days`` around ``epoch`` filled by good cadences."""
        lo = int(np.searchsorted(self.time, epoch - duration_days / 2, side="left"))
        hi = int(np.searchsorted(self.time, epoch + duration_days / 2, side="right"))
        if hi <= lo:
            return 0.0
        return float((hi - lo) * np.median(self.cadence_days[lo:hi]) / duration_days)

    def sector_at(self, epoch: float) -> int:
        """Return the sector of the good cadence nearest ``epoch``."""
        return int(self.sector[int(np.argmin(np.abs(self.time - epoch)))])


def covered_epochs(injection: Injection, coverage: Coverage, min_coverage: float) -> list[float]:
    """Return the injected epochs whose transit is covered by good cadences."""
    return [
        float(e)
        for e in injection.epochs
        if coverage.fraction(float(e), injection.duration_days) >= min_coverage
    ]


@dataclass(frozen=True, slots=True)
class Star:
    """An injection star: its TIC, cadence times, stellar density (g/cm^3) and (u1, u2).

    The quadratic limb-darkening coefficients are the star's own
    (``golge.validation.limb_darkening``), the same ones that centre the fits'
    priors. ``coverage`` (the good cadences) is needed to draw duos on the
    data (``draw_duos``).
    """

    tic_id: int
    time: np.ndarray
    density_g_cm3: float
    limb_darkening: tuple[float, float]
    coverage: Coverage | None = None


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
            out.append(Injection(tic_id, mode, period, t0, k, b, d, epochs, *star.limb_darkening))
            made += 1
    return out


def draw_duos(star: Star, cfg: Mapping[str, Any], rng: np.random.Generator) -> list[Injection]:
    """Return up to ``duo_per_star`` duos drawn on the star's data (operator decision 2026-12-01).

    ``draw_grid`` places a duo's two epochs in the star's time span, where
    they seldom fall on data. Here the two epochs are two good cadences in
    different seasons, drawn uniformly; the period is their separation
    divided by an integer: the one that brings it nearest a log-uniform draw
    over the configured range (as ``draw_grid`` draws periods), within that
    range. A draw is kept when both transits are covered
    (``duo_epoch_coverage``) and no other epoch of that period touches a good
    cadence, so the data hold exactly two events, in different seasons: what
    the duo search pairs. A star whose good cadences lie in one season gets
    none. Radius ratio and impact parameter as in ``draw_grid``.
    """
    coverage = star.coverage
    if coverage is None or np.unique(coverage.season).size < 2:  # noqa: PLR2004 - two seasons
        return []
    p_min, p_max = float(cfg["period_min_days"]), float(cfg["period_max_days"])
    need, wanted = float(cfg["duo_epoch_coverage"]), int(cfg["duo_per_star"])
    span = (float(np.min(star.time)), float(np.max(star.time)))
    out: list[Injection] = []
    tries = 0
    while len(out) < wanted and tries < 1000 * wanted:
        tries += 1
        i = int(rng.integers(coverage.time.size))
        others = np.flatnonzero(coverage.season != coverage.season[i])
        j = int(others[int(rng.integers(others.size))])
        first, second = sorted((float(coverage.time[i]), float(coverage.time[j])))
        gap = second - first
        n_lo, n_hi = max(int(np.ceil(gap / p_max)), 1), int(np.floor(gap / p_min))
        if n_hi < n_lo:
            continue
        target = float(np.exp(rng.uniform(np.log(p_min), np.log(p_max))))
        period = gap / int(np.clip(round(gap / target), n_lo, n_hi))
        k = float(rng.uniform(float(cfg["radius_ratio_min"]), float(cfg["radius_ratio_max"])))
        b = float(rng.uniform(0.0, 1.0))
        d = duration_days(period, k, b, star.density_g_cm3)
        if not np.isfinite(d):
            continue
        m = np.arange(np.ceil((span[0] - first) / period), np.floor((span[1] - first) / period) + 1)
        epochs = tuple(float(first + n * period) for n in m)
        drawn = [e for e in epochs if min(abs(e - first), abs(e - second)) < d / 2]
        rest = [e for e in epochs if e not in drawn]
        if len(drawn) != 2 or any(coverage.fraction(e, d) < need for e in drawn):  # noqa: PLR2004
            continue
        if any(coverage.fraction(e, d) > 0 for e in rest):
            continue
        out.append(
            Injection(
                star.tic_id,
                "duo",
                period,
                epochs[0],
                k,
                b,
                d,
                epochs,
                *star.limb_darkening,
                data_epochs=(drawn[0], drawn[1]),
            )
        )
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
                run.append(
                    Injection(
                        star.tic_id, "single", period, t0, k, b, d, (t0,), *star.limb_darkening
                    )
                )
        runs.append(run)
    return runs


def signal_model(time: np.ndarray, injection: Injection) -> np.ndarray:
    """Return the injection's relative flux: a limb-darkened transit at each epoch.

    The fits' model (``golge.validation.fits.light_curve``: batman, quadratic
    limb darkening) with the star's own coefficients, depth k^2, the
    injection's T14 and impact parameter, so injection and recovery share one
    model (operator decision, 2026-11-15).
    """
    model = np.ones(time.size)
    shape = (
        injection.duration_days,
        injection.radius_ratio,
        injection.impact,
        injection.u1,
        injection.u2,
    )
    for t in injection.epochs:
        near = np.abs(time - t) < injection.duration_days
        if near.any():
            model[near] *= light_curve(time[near], t, SINGLE_PERIOD_DAYS, shape)
    return model


def inject(lc: StarLightCurve, injections: Sequence[Injection]) -> StarLightCurve:
    """Return the light curve with the injections in its raw flux, labelled synthetic."""
    model = np.ones(lc.time.size)
    for injection in injections:
        model *= signal_model(lc.time, injection)
    return replace(lc, flux=lc.flux * model, synthetic=True)


def _promoted(tces: pd.DataFrame) -> list[dict[str, Any]]:
    """Return the promoted TCE rows (a table without ``promotion`` has none)."""
    if tces.empty or "promotion" not in tces.columns:
        return []
    keep = tces["promotion"].astype(str).str.contains("promoted")
    return [{str(k): v for k, v in row.items()} for row in tces[keep].to_dict("records")]


def _event_times(row: Mapping[str, Any]) -> list[float]:
    times = [float(row["t0_btjd"])]
    second = row.get("t0_2_btjd")
    if second is not None and np.isfinite(float(second)):
        times.append(float(second))
    return times


def recovery_detail(
    injection: Injection, tces: pd.DataFrame, fraction: float, alias_rel_tolerance: float
) -> dict[str, Any]:
    """Return how the promoted TCEs recover one injection (operator decision 2026-12-01).

    Only promoted TCEs count, in every mode. Events match within ``fraction``
    of the injected duration.

    - ``any_event_found``: a promoted single or duo TCE has an event at an
      injected epoch, or a promoted periodic TCE has every injected epoch on
      its ephemeris.
    - ``recovered``: for a single or periodic injection, the same. For a duo,
      a promoted duo TCE whose two events are the injection's two epochs
      (``data_epochs``, or its epochs when it has exactly two).
    - ``alias_contained`` (duos): that duo TCE keeps an alias within
      ``alias_rel_tolerance`` of the injected period among its surviving ones.
    - ``recovered_as``: the kinds of the matching TCEs.
    """
    tol = fraction * injection.duration_days
    epochs = list(injection.data_epochs or injection.epochs)
    kinds: set[str] = set()
    pair_rows: list[dict[str, Any]] = []
    for row in _promoted(tces):
        kind = str(row["kind"])
        if kind == "periodic":
            period = float(row["period_days"])
            offsets = [
                abs(((e - float(row["t0_btjd"]) + period / 2) % period) - period / 2)
                for e in injection.epochs
            ]
            if all(o < tol for o in offsets):
                kinds.add(kind)
            continue
        times = _event_times(row)
        if any(abs(t - e) < tol for t in times for e in epochs):
            kinds.add(kind)
        if (
            kind == "duo"
            and len(epochs) == 2  # noqa: PLR2004 - a pair
            and len(times) == 2  # noqa: PLR2004
            and abs(times[0] - epochs[0]) < tol
            and abs(times[1] - epochs[1]) < tol
        ):
            pair_rows.append(row)
    found = bool(kinds)
    contained = False
    for row in pair_rows:
        aliases = row.get("aliases")
        surviving = (
            [float(a["period_days"]) for a in aliases if not bool(a["pruned"])]
            if aliases is not None
            else []
        )
        period = injection.period_days
        contained = contained or any(
            abs(p - period) <= alias_rel_tolerance * period for p in surviving
        )
    return {
        "recovered": bool(pair_rows) if injection.mode == "duo" else found,
        "any_event_found": found,
        "alias_contained": contained,
        "recovered_as": "+".join(sorted(kinds)),
    }


def recovered(injection: Injection, tces: pd.DataFrame, fraction: float) -> bool:
    """Return whether the promoted TCEs recover the injection (``recovery_detail``)."""
    return bool(recovery_detail(injection, tces, fraction, 0.0)["recovered"])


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


def apply_job_injections(lc: StarLightCurve, job: Mapping[str, Any]) -> StarLightCurve:
    """Return the light curve with a job's injections (``job["injections"]``) in its raw flux."""
    payload = job.get("injections") or []
    if not payload:
        return lc
    return inject(lc, [from_payload(p) for p in payload])


def run_time_drops(runtime_cfg: Mapping[str, Any]) -> set[int]:
    """Return the TIC IDs left out of injection-recovery for run time.

    ``configs/runtime.toml [injection] drop_for_run_time`` (operational; an
    operator decision per star). They are counted and reported, never silent.
    """
    return {int(t) for t in runtime_cfg.get("injection", {}).get("drop_for_run_time", [])}


def min_gap_days(
    cfg: Mapping[str, Any], detrend_cfg: Mapping[str, Any], t14_max_days: float
) -> float:
    """Return the minimum separation of single-run events: factor x (window + mask width).

    The window is the detrend window's cap and the mask the masked pass's
    width for the longest searched duration, so no two events of a run can
    share a window or a mask.
    """
    window = float(detrend_cfg["window"]["cap_days"])
    mask = float(detrend_cfg["masked"]["width_factor"]) * t14_max_days
    return float(cfg["single_separation_factor"]) * (window + mask)


def build_jobs(
    base_jobs: Sequence[Mapping[str, Any]],
    stars: Mapping[int, Star],
    cfg: Mapping[str, Any],
    gap_days: float,
) -> list[dict[str, Any]]:
    """Return the injection-recovery search jobs (Phase 3 plan P3.2).

    Per star: one job per periodic and per duo injection, and one per single
    run of up to ``single_events_per_run`` lone events. Each job is the
    star's observed search job with its own variant label (the manifest key),
    ``search_variant = "observed"`` (the search itself is unchanged), its
    injections (labelled synthetic) and its own output directory under the
    base job's.
    """
    jobs = []
    for base in base_jobs:
        tic = int(base["tic_id"])
        star = stars[tic]
        rng = np.random.default_rng(int(cfg["seed"]) + tic)
        # The periodic and single draws are unchanged by the duo rule: the
        # same generator is consumed in the same order (span-drawn duos
        # included), so their finished jobs stand.
        grid = draw_grid(star, cfg, rng)
        runs = single_runs(star, cfg, gap_days, rng)
        on_data = str(cfg.get("duo_draw", "span")) == "data"
        if on_data:
            duo_rng = np.random.default_rng([int(cfg["seed"]), tic, DUO_STREAM])
            duos = draw_duos(star, cfg, duo_rng)
            grid = [inj for inj in grid if inj.mode != "duo"]
        labelled: list[tuple[str, list[Injection]]] = [
            (f"inj-{inj.mode}-{i:02d}", [inj]) for i, inj in enumerate(grid)
        ]
        if on_data:
            labelled += [(f"{DUO_ON_DATA}-{i:02d}", [inj]) for i, inj in enumerate(duos)]
        labelled += [(f"inj-single-{r:02d}", run) for r, run in enumerate(runs) if run]
        for label, injections in labelled:
            jobs.append(
                {
                    **base,
                    "variant": label,
                    "search_variant": "observed",
                    "step": "injection",
                    "injections": [to_payload(i) for i in injections],
                    "out_dir": str(Path(str(base["out_dir"])).parent / "injection" / label),
                    "synthetic": True,
                }
            )
    return jobs


def recovery(
    jobs: Sequence[Mapping[str, Any]],
    read_tces: Callable[[Mapping[str, Any]], pd.DataFrame],
    rules: float | Mapping[str, float],
    coverage_of: Callable[[int], Coverage | None] | None = None,
) -> pd.DataFrame:
    """Return one row per injection with how the job's promoted TCEs recovered it (synthetic).

    ``read_tces(job)`` returns the TCE table the job's search wrote.
    ``rules``: the matching fraction of the duration, or a mapping with
    ``fraction``, ``alias_rel_tolerance`` and ``min_coverage``. With
    ``coverage_of(tic_id)``, each row also carries ``n_covered``, the number
    of injected epochs covered by good cadences (``min_coverage``), and a
    duo's two sectors.
    """
    given = rules if isinstance(rules, Mapping) else {"fraction": float(rules)}
    fraction = float(given["fraction"])
    alias_rel_tolerance = float(given.get("alias_rel_tolerance", 0.0))
    min_coverage = float(given.get("min_coverage", 0.0))
    rows = []
    for job in jobs:
        tces = read_tces(job)
        for payload in job.get("injections") or []:
            injection = from_payload(payload)
            row = {
                "tic_id": injection.tic_id,
                "variant": str(job.get("variant", "")),
                "mode": injection.mode,
                "period_days": injection.period_days,
                "radius_ratio": injection.radius_ratio,
                "impact": injection.impact,
                "duration_days": injection.duration_days,
                "n_epochs": len(injection.epochs),
                **recovery_detail(injection, tces, fraction, alias_rel_tolerance),
                "synthetic": True,
            }
            coverage = coverage_of(injection.tic_id) if coverage_of is not None else None
            if coverage is not None:
                row["n_covered"] = len(covered_epochs(injection, coverage, min_coverage))
                if len(injection.data_epochs) == 2:  # noqa: PLR2004 - a duo drawn on the data
                    row["sector_1"] = coverage.sector_at(injection.data_epochs[0])
                    row["sector_2"] = coverage.sector_at(injection.data_epochs[1])
            rows.append(row)
    return pd.DataFrame(rows)
