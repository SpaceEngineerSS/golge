"""Calibration check of the masked-pass mid-time uncertainty (P3.0d, before the gate).

Alias pruning (``golge.search.aliases``) places its windows with the
``t0_err_days`` of the two events, so an underestimated uncertainty prunes
true periods. This module measures it on labelled-synthetic transits in real
pilot light curves (``configs/search.toml [t0_calibration]``):

1. One sector of a pilot star is taken as it is stitched, and a batman
   transit (quadratic limb darkening, impact parameter b) is multiplied into
   its raw flux before cleaning and cotrending.
2. The sector goes through the search's own code: ``prepare_light_curve``,
   ``search_pass``, ``single.search`` and ``masked_pass``.
3. For a recovered event (a masked-pass detection at or above the detection
   floor, near the injected time), two z values are recorded:
   - ``z_used`` = (t0_btjd - t0_true) / t0_err_days, the mid-time and
     uncertainty alias pruning uses (grid mid-time, floored fit error);
   - ``z_fit`` = (t0_fit - t0_true) / t0_err_fit, the trapezoid fit's own
     mid-time and unfloored error.
4. The fit is restarted from perturbed starting points to see whether it
   converges to a different solution.

Every row carries ``synthetic=True``.
"""

import json
import math
import time as clock
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any

import batman
import numpy as np
import pandas as pd

from golge.config import load_config
from golge.detrend.window import windows_by_duration
from golge.search import single
from golge.search.noise import robust_sigma
from golge.search.pipeline import (
    _t14_max,
    masked_pass,
    masked_sector,
    prepare_light_curve,
    search_pass,
    stellar_parameters,
)
from golge.search.stitch import StarLightCurve, load_star

HOURS_PER_DAY = 24.0
SECONDS_PER_DAY = 86400.0
PERIOD_DAYS = 1000.0  # one transit per sector; the period only sets a/R* here
LIMB_DARKENING = (0.4, 0.2)  # as the window benchmark (golge.detrend.benchmark)


def transit_model(
    time: np.ndarray, t0: float, duration_days: float, depth: float, b: float
) -> np.ndarray:
    """Return a limb-darkened transit of total duration T14 and impact parameter b.

    With k = sqrt(depth) and P >> T14, T14 ~ (P / (pi a)) sqrt((1 + k)^2 - b^2)
    (Winn 2010, eq. 14, small-angle form), which gives a/R*; then
    cos i = b / a.
    """
    params = batman.TransitParams()
    params.t0 = t0
    params.per = PERIOD_DAYS
    params.rp = float(np.sqrt(depth))
    chord = math.sqrt(max((1 + params.rp) ** 2 - b**2, 1e-12))
    params.a = PERIOD_DAYS * chord / (math.pi * duration_days)
    params.inc = math.degrees(math.acos(min(b / params.a, 1.0)))
    params.ecc = 0.0
    params.w = 90.0
    params.u = list(LIMB_DARKENING)
    params.limb_dark = "quadratic"
    return np.asarray(batman.TransitModel(params, time).light_curve(params))


def sector_curve(lc: StarLightCurve, sector: int) -> StarLightCurve:
    """Return the cadences of one sector."""
    keep = lc.sector == sector
    return replace(
        lc,
        time=lc.time[keep],
        flux=lc.flux[keep],
        flux_err=lc.flux_err[keep],
        quality=lc.quality[keep],
        flux_err_method=lc.flux_err_method[keep],
        sector=lc.sector[keep],
        product=lc.product[keep],
        cadence_s=lc.cadence_s[keep],
    )


def _log_uniform(rng: np.random.Generator, bounds: list[float]) -> float:
    return float(np.exp(rng.uniform(np.log(bounds[0]), np.log(bounds[1]))))


def perturbed_starts(
    guess: tuple[float, float, float], step_fraction: float, step_factor: float, depths: list[float]
) -> list[tuple[float, float, float]]:
    """Return the perturbed (t0, duration, depth) starts, one parameter at a time."""
    t0, duration, depth = guess
    half_step = 0.5 * step_fraction * duration
    return [
        (t0 - half_step, duration, depth),
        (t0 + half_step, duration, depth),
        (t0, duration * step_factor, depth),
        (t0, duration / step_factor, depth),
        *((t0, duration, depth * f) for f in depths),
    ]


def _fit_row(
    sector_data: tuple[np.ndarray, np.ndarray, float],
    measured: single.SingleEvent,
    cfg: Mapping[str, Any],
) -> dict[str, Any]:
    """Repeat refine's trapezoid fit, check it, and restart it from perturbed points."""
    time, flux, _ = sector_data
    single_cfg, cal = cfg["single"], cfg["t0_calibration"]
    finite = np.isfinite(flux)
    t, residual = time[finite], flux[finite] - 1.0
    guess = (measured.t0_btjd, measured.duration_days, measured.depth)
    noise = (measured.sigma_w, measured.sigma_r)
    t0_fit, err_fit = single.fit_t0(t, residual, guess, noise)
    floor = 0.5 * float(single_cfg["step_fraction"]) * measured.duration_days
    expected = max(err_fit, floor) if np.isfinite(err_fit) else floor
    if expected != measured.t0_err_days:
        msg = f"refit {expected} != masked pass t0_err {measured.t0_err_days}; code drifted"
        raise RuntimeError(msg)
    starts = perturbed_starts(
        guess,
        float(single_cfg["step_fraction"]),
        float(single_cfg["step_factor"]),
        [float(f) for f in cal["depth_factors"]],
    )
    different = 0
    for start in starts:
        t0_p, err_p = single.fit_t0(t, residual, start, noise)
        if not (np.isfinite(err_fit) and err_fit > 0):
            different += int(np.isfinite(err_p))
            continue
        if not np.isfinite(err_p) or (
            abs(t0_p - t0_fit) > float(cal["different_t0_sigma"]) * err_fit
            or abs(err_p / err_fit - 1.0) > float(cal["different_err"])
        ):
            different += 1
    return {
        "t0_fit_btjd": t0_fit,
        "t0_err_fit_days": err_fit,
        "t0_err_floor_days": floor,
        "floor_hit": bool(measured.t0_err_days == floor),
        "n_starts": len(starts),
        "n_different": different,
    }


def _inject_one(
    lc: StarLightCurve,
    job: Mapping[str, Any],
    durations: list[float],
    draw: dict[str, Any],
    cfgs: tuple[Mapping[str, Any], Mapping[str, Any]],
) -> dict[str, Any]:
    """Inject one transit, search the sector, and measure the event."""
    search_cfg, detrend_cfg = cfgs
    cal = search_cfg["t0_calibration"]
    t0, d = draw["t0_true_btjd"], draw["duration_hours"] / HOURS_PER_DAY
    injected = lc.with_flux(
        lc.flux * transit_model(lc.time, t0, d, draw["depth"], draw["b"]), synthetic=True
    )
    prepared, masks, cotrend_context = prepare_light_curve(injected, job, detrend_cfg)
    windows = windows_by_duration(durations, prepared.product_by_sector(), detrend_cfg["window"])
    raw = search_pass(prepared, masks.good, windows)
    events = single.search(prepared, raw, durations, windows, search_cfg["single"])
    floor_snr = float(search_cfg["single"]["detection_floor_snr"])
    reach = float(cal["match_durations"]) * d
    near = [e for e in events if e.snr >= floor_snr and abs(e.t0_btjd - t0) < reach]
    row: dict[str, Any] = {**draw, "recovered": False, "synthetic": True}
    if not near:
        return row
    event = max(near, key=lambda e: e.snr)
    index = durations.index(event.duration_days)
    context = {
        "search_cfg": search_cfg,
        "masked_cfg": detrend_cfg["masked"],
        "durations": durations,
        **cotrend_context,
    }
    flats = (raw[index], raw[index])
    measured = masked_pass(prepared, masks.good, flats, event, context)
    if measured is None or measured.snr < floor_snr or abs(measured.t0_btjd - t0) >= reach:
        return row
    fit = _fit_row(masked_sector(prepared, masks.good, flats, event, context), measured, search_cfg)
    row.update(
        {
            "recovered": True,
            "snr": measured.snr,
            "duration_fit_days": measured.duration_days,
            "t0_btjd": measured.t0_btjd,
            "t0_err_days": measured.t0_err_days,
            "z_used": (measured.t0_btjd - t0) / measured.t0_err_days,
            "z_fit": (fit["t0_fit_btjd"] - t0) / fit["t0_err_fit_days"]
            if np.isfinite(fit["t0_err_fit_days"]) and fit["t0_err_fit_days"] > 0
            else float("nan"),
            **fit,
        }
    )
    return row


def _draw(
    lc: StarLightCurve, rng: np.random.Generator, cal: Mapping[str, Any]
) -> dict[str, Any] | None:
    """Draw one injection in a sector of ``lc``, or None if the sector is too short."""
    sector = int(rng.choice(lc.sectors()))
    part = sector_curve(lc, sector)
    duration_h = _log_uniform(rng, [float(x) for x in cal["duration_hours"]])
    b = float(rng.uniform(0.0, float(cal["b_max"])))
    snr = _log_uniform(rng, [float(x) for x in cal["target_snr"]])
    d = duration_h / HOURS_PER_DAY
    finite = np.isfinite(part.flux)
    t = part.time[finite]
    margin = float(cal["edge_margin_durations"]) * d
    if t.size < 100 or t.max() - t.min() <= 2 * margin:  # noqa: PLR2004
        return None
    t0 = float(rng.uniform(t.min() + margin, t.max() - margin))
    cadence_s = float(np.median(part.cadence_s))
    sigma = robust_sigma(np.diff(part.flux[finite])) / math.sqrt(2.0)
    n_in = max(d / (cadence_s / SECONDS_PER_DAY), 1.0)
    return {
        "sector": float(sector),
        "product": str(part.product[0]),
        "cadence_s": cadence_s,
        "duration_hours": duration_h,
        "b": b,
        "target_snr": snr,
        "depth": float(min(snr * sigma / math.sqrt(n_in), 0.5)),
        "t0_true_btjd": t0,
    }


def measure_star(job: Mapping[str, Any]) -> dict[str, Any]:
    """Run every injection of one star and write ``tic<id>_t0cal.parquet`` (synthetic)."""
    started = clock.perf_counter()
    search_cfg, detrend_cfg = load_config("search"), load_config("detrend")
    cal = search_cfg["t0_calibration"]
    tic = int(job["tic_id"])
    lc = load_star(Path(job["lightcurve_dir"]), tic, search_cfg["stitch"]["priority"])
    stellar = stellar_parameters(job["stellar"], detrend_cfg["fallback"])
    durations = single.duration_grid(search_cfg["single"], _t14_max(stellar, detrend_cfg["window"]))
    rng = np.random.default_rng(int(cal["seed"]) + tic)
    rows = []
    for i in range(int(cal["injections_per_star"])):
        draw = _draw(lc, rng, cal)
        if draw is None:
            continue
        part = sector_curve(lc, int(draw["sector"]))
        row = _inject_one(part, job, durations, draw, (search_cfg, detrend_cfg))
        rows.append({"tic_id": tic, "injection": i, **row})
    out_dir = Path(job["out_dir"])
    out_dir.mkdir(parents=True, exist_ok=True)
    table = pd.DataFrame(rows).assign(synthetic=True, config_hash=str(job["config_hash"]))
    table.to_parquet(out_dir / f"tic{tic}_t0cal.parquet", index=False)
    summary = {
        "tic_id": tic,
        "config_hash": job["config_hash"],
        "run_id": job.get("run_id"),
        "synthetic": True,
        "injections": len(rows),
        "recovered": int(table["recovered"].sum()) if len(table) else 0,
        "seconds": clock.perf_counter() - started,
    }
    (out_dir / f"tic{tic}_t0cal_summary.json").write_text(
        json.dumps(summary, indent=2), encoding="utf-8"
    )
    return summary
