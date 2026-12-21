"""Upper limit on the rate of long-period giant planets in the searched sample.

The expected number of detections per unit occurrence rate is

    N_eff = sum over stars of the mean over periods of
            keep(star) x P_transit(star, P) x P_detectable(star, P) x efficiency(P),

with periods log-uniform in [period_min, period_max] (paper/limit.toml):

- P_transit = R_star / a, with a from Kepler's third law and the TIC radius and
  mass (stars without both are left out and counted);
- P_detectable: the share of orbital phases for which at least one transit
  falls in a sector the star has a TESS-SPOC light curve of, and at most two
  transits fall in all its observed sectors (sector start to stop, configs/
  tess_sectors.toml; gaps inside a sector are not removed, so this is slightly
  overstated). QLP single events are never promoted
  (configs/search.toml [single] unpromoted_products), and a star with three or
  more distinct events, or a periodic TCE, is removed by the triage's
  repeating rule (configs/exploratory.toml [triage.repeating]);
- efficiency: injected single transits with radius ratio in the chosen bin, on
  stars of the campaigns' Tmag bins and in a sector with a TESS-SPOC light
  curve, recovered by a promoted single TCE, per period bin
  (data:campaigns/injection/injection_recovery.parquet). The injection
  campaign put up to ten single events on a star in one search, and two of
  them could be found together as one duo TCE; a real lone transit cannot be,
  so only single TCEs count. The sector of each injected event is not stored:
  the draws are made again from their seed and every one is checked against
  the stored period and radius ratio;
- keep(star): the triage's surviving share of recovered and promoted injected
  events with companions of at most max_radius_rjup Jupiter radii
  (data:triage_recovery/recovery.json), times the share of the radius-ratio
  bin (uniform, as injected) with k x R_star at most that radius. Above it the
  depth rule removes every event (the measured surviving share is 0).

The upper limit is the Poisson limit for 0, 1 and 2 detections divided by
N_eff: 0 when both stars that the rules keep as candidates are taken as
explained by the checks added after the review, 2 when both are counted.
The first version of the paper counted one. ``legacy`` gives the same
numbers by the method of the first version of the paper (one keep rate for
the whole bin, every observed sector, any promoted TCE, and three or more
transits counted as detectable), so that the text can give both. Run through numbers_table.py.
"""

import itertools
import json
import tomllib
from collections.abc import Iterable
from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy.stats import chi2

import paperlib
from golge.campaign.explore import RSUN_IN_RJUP
from golge.config import load_config
from golge.search.pipeline import _t14_max, sector_spans_btjd
from golge.validation.injection import Star, draw_grid, min_gap_days, single_runs
from paperlib import Source

G_SI = 6.674e-11
M_SUN = 1.989e30
R_SUN = 6.957e8
DAY = 86400.0
PHASES = 400
LIMIT = Source("repo", "paper/limit.toml")
INJECTION = Source("data", "campaigns/injection/injection_recovery.parquet")
INJECTION_ROOT = Source("data", "campaigns/injection")
RECOVERY = Source("data", "triage_recovery/recovery.json")


@dataclass(frozen=True)
class Rates:
    """N_eff and the two upper limits of one method."""

    n_eff: float
    rate_zero: float
    rate_one: float
    mean_covered: float
    mean_efficiency: float


@dataclass(frozen=True)
class Limit:
    """The result and its parts."""

    stars: int
    stars_without_parameters: int
    n_eff: float
    mean_transit: float
    mean_covered: float
    mean_efficiency: float
    mean_planet_share: float
    mean_three_or_more: float
    triage_share: float
    upper_zero: float
    upper_one: float
    upper_two: float
    rate_zero: float
    rate_one: float
    rate_two: float
    period_min: float
    period_max: float
    confidence: float
    singles_regenerated: int
    legacy: Rates


def poisson_upper(n: int, confidence: float) -> float:
    """Return the one-sided Poisson upper limit for ``n`` observed events."""
    return float(chi2.ppf(confidence, 2 * (n + 1)) / 2)


def transit_counts(windows: list[tuple[float, float]], period: float) -> np.ndarray:
    """Return, for ``PHASES`` evenly spaced phases, the number of transits inside the windows."""
    t0 = (np.arange(PHASES) + 0.5) / PHASES * period
    n = np.zeros(PHASES, dtype=int)
    for start, stop in windows:
        n += (np.floor((stop - t0) / period) - np.floor((start - t0) / period)).astype(int)
    return n


def single_sectors() -> pd.DataFrame:
    """Return, per injected single event, whether its sector has a TESS-SPOC light curve.

    The injection campaign's draws (``golge.validation.injection.build_jobs``:
    one generator per star seeded with seed + TIC, the periodic and duo grid
    first, then the single runs on the star's cadences, events at least
    ``min_gap_days`` apart) are made again; every stored single must be found
    by its period and radius ratio, or the function stops.
    """
    root = INJECTION_ROOT.path
    cfg = load_config("validation")["injection"]
    detrend = load_config("detrend")
    inj = pd.read_parquet(INJECTION.path)
    singles = inj[inj["mode"] == "single"]
    tic = pd.read_parquet(root / "tic_params.parquet", columns=["ID", "rad", "mass"])
    tic["ID"] = tic["ID"].astype("int64")
    tic = tic[tic["ID"].isin(inj["tic_id"].unique())]
    radius_of = dict(zip(tic["ID"].astype(int), tic["rad"].astype(float), strict=True))
    mass_of = dict(zip(tic["ID"].astype(int), tic["mass"].astype(float), strict=True))
    t14_max = max(
        _t14_max({"radius_rsun": r, "mass_msun": m}, detrend["window"])
        for r, m in zip(tic["rad"], tic["mass"], strict=True)
        if np.isfinite(r) and np.isfinite(m)
    )
    gap = min_gap_days(cfg, detrend, t14_max)
    found: dict[int, bool] = {}
    for star_id in sorted(int(x) for x in singles["tic_id"].unique()):
        rows = singles[singles["tic_id"] == star_id]
        points = pd.read_parquet(
            root / "lightcurves" / f"tic{star_id}_points.parquet",
            columns=["time_btjd", "sector", "source_product"],
        )
        time = points["time_btjd"].to_numpy(dtype=float)
        sector = points["sector"].to_numpy()
        spoc = set(points.loc[points["source_product"] == "TESS-SPOC", "sector"].astype(int))
        radius_cm = radius_of[star_id] * 6.957e10
        density = mass_of[star_id] * 1.98847e33 / (4 / 3 * np.pi * radius_cm**3)
        star = Star(star_id, time, density, (0.0, 0.0), None)
        rng = np.random.default_rng(int(cfg["seed"]) + star_id)
        draw_grid(star, cfg, rng)
        for index, run in enumerate(single_runs(star, cfg, gap, rng)):
            mine = rows[rows["variant"] == f"inj-single-{index:02d}"]
            for injection in run:
                hit = mine[
                    np.isclose(mine["period_days"], injection.period_days, rtol=1e-9)
                    & np.isclose(mine["radius_ratio"], injection.radius_ratio, rtol=1e-9)
                ]
                if len(hit) == 1:
                    where = int(sector[int(np.argmin(np.abs(time - injection.epochs[0])))])
                    found[int(hit.index[0])] = where in spoc
    if len(found) != len(singles):
        msg = f"{len(singles) - len(found)} injected singles were not drawn again"
        raise SystemExit(msg)
    return pd.DataFrame({"spoc_sector": pd.Series(found)})


def efficiency_by_period(
    config: dict[str, object], *, legacy: bool
) -> tuple[np.ndarray, np.ndarray, int]:
    """Return the period-bin edges, the single-event efficiency per bin, the singles drawn again."""
    inj = pd.read_parquet(INJECTION.path)
    tmag_bins = config["tmag_bins"]
    if not isinstance(tmag_bins, list):
        msg = "tmag_bins must be a list"
        raise TypeError(msg)
    keep = (
        (inj["mode"] == "single")
        & (inj["k_bin"].astype(str) == str(config["radius_ratio_bin"]))
        & inj["tmag_bin"].isin(tmag_bins)
    )
    regenerated = 0
    if legacy:
        hit = inj["recovered"].astype(bool)
    else:
        sectors = single_sectors()
        regenerated = len(sectors)
        inj = inj.join(sectors)
        keep &= inj["spoc_sector"].eq(other=True)
        hit = inj["recovered_as"].astype(str).str.contains("single")
    sub = inj[keep]
    edges = sorted(
        {
            float(x)
            for interval in sub["period_bin"].astype(str)
            for x in interval.strip("(]").split(", ")
        }
    )
    eff = np.array(
        [
            hit[sub.index][(sub["period_days"] > lo) & (sub["period_days"] <= hi)].mean()
            for lo, hi in itertools.pairwise(edges)
        ]
    )
    return np.array(edges), eff, regenerated


def searched_stars(
    exclude: frozenset[int] = frozenset(),
) -> Iterable[tuple[pd.DataFrame, list[str]]]:
    """Yield, per searched campaign not in ``exclude``, its stars with parameters and sectors."""
    for n in (*paperlib.LOCAL_CAMPAIGNS, *paperlib.TIKE_CAMPAIGNS):
        if n in exclude:
            continue
        status_src = paperlib.campaign_file(n, "search_status.parquet")
        if not status_src.exists():
            continue
        status = pd.read_parquet(status_src.path, columns=["tic_id", "state"])
        ready = set(status.loc[status["state"] == "ready", "tic_id"])
        sel_src = paperlib.campaign_file(n, "selection.parquet")
        sel = pd.read_parquet(sel_src.path, columns=["tic_id", "selected", "lc_sectors"])
        sel = sel[sel["selected"] & sel["tic_id"].isin(ready)]
        tic_src = paperlib.campaign_file(n, "tic_params.parquet")
        tic = pd.read_parquet(tic_src.path, columns=["ID", "rad", "mass"]).rename(
            columns={"ID": "tic_id"}
        )
        tic["tic_id"] = tic["tic_id"].astype("int64")
        files_src = paperlib.campaign_file(n, "files.parquet")
        files = pd.read_parquet(files_src.path, columns=["tic_id", "sector", "product"])
        spoc_rows = files[files["product"] == "TESS-SPOC"]
        spoc: dict[int, set[int]] = {}
        for star, sector in zip(spoc_rows["tic_id"], spoc_rows["sector"], strict=True):
            spoc.setdefault(int(star), set()).add(int(sector))
        table = sel.merge(tic, on="tic_id", how="left")
        table["spoc_sectors"] = [
            tuple(sorted(spoc.get(int(star), set()))) for star in table["tic_id"]
        ]
        yield table, [str(status_src), str(sel_src), str(tic_src), str(files_src)]


def compute(  # noqa: PLR0915 - one pass over the stars
    exclude: frozenset[int] = frozenset(),
    *,
    radius_ratio_bin: str | None = None,
    triage_share: float | None = None,
) -> tuple[Limit, list[str]]:
    """Return the limit over the campaigns not in ``exclude``, and the files it read.

    ``radius_ratio_bin`` and ``triage_share`` replace paper/limit.toml's bin
    and the keep rate of all planet-sized events, for a second bin whose keep
    rate is measured on its own events (pre-registration 2, A7); the paper's
    limit uses neither.
    """
    config = tomllib.loads(LIMIT.path.read_text(encoding="utf-8"))
    if radius_ratio_bin is not None:
        config["radius_ratio_bin"] = radius_ratio_bin
    pmin, pmax = float(config["period_min_days"]), float(config["period_max_days"])
    periods = np.geomspace(pmin, pmax, int(config["periods"]))
    k_lo, k_hi = (float(x) for x in str(config["radius_ratio_bin"]).strip("(]").split(","))
    max_rjup = float(load_config("exploratory")["triage"]["depth"]["max_radius_rjup"])
    effs = {}
    regenerated = 0
    for first_method in (False, True):
        edges, eff, count = efficiency_by_period(config, legacy=first_method)
        regenerated = max(regenerated, count)
        which = np.clip(np.searchsorted(edges, periods, side="left") - 1, 0, len(eff) - 1)
        effs[first_method] = eff[which]
    spans = sector_spans_btjd(load_config("tess_sectors"))
    if triage_share is None:
        triage_share = float(
            json.loads(RECOVERY.path.read_text(encoding="utf-8"))["survive_among_planet_sized"][
                "share"
            ]
        )
    sources = [str(LIMIT), str(INJECTION), str(INJECTION_ROOT), str(RECOVERY)]
    sources.append("repo:configs/tess_sectors.toml")
    sums = dict.fromkeys(
        ("total", "transit", "detectable", "planet", "three", "legacy", "legacy_cov"), 0.0
    )
    stars = without = 0
    cache: dict[tuple[tuple[int, ...], tuple[int, ...]], tuple[np.ndarray, ...]] = {}
    for table, files in searched_stars(exclude):
        sources += files
        for rad, mass, lc_sectors, spoc in zip(
            table["rad"].to_numpy(dtype=float, na_value=np.nan),
            table["mass"].to_numpy(dtype=float, na_value=np.nan),
            table["lc_sectors"],
            table["spoc_sectors"],
            strict=True,
        ):
            if not (np.isfinite(rad) and np.isfinite(mass) and rad > 0 and mass > 0):
                without += 1
                continue
            sectors = tuple(sorted(int(s) for s in np.asarray(lc_sectors).tolist()))
            own = tuple(s for s in (spoc if isinstance(spoc, tuple) else ()) if s in sectors)
            if (sectors, own) not in cache:
                every = [spans[s] for s in sectors if s in spans]
                spoc_windows = [spans[s] for s in own if s in spans]
                parts = []
                for p in periods:
                    n_all, n_spoc = transit_counts(every, p), transit_counts(spoc_windows, p)
                    parts.append(
                        (
                            np.mean(n_all >= 1),
                            np.mean((n_spoc >= 1) & (n_all <= 2)),  # noqa: PLR2004 - repeating rule
                            np.mean(n_all >= 3),  # noqa: PLR2004 - repeating rule
                        )
                    )
                cache[sectors, own] = tuple(np.array(v) for v in zip(*parts, strict=True))
            covered_any, detectable, three = cache[sectors, own]
            a = (G_SI * mass * M_SUN * (periods * DAY) ** 2 / (4 * np.pi**2)) ** (1 / 3)
            p_tr = np.minimum(rad * R_SUN / a, 1.0)
            k_max = max_rjup / (rad * RSUN_IN_RJUP)
            planet = float(np.clip((k_max - k_lo) / (k_hi - k_lo), 0.0, 1.0))
            sums["total"] += triage_share * planet * float(np.mean(p_tr * detectable * effs[False]))
            sums["legacy"] += triage_share * float(np.mean(p_tr * covered_any * effs[True]))
            sums["transit"] += float(np.mean(p_tr))
            sums["detectable"] += float(np.mean(detectable))
            sums["legacy_cov"] += float(np.mean(covered_any))
            sums["planet"] += planet
            sums["three"] += float(np.mean(three))
            stars += 1
    confidence = float(config["confidence"])
    up0, up1 = poisson_upper(0, confidence), poisson_upper(1, confidence)
    up2 = poisson_upper(2, confidence)
    n_eff = sums["total"]
    legacy = Rates(
        n_eff=sums["legacy"],
        rate_zero=up0 / sums["legacy"],
        rate_one=up1 / sums["legacy"],
        mean_covered=sums["legacy_cov"] / stars,
        mean_efficiency=float(np.mean(effs[True])),
    )
    result = Limit(
        stars=stars,
        stars_without_parameters=without,
        n_eff=n_eff,
        mean_transit=sums["transit"] / stars,
        mean_covered=sums["detectable"] / stars,
        mean_efficiency=float(np.mean(effs[False])),
        mean_planet_share=sums["planet"] / stars,
        mean_three_or_more=sums["three"] / stars,
        triage_share=triage_share,
        upper_zero=up0,
        upper_one=up1,
        upper_two=up2,
        rate_zero=up0 / n_eff,
        rate_one=up1 / n_eff,
        rate_two=up2 / n_eff,
        period_min=pmin,
        period_max=pmax,
        confidence=confidence,
        singles_regenerated=regenerated,
        legacy=legacy,
    )
    return result, sources


if __name__ == "__main__":
    limit, _ = compute()
    print(limit)
