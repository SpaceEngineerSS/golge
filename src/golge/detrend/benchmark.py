"""Window benchmark: depth retained after detrending, per product and duration.

Labelled-synthetic transits (batman, Kreidberg 2015) are injected into real
pilot light curves. Each segment is detrended twice with the same mask and
window, with and without the injection; the retained depth is the mean
difference inside the transit divided by the injected mean depth. The star's
own noise and variability cancel in that difference.

This measures the attenuation caused by our biweight window. It cannot measure
attenuation by a product's own systematics correction (for example SPOC PDC),
which was applied before the file was published.
"""

from collections.abc import Mapping
from typing import Any

import batman
import numpy as np
import pandas as pd

from golge.detrend.biweight import detrend
from golge.detrend.masks import build_masks
from golge.detrend.window import k_for, window_days
from golge.search.stitch import StarLightCurve

HOURS_PER_DAY = 24.0
BENCHMARK_PERIOD_DAYS = 100.0


def transit_model(time: np.ndarray, t0: float, duration_days: float, depth: float) -> np.ndarray:
    """Return a limb-darkened transit of the given total duration (b = 0)."""
    params = batman.TransitParams()
    params.t0 = t0
    params.per = BENCHMARK_PERIOD_DAYS
    params.rp = float(np.sqrt(depth))
    # For b = 0 and a small planet, T14 ~ (P / pi) (1 + k) / (a/R*).
    params.a = BENCHMARK_PERIOD_DAYS * (1 + params.rp) / (np.pi * duration_days)
    params.inc = 90.0
    params.ecc = 0.0
    params.w = 90.0
    params.u = [0.4, 0.2]
    params.limb_dark = "quadratic"
    return np.asarray(batman.TransitModel(params, time).light_curve(params))


def _segment_lc(points: pd.DataFrame) -> StarLightCurve:
    n = len(points)
    return StarLightCurve(
        tic_id=int(points["tic_id"].iloc[0]),
        time=points["time_btjd"].to_numpy(dtype=float),
        flux=points["flux_norm"].to_numpy(dtype=float),
        flux_err=points["flux_err"].to_numpy(dtype=float),
        quality=points["quality"].to_numpy(dtype=np.int64),
        flux_err_method=points["flux_err_method"].to_numpy(dtype=object),
        sector=points["sector"].to_numpy(dtype=int),
        product=points["source_product"].to_numpy(dtype=object),
        cadence_s=points["cadence_s"].to_numpy(dtype=float),
        photometry={},
        synthetic=n > 0,
        orbit_id=points["orbit_id"].to_numpy(dtype=np.int64),
        background=points["background"].to_numpy(dtype=float),
    )


def retained_depths(
    segment: pd.DataFrame,
    cfg: Mapping[str, Any],
    masks_cfg: Mapping[str, Any],
    rng: np.random.Generator,
) -> list[dict[str, float]]:
    """Inject transits into one segment and return the retained depth of each."""
    lc = _segment_lc(segment.sort_values("time_btjd"))
    good = build_masks(lc, masks_cfg).good
    t_good = lc.time[good]
    if t_good.size < 100:  # noqa: PLR2004
        return []
    depth = float(cfg["injected_depth"])
    rows = []
    for duration_h in cfg["durations_hours"]:
        duration = float(duration_h) / HOURS_PER_DAY
        lo, hi = t_good.min() + 1.5 * duration, t_good.max() - 1.5 * duration
        if hi <= lo:
            continue
        for _ in range(int(cfg["injections_per_segment"])):
            t0 = float(rng.uniform(lo, hi))
            inside = good & (np.abs(lc.time - t0) < duration / 2)
            if inside.sum() < 0.5 * duration * HOURS_PER_DAY:
                continue
            model = transit_model(lc.time, t0, duration, depth)
            injected_deficit = float(np.mean(1.0 - model[inside]))
            for k in cfg["k_values"]:
                window = window_days(duration, float(k), 0.0, float("inf"))
                base = detrend(lc.time, lc.flux, good, lc.sector, window)
                with_signal = detrend(lc.time, lc.flux * model, good, lc.sector, window)
                recovered = float(np.nanmean(base[inside] - with_signal[inside]))
                rows.append(
                    {
                        "tic_id": float(lc.tic_id),
                        "sector": float(lc.sector[0]),
                        "duration_hours": float(duration_h),
                        "k": float(k),
                        "window_days": window,
                        "retained": recovered / injected_deficit,
                    }
                )
    return rows


def summarise(rows: pd.DataFrame, min_retained: float) -> tuple[pd.DataFrame, dict[str, float]]:
    """Return median retained depth per product, k and duration, and the k chosen per product.

    The chosen k is the smallest whose median retained depth is at least
    ``min_retained`` at every benchmarked duration; NaN when none qualifies.
    """
    summary = (
        rows.groupby(["product", "k", "duration_hours"])["retained"]
        .agg(
            median="median",
            q25=lambda s: s.quantile(0.25),
            q75=lambda s: s.quantile(0.75),
            n="size",
        )
        .reset_index()
    )
    chosen: dict[str, float] = {}
    for product, group in summary.groupby("product"):
        passing = [
            float(str(k))
            for k, g in group.groupby("k")
            if bool((g["median"] >= min_retained).all())
        ]
        chosen[str(product)] = min(passing) if passing else float("nan")
    return summary, chosen


def pass_retention(
    segment: pd.DataFrame, cfg: Mapping[str, Any], rng: np.random.Generator
) -> list[dict[str, float | str]]:
    """Return retained depth per duration for the search pass and the masked pass.

    The search pass uses the configured window for the segment's product,
    clip(k * d, floor, cap). The masked pass detrends with the same window and
    a mask placed as the search grid would place it: the mask centre is off by
    up to half a trial step (step_fraction * d / 2) and the trial duration is
    short of the true one by up to step_factor, both drawn uniformly. The
    masked span is width_factor times that trial duration. Retention is
    measured at the true time and duration, not by the refit around it.

    Parameters
    ----------
    cfg
        The whole ``configs/detrend.toml``, plus ``grid``: the ``[single]``
        table of ``configs/search.toml``.
    """
    lc = _segment_lc(segment.sort_values("time_btjd"))
    good = build_masks(lc, cfg["masks"]).good
    t_good = lc.time[good]
    if t_good.size < 100:  # noqa: PLR2004
        return []
    bench, window_cfg, grid = cfg["benchmark"], cfg["window"], cfg["grid"]
    product = str(lc.product[0])
    k = k_for(product, window_cfg["k"])
    depth = float(bench["injected_depth"])
    width_factor = float(cfg["masked"]["width_factor"])
    rows: list[dict[str, float | str]] = []
    for duration_h in bench["pass_durations_hours"]:
        duration = float(duration_h) / HOURS_PER_DAY
        window = window_days(
            duration, k, float(window_cfg["floor_days"]), float(window_cfg["cap_days"])
        )
        lo, hi = t_good.min() + width_factor * duration, t_good.max() - width_factor * duration
        if hi <= lo:
            continue
        for _ in range(int(bench["injections_per_segment"])):
            t0 = float(rng.uniform(lo, hi))
            inside = good & (np.abs(lc.time - t0) < duration / 2)
            if inside.sum() < 0.5 * duration * HOURS_PER_DAY:
                continue
            model = transit_model(lc.time, t0, duration, depth)
            deficit = float(np.mean(1.0 - model[inside]))
            offset = rng.uniform(-1.0, 1.0) * float(grid["step_fraction"]) * duration / 2
            trial = duration / rng.uniform(1.0, float(grid["step_factor"]))
            exclude = np.abs(lc.time - (t0 + offset)) < 0.5 * width_factor * trial
            for label, mask in (("search", None), ("masked", exclude)):
                base = detrend(lc.time, lc.flux, good, lc.sector, window, exclude=mask)
                signal = detrend(lc.time, lc.flux * model, good, lc.sector, window, exclude=mask)
                rows.append(
                    {
                        "tic_id": float(lc.tic_id),
                        "sector": float(lc.sector[0]),
                        "pass": label,
                        "duration_hours": float(duration_h),
                        "k": k,
                        "window_days": window,
                        "retained": float(np.nanmean(base[inside] - signal[inside])) / deficit,
                    }
                )
    return rows
