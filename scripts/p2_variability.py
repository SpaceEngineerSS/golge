"""Star variability, a star-level variability metric, and the veto's completeness cost.

Usage:
    python scripts/p2_variability.py periodogram TIC [TIC ...]
    python scripts/p2_variability.py beta
    python scripts/p2_variability.py veto-cost
    python scripts/p2_variability.py depth-floor

All three read the pilot light curves with the cleaning of configs/detrend.toml
(quality, stray light, momentum dumps, orbit edges, outlier cut, veto) and the
per-star detrending window of the periodic search, which keeps variability
on timescales up to about a day.

The variability metric is the time-averaging factor beta of Winn et al. (2008,
ApJ 683, 1076, Sec. 3, Eq. 2): residuals are averaged in bins of N points, and
beta = sigma_N / (sigma_1 / sqrt(N) * sqrt(M / (M - 1))), with sigma_1 the
scatter of the unbinned residuals, sigma_N that of the M bin means. beta = 1
for white noise. Here it is computed per sector on 6, 9 and 12 h bins (the
durations where the QLP false alarms concentrate), and a star's value per
product is the median over those bins and sectors.
"""

import sys

import numpy as np
import pandas as pd
from astropy.timeseries import LombScargle

from golge.campaign.jobs import stellar_table
from golge.campaign.store import campaign_dir
from golge.config import load_config
from golge.detrend.biweight import detrend
from golge.detrend.masks import build_masks
from golge.search.pipeline import _t14_max, star_windows, stellar_parameters
from golge.search.stitch import StarLightCurve, load_star, stitch
from golge.search.veto import intervals_for

HOURS = (6.0, 9.0, 12.0)
# Peaks closer than this in frequency (cycles per day) are one peak.
PEAK_SEPARATION = 0.05
ROOT = campaign_dir(load_config("selection")["sample"]["name"])
DETREND = load_config("detrend")


def _selected() -> pd.DataFrame:
    sel = pd.read_parquet(ROOT / "selection.parquet")
    return sel[sel["selected"]].set_index("tic_id")


def _veto() -> pd.DataFrame:
    path = ROOT / "veto_intervals.parquet"
    return pd.read_parquet(path) if path.is_file() else pd.DataFrame()


def _cleaned(lc: StarLightCurve, ccds: object, *, with_veto: bool = True) -> np.ndarray:
    placements = [tuple(int(v) for v in c) for c in ccds]  # type: ignore[attr-defined]
    veto = intervals_for(_veto(), placements) if with_veto else None
    return build_masks(lc, DETREND["masks"], DETREND["outliers"], veto).good


def _residuals(tic: int, lc: StarLightCurve, good: np.ndarray) -> np.ndarray:
    stellar_row = stellar_table(ROOT, [tic]).set_index("ID").loc[tic].to_dict()
    stellar = stellar_parameters(
        {str(k): (None if pd.isna(v) else v) for k, v in stellar_row.items()},
        DETREND["fallback"],
    )
    windows = star_windows(lc, _t14_max(stellar, DETREND["window"]), DETREND["window"])
    return detrend(lc.time, lc.flux, good, lc.sector, windows) - 1.0


def _has_data(tic: int) -> bool:
    path = ROOT / "lightcurves" / f"tic{tic}_segments.parquet"
    return path.is_file() and not pd.read_parquet(path).empty


def _all_products(tic: int) -> list[StarLightCurve]:
    """Return one light curve per product, each with every sector that product has."""
    points = pd.read_parquet(ROOT / "lightcurves" / f"tic{tic}_points.parquet")
    segments = pd.read_parquet(ROOT / "lightcurves" / f"tic{tic}_segments.parquet")
    out = []
    for product in sorted(points["source_product"].unique()):
        p = points[points["source_product"] == product]
        s = segments[segments["source_product"] == product]
        out.append(stitch(p, s, [product]))
    return out


def periodogram(tics: list[int]) -> pd.DataFrame:
    """Return the three strongest Lomb-Scargle peaks per star, product and season."""
    sel = _selected()
    rows = []
    for tic in tics:
        for lc in _all_products(tic):
            good = _cleaned(lc, sel.loc[tic, "observed_ccds"])
            resid = _residuals(tic, lc, good)
            ok = good & np.isfinite(resid)
            t, r = lc.time[ok], resid[ok]
            if t.size < 100:  # noqa: PLR2004
                continue
            freq = np.linspace(1 / 3.0, 24.0, 40000)  # periods 1 h to 3 d
            ls = LombScargle(t, r)
            power = ls.power(freq)
            order = np.argsort(power)[::-1]
            picked: list[float] = []
            for i in order:
                if all(abs(freq[i] - f) > PEAK_SEPARATION for f in picked):
                    picked.append(float(freq[i]))
                if len(picked) == 3:  # noqa: PLR2004
                    break
            for f in picked:
                model = ls.model(np.linspace(0, 1 / f, 200), f)
                rows.append(
                    {
                        "tic_id": tic,
                        "product": str(lc.product[0]),
                        "sectors": ",".join(str(s) for s in lc.sectors()),
                        "period_hours": 24.0 / f,
                        "power": float(power[np.argmin(np.abs(freq - f))]),
                        "semi_amplitude_ppm": 1e6 * float(np.ptp(model)) / 2,
                        "fap": float(ls.false_alarm_probability(power.max())),
                        "rms_ppm": 1e6 * float(np.std(r)),
                    }
                )
    return pd.DataFrame(rows)


def _beta(t: np.ndarray, r: np.ndarray, hours: float) -> float:
    width = hours / 24.0
    index = np.floor((t - t.min()) / width).astype(int)
    counts = np.bincount(index)
    n = int(np.median(counts[counts > 0]))
    full = np.flatnonzero(counts >= max(2, int(0.8 * n)))
    m = full.size
    if m < 4:  # noqa: PLR2004
        return float("nan")
    sums = np.bincount(index, weights=r)
    means = sums[full] / counts[full]
    sigma_1 = float(np.std(r))
    expected = sigma_1 / np.sqrt(n) * np.sqrt(m / (m - 1))
    return float(np.std(means) / expected) if expected > 0 else float("nan")


def beta_table() -> pd.DataFrame:
    """Return beta per star and product, with the per-sector values summarised."""
    sel = _selected()
    priority = load_config("search")["stitch"]["priority"]
    rows = []
    for tic in (int(t) for t in sel.index):
        if not _has_data(tic):
            continue
        lc = load_star(ROOT / "lightcurves", tic, priority)
        good = _cleaned(lc, sel.loc[tic, "observed_ccds"])
        resid = _residuals(tic, lc, good)
        for product in np.unique(lc.product):
            values: list[float] = []
            for sector in np.unique(lc.sector[lc.product == product]):
                m = (lc.sector == sector) & good & np.isfinite(resid)
                if m.sum() < 100:  # noqa: PLR2004
                    continue
                values.extend(_beta(lc.time[m], resid[m], h) for h in HOURS)
            finite = [v for v in values if np.isfinite(v)]
            rows.append(
                {
                    "tic_id": tic,
                    "product": str(product),
                    "beta_6_12h": float(np.median(finite)) if finite else float("nan"),
                    "n_values": len(finite),
                    "tmag": float(str(sel.loc[tic, "tmag"])),
                    "teff_k": float(str(sel.loc[tic, "teff_k"])),
                }
            )
    frame = pd.DataFrame(rows)
    frame.to_parquet(ROOT / "star_variability.parquet", index=False)
    return frame


def veto_cost(n_per_star: int = 2000, seed: int = 20261103) -> pd.DataFrame:
    """Return the fraction of injected transit times that overlap vetoed data.

    Transit centres are drawn uniformly over each star's cadences that survive
    every mask except the veto; a transit is affected when its span overlaps a
    vetoed interval at all, and lost when at least half of it is vetoed.
    """
    sel = _selected()
    priority = load_config("search")["stitch"]["priority"]
    rng = np.random.default_rng(seed)
    rows: list[dict[str, object]] = []
    for tic in (int(t) for t in sel.index):
        if not _has_data(tic):
            continue
        lc = load_star(ROOT / "lightcurves", tic, priority)
        before = _cleaned(lc, sel.loc[tic, "observed_ccds"], with_veto=False)
        after = _cleaned(lc, sel.loc[tic, "observed_ccds"])
        vetoed = before & ~after
        idx = np.flatnonzero(before)
        if idx.size == 0:
            continue
        for hours in (2.0, 6.0, 12.0, 24.0):
            half = hours / 48.0
            centres = lc.time[rng.choice(idx, n_per_star)]
            products = lc.product[np.searchsorted(lc.time, centres).clip(0, lc.time.size - 1)]
            t_veto = lc.time[vetoed]
            t_before = lc.time[before]
            lo, hi = (
                np.searchsorted(t_veto, centres - half),
                np.searchsorted(t_veto, centres + half),
            )
            lo_b = np.searchsorted(t_before, centres - half)
            hi_b = np.searchsorted(t_before, centres + half)
            n_veto, n_all = hi - lo, np.maximum(hi_b - lo_b, 1)
            rows.extend(
                {
                    "tic_id": tic,
                    "product": str(p),
                    "duration_hours": hours,
                    "overlap": bool(v > 0),
                    "half_lost": bool(v >= 0.5 * a),
                }
                for p, v, a in zip(products, n_veto, n_all, strict=True)
            )
    frame = pd.DataFrame(rows)
    return (
        frame.groupby(["product", "duration_hours"])[["overlap", "half_lost"]].mean().reset_index()
    )


def depth_floor(thresholds: tuple[float, ...] = (7.0, 9.0, 12.0, 15.0, 20.0)) -> pd.DataFrame:
    """Return, per product, the median depth and radius that reach each SNR threshold.

    For each star and sector the box uncertainty at duration d is
    sqrt(sigma_w^2 / n + sigma_r(d)^2) (golge.search.single), from the cleaned
    residuals; the depth floor is threshold * that uncertainty, the companion
    radius floor R* sqrt(depth). The star's value is the median over sectors.
    This is a completeness proxy, not an injection-recovery measurement.
    """
    from golge.search.noise import red_noise, robust_sigma  # noqa: PLC0415

    sel = _selected()
    priority = load_config("search")["stitch"]["priority"]
    rows = []
    for tic in (int(t) for t in sel.index):
        if not _has_data(tic):
            continue
        lc = load_star(ROOT / "lightcurves", tic, priority)
        good = _cleaned(lc, sel.loc[tic, "observed_ccds"])
        resid = _residuals(tic, lc, good)
        radius_row = stellar_table(ROOT, [tic]).set_index("ID").loc[tic]
        radius = float(str(radius_row["rad"])) if pd.notna(radius_row["rad"]) else 1.0
        for product in np.unique(lc.product):
            for hours in (6.0, 12.0):
                d = hours / 24.0
                sigmas = []
                for sector in np.unique(lc.sector[lc.product == product]):
                    m = (lc.sector == sector) & good & np.isfinite(resid)
                    if m.sum() < 100:  # noqa: PLR2004
                        continue
                    t, r = lc.time[m], resid[m]
                    sigma_w = robust_sigma(r)
                    n = d / float(np.median(np.diff(t)))
                    sigmas.append(np.sqrt(sigma_w**2 / n + red_noise(t, r, d, sigma_w) ** 2))
                if not sigmas:
                    continue
                sigma = float(np.median(sigmas))
                for threshold in thresholds:
                    depth = threshold * sigma
                    rows.append(
                        {
                            "tic_id": tic,
                            "product": str(product),
                            "duration_hours": hours,
                            "threshold": threshold,
                            "depth_ppm": 1e6 * depth,
                            "radius_earth": 109.1 * radius * np.sqrt(depth),
                        }
                    )
    frame = pd.DataFrame(rows)
    frame.to_parquet(ROOT / "depth_floor.parquet", index=False)
    return (
        frame.groupby(["product", "duration_hours", "threshold"])[["depth_ppm", "radius_earth"]]
        .median()
        .reset_index()
    )


def main() -> None:
    """Run the requested analysis and print its table."""
    command = sys.argv[1]
    pd.set_option("display.width", 200)
    if command == "periodogram":
        table = periodogram([int(a) for a in sys.argv[2:]])
        table.to_parquet(ROOT / "variable_star_periodograms.parquet", index=False)
    elif command == "beta":
        table = beta_table()
    elif command == "depth-floor":
        table = depth_floor()
    elif command == "veto-cost":
        table = veto_cost()
        table.to_parquet(ROOT / "veto_cost.parquet", index=False)
    else:
        message = f"unknown command {command!r}"
        raise SystemExit(message)
    print(table.round(4).to_string(index=False))


if __name__ == "__main__":
    main()
