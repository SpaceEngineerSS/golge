"""Upper limit on the rate of long-period giant planets in the searched sample.

The expected number of detections per unit occurrence rate is

    N_eff = triage share x sum over stars of the mean over periods of
            P_transit(star, P) x P_covered(star, P) x efficiency(P),

with periods log-uniform in [period_min, period_max] (paper/limit.toml):

- P_transit = R_star / a, with a from Kepler's third law and the TIC radius and
  mass (stars without both are left out and counted);
- P_covered: the share of orbital phases for which at least one transit falls
  inside the star's observed sectors (sector start to stop, configs/
  tess_sectors.toml; gaps inside a sector are not removed, so coverage is
  slightly overstated);
- efficiency: injected single transits with radius ratio in the chosen bin,
  on stars of the campaigns' Tmag bins, recovered by a promoted TCE, per
  period bin (data:campaigns/injection/injection_recovery.parquet);
- triage share: the surviving share of recovered and promoted injected events
  with companions of at most 2 Jupiter radii (data:triage_recovery/recovery.json).

The upper limit is the Poisson limit for 0 and for 1 detection divided by
N_eff. Run through numbers_table.py.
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
from golge.config import load_config
from golge.search.pipeline import sector_spans_btjd
from paperlib import Source

G_SI = 6.674e-11
M_SUN = 1.989e30
R_SUN = 6.957e8
DAY = 86400.0
LIMIT = Source("repo", "paper/limit.toml")
INJECTION = Source("data", "campaigns/injection/injection_recovery.parquet")
RECOVERY = Source("data", "triage_recovery/recovery.json")


@dataclass(frozen=True)
class Limit:
    """The result and its parts."""

    stars: int
    stars_without_parameters: int
    n_eff: float
    mean_transit: float
    mean_covered: float
    mean_efficiency: float
    triage_share: float
    upper_zero: float
    upper_one: float
    rate_zero: float
    rate_one: float
    period_min: float
    period_max: float
    confidence: float


def poisson_upper(n: int, confidence: float) -> float:
    """Return the one-sided Poisson upper limit for ``n`` observed events."""
    return float(chi2.ppf(confidence, 2 * (n + 1)) / 2)


def covered_share(windows: list[tuple[float, float]], period: float) -> float:
    """Return the share of phases in [0, period) with a transit inside some window."""
    pieces = []
    for start, stop in windows:
        if stop - start >= period:
            return 1.0
        a, b = start % period, stop % period
        if a <= b:
            pieces.append((a, b))
        else:
            pieces.extend([(a, period), (0.0, b)])
    pieces.sort()
    covered, end = 0.0, -1.0
    for a, b in pieces:
        if a > end:
            covered += b - a
            end = b
        elif b > end:
            covered += b - end
            end = b
    return min(covered / period, 1.0)


def efficiency_by_period(config: dict[str, object]) -> tuple[np.ndarray, np.ndarray]:
    """Return the period-bin edges and the single-transit efficiency per bin."""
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
            sub.loc[(sub["period_days"] > lo) & (sub["period_days"] <= hi), "recovered"].mean()
            for lo, hi in itertools.pairwise(edges)
        ]
    )
    return np.array(edges), eff


def searched_stars() -> Iterable[tuple[pd.DataFrame, list[str]]]:
    """Yield, per searched campaign, its searched stars with parameters and sectors."""
    for n in (*paperlib.LOCAL_CAMPAIGNS, *paperlib.TIKE_CAMPAIGNS):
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
        yield sel.merge(tic, on="tic_id", how="left"), [str(status_src), str(sel_src), str(tic_src)]


def compute() -> tuple[Limit, list[str]]:
    """Return the limit and the files it read."""
    config = tomllib.loads(LIMIT.path.read_text(encoding="utf-8"))
    pmin, pmax = float(config["period_min_days"]), float(config["period_max_days"])
    periods = np.geomspace(pmin, pmax, int(config["periods"]))
    edges, eff = efficiency_by_period(config)
    which = np.clip(np.searchsorted(edges, periods, side="left") - 1, 0, len(eff) - 1)
    eff_p = eff[which]
    spans = sector_spans_btjd(load_config("tess_sectors"))
    triage_share = float(
        json.loads(RECOVERY.path.read_text(encoding="utf-8"))["survive_among_planet_sized"]["share"]
    )
    sources = [str(LIMIT), str(INJECTION), str(RECOVERY), "repo:configs/tess_sectors.toml"]
    total = transit_sum = covered_sum = eff_sum = 0.0
    stars = without = 0
    cover_cache: dict[tuple[int, ...], np.ndarray] = {}
    for table, files in searched_stars():
        sources += files
        rads = table["rad"].to_numpy(dtype=float, na_value=np.nan)
        masses = table["mass"].to_numpy(dtype=float, na_value=np.nan)
        for rad, mass, lc_sectors in zip(rads, masses, table["lc_sectors"], strict=True):
            if not (np.isfinite(rad) and np.isfinite(mass) and rad > 0 and mass > 0):
                without += 1
                continue
            sectors = tuple(sorted(int(s) for s in np.asarray(lc_sectors).tolist()))
            if sectors not in cover_cache:
                windows = [spans[s] for s in sectors if s in spans]
                cover_cache[sectors] = np.array([covered_share(windows, p) for p in periods])
            cov = cover_cache[sectors]
            a = (G_SI * mass * M_SUN * (periods * DAY) ** 2 / (4 * np.pi**2)) ** (1 / 3)
            p_tr = np.minimum(rad * R_SUN / a, 1.0)
            total += float(np.mean(p_tr * cov * eff_p))
            transit_sum += float(np.mean(p_tr))
            covered_sum += float(np.mean(cov))
            eff_sum += float(np.mean(eff_p))
            stars += 1
    n_eff = triage_share * total
    confidence = float(config["confidence"])
    up0, up1 = poisson_upper(0, confidence), poisson_upper(1, confidence)
    result = Limit(
        stars=stars,
        stars_without_parameters=without,
        n_eff=n_eff,
        mean_transit=transit_sum / stars,
        mean_covered=covered_sum / stars,
        mean_efficiency=eff_sum / stars,
        triage_share=triage_share,
        upper_zero=up0,
        upper_one=up1,
        rate_zero=up0 / n_eff,
        rate_one=up1 / n_eff,
        period_min=pmin,
        period_max=pmax,
        confidence=confidence,
    )
    return result, sources


if __name__ == "__main__":
    limit, _ = compute()
    print(limit)
