"""Search one star: stitch, mask, detrend, then single, periodic and duo search.

``search_star`` is a top-level function so a spawn-based process pool can run
it. The ``variant`` argument runs the same search on null versions of the
light curve for the false-alarm calibration:

- ``inverted``: detrended flux reflected about 1 (2 - f), so true dips become
  bumps (Thompson et al. 2018, Sec. II.3.2);
- ``orbit_shift``: within each orbit the detrended residuals are rolled by a
  seeded random offset, which breaks the timing coherence between orbits.
  Real single dips survive the shift, so this variant is an upper bound for
  single events.
"""

import json
import logging
import time as clock
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from astropy.time import Time

from golge import __version__
from golge.config import config_files, config_hash, configs_dir, load_config
from golge.detrend.biweight import detrend
from golge.detrend.masks import build_masks, orbit_ids
from golge.detrend.window import t14_days, window_days
from golge.search import single
from golge.search.aliases import Alias, enumerate_aliases
from golge.search.duo import DuoPair, duration_err, pair_events
from golge.search.periodic import PeriodicResult, search_season, seasons
from golge.search.stitch import StarLightCurve, load_star
from golge.search.tce import STATISTIC_DEFINITIONS, table, tce_id

_LOG = logging.getLogger(__name__)

VARIANTS = ("observed", "inverted", "orbit_shift")
BTJD_EPOCH_JD = 2457000.0
SECONDS_PER_DAY = 86400.0


def stellar_parameters(row: Mapping[str, Any], fallback: Mapping[str, float]) -> dict[str, Any]:
    """Return radius and mass with one-sigma limits, falling back when missing."""

    def value(name: str, err_name: str, default: float) -> tuple[float, float, float, bool]:
        v, e = row.get(name), row.get(err_name)
        if v is None or not np.isfinite(v) or v <= 0:
            return default, max(0.08, default * 0.7), default * 1.3, True
        err = float(e) if e is not None and np.isfinite(e) and e > 0 else 0.1 * float(v)
        return float(v), max(0.08, float(v) - err), float(v) + err, False

    r, rmin, rmax, r_fb = value("rad", "e_rad", fallback["radius_rsun"])
    m, mmin, mmax, m_fb = value("mass", "e_mass", fallback["mass_msun"])
    return {
        "radius_rsun": r,
        "radius_min_rsun": rmin,
        "radius_max_rsun": rmax,
        "mass_msun": m,
        "mass_min_msun": mmin,
        "mass_max_msun": mmax,
        "fallback_used": r_fb or m_fb,
    }


def sector_spans_btjd(dates: Mapping[str, Any]) -> dict[int, tuple[float, float]]:
    """Return each sector's (start, stop) in BTJD from configs/tess_sectors.toml."""
    spans = {}
    for key, entry in dates["sector"].items():
        start = Time(entry["start"], scale="utc").jd - BTJD_EPOCH_JD
        stop = Time(entry["stop"], scale="utc").jd - BTJD_EPOCH_JD
        spans[int(key)] = (float(start), float(stop))
    return spans


def apply_variant(lc: StarLightCurve, detrended: np.ndarray, variant: str, seed: int) -> np.ndarray:
    """Return the detrended flux for a search variant."""
    if variant == "observed":
        return detrended
    if variant == "inverted":
        return 2.0 - detrended
    if variant == "orbit_shift":
        rng = np.random.default_rng(seed)
        out = detrended.copy()
        orbit = orbit_ids(lc.time, 0.5)
        for index in np.unique(orbit):
            idx = np.flatnonzero((orbit == index) & np.isfinite(detrended))
            if idx.size > 1:
                out[idx] = np.roll(detrended[idx], int(rng.integers(1, idx.size)))
        return out
    msg = f"unknown search variant {variant!r}"
    raise ValueError(msg)


def _alias_rows(aliases: Sequence[Alias]) -> list[dict[str, Any]]:
    return [
        {
            "n": a.n,
            "period_days": a.period_days,
            "pruned": a.pruned,
            "n_constrained_epochs": a.n_constrained,
            "n_unconstrained_epochs": a.n_unconstrained,
            "duration_likelihood": a.duration_likelihood,
            "geometric_prior": a.geometric_prior,
            "weight": a.weight,
        }
        for a in aliases
    ]


def _single_row(
    event: single.SingleEvent, base: Mapping[str, Any], cfg: Mapping[str, Any]
) -> dict[str, Any]:
    return {
        **base,
        "tce_id": tce_id(
            base["tic_id"], "single", base["variant"], event.t0_btjd, event.duration_days
        ),
        "kind": "single",
        "t0_btjd": event.t0_btjd,
        "t0_err_days": event.duration_days * float(cfg["step_fraction"]) / 2,
        "duration_days": event.duration_days,
        "duration_err_days": duration_err(event, float(cfg["step_factor"])),
        "depth": event.depth,
        "depth_err": event.depth_err,
        "snr": event.snr,
        "statistic_definitions": STATISTIC_DEFINITIONS["single"],
        "products": [event.product],
        "sectors": [event.sector],
    }


def _duo_row(pair: DuoPair, aliases: Sequence[Alias], base: Mapping[str, Any]) -> dict[str, Any]:
    first, second = pair.first, pair.second
    return {
        **base,
        "tce_id": tce_id(base["tic_id"], "duo", base["variant"], first.t0_btjd, second.t0_btjd),
        "kind": "duo",
        "t0_btjd": first.t0_btjd,
        "t0_2_btjd": second.t0_btjd,
        "duration_days": 0.5 * (first.duration_days + second.duration_days),
        "depth": 0.5 * (first.depth + second.depth),
        "depth_err": 0.5 * float(np.hypot(first.depth_err, second.depth_err)),
        "snr": float(np.hypot(first.snr, second.snr)),
        "statistic_definitions": STATISTIC_DEFINITIONS["duo"],
        "depth_z": pair.depth_z,
        "duration_z": pair.duration_z,
        "cross_product": pair.cross_product,
        "aliases": _alias_rows(aliases),
        "n_aliases_surviving": sum(not a.pruned for a in aliases),
        "products": sorted({first.product, second.product}),
        "sectors": [first.sector, second.sector],
    }


def _periodic_row(result: PeriodicResult, base: Mapping[str, Any]) -> dict[str, Any]:
    return {
        **base,
        "tce_id": tce_id(
            base["tic_id"], "periodic", base["variant"], result.t0_btjd, result.period_days
        ),
        "kind": "periodic",
        "t0_btjd": result.t0_btjd,
        "period_days": result.period_days,
        "period_err_days": result.period_err_days,
        "duration_days": result.duration_days,
        "depth": result.depth,
        "depth_err": result.depth_err,
        "snr": result.snr,
        "sde": result.sde,
        "statistic_definitions": STATISTIC_DEFINITIONS["periodic"],
        "transit_count": result.distinct_transit_count,
        "sectors": list(result.season),
    }


def _base(lc: StarLightCurve, variant: str, digest: str) -> dict[str, Any]:
    p2p = float(np.mean(lc.flux_err_method == "p2p_mad")) if lc.flux_err_method.size else 0.0
    return {
        "tic_id": lc.tic_id,
        "variant": variant,
        "synthetic": lc.synthetic,
        "config_hash": digest,
        "golge_version": __version__,
        "products": sorted(set(lc.product_by_sector().values())),
        "sectors": lc.sectors(),
        "photometry_methods": sorted(set(lc.photometry.values())),
        "flux_err_p2p_fraction": p2p,
    }


def _window(stellar: Mapping[str, Any], cfg: Mapping[str, Any]) -> tuple[float, float]:
    t14_max = t14_days(
        float(cfg["p_max_days"]),
        stellar["radius_rsun"],
        stellar["mass_msun"],
        float(cfg["rp_rs_max"]),
    ) * float(cfg["eccentricity_margin"])
    limits = float(cfg["floor_days"]), float(cfg["cap_days"])
    return t14_max, window_days(t14_max, float(cfg["k"]), *limits)


def _duos(
    lc: StarLightCurve,
    flux: np.ndarray,
    pairs: Sequence[DuoPair],
    job: Mapping[str, Any],
    context: Mapping[str, Any],
) -> list[dict[str, Any]]:
    spans = context["spans"]
    lc_sectors = set(lc.sectors())
    unconstrained = [
        spans[s] for s in job["observed_sectors"] if s not in lc_sectors and s in spans
    ]
    coverage = {"time": lc.time, "flux": flux, "cadence_days": lc.cadence_s / SECONDS_PER_DAY}
    step = float(context["search_cfg"]["single"]["step_factor"])
    rows = []
    for pair in pairs:
        events = (
            {**asdict(pair.first), "duration_err_days": duration_err(pair.first, step)},
            {**asdict(pair.second), "duration_err_days": duration_err(pair.second, step)},
        )
        aliases = enumerate_aliases(
            events, coverage, unconstrained, context["stellar"], context["search_cfg"]["aliases"]
        )
        rows.append(_duo_row(pair, aliases, context["base"]))
    return rows


def search_star(job: Mapping[str, Any]) -> dict[str, Any]:
    """Search one star in one variant and write its outputs.

    Parameters
    ----------
    job
        ``tic_id``, ``lightcurve_dir``, ``out_dir``, ``variant``, ``stellar``
        (TIC row), ``observed_sectors`` and ``seed``.

    Returns
    -------
    dict
        Summary with counts, timings and the configuration hash.
    """
    started = clock.perf_counter()
    detrend_cfg, search_cfg = load_config("detrend"), load_config("search")
    digest = config_hash(config_files(configs_dir()))
    variant = str(job["variant"])
    out_dir = Path(job["out_dir"])
    out_dir.mkdir(parents=True, exist_ok=True)

    lc = load_star(
        Path(job["lightcurve_dir"]), int(job["tic_id"]), search_cfg["stitch"]["priority"]
    )
    stellar = stellar_parameters(job["stellar"], detrend_cfg["fallback"])
    t14_max, window = _window(stellar, detrend_cfg["window"])
    masks = build_masks(lc, detrend_cfg["masks"])
    flux = apply_variant(
        lc, detrend(lc.time, lc.flux, masks.good, lc.sector, window), variant, int(job["seed"])
    )
    t_detrended = clock.perf_counter()

    events = single.search(
        lc, flux, single.duration_grid(search_cfg["single"], t14_max), search_cfg["single"]
    )
    t_single = clock.perf_counter()

    spans = sector_spans_btjd(load_config("tess_sectors"))
    season_list = seasons(
        {s: spans[s][0] for s in lc.sectors() if s in spans},
        float(search_cfg["stitch"]["season_gap_days"]),
    )
    periodic = [
        r
        for group in season_list
        if (
            r := search_season(
                lc.time[np.isin(lc.sector, group)],
                flux[np.isin(lc.sector, group)],
                group,
                stellar,
                search_cfg["periodic"],
            )
        )
        is not None
    ]
    t_periodic = clock.perf_counter()

    detections = [e for e in events if e.snr >= float(search_cfg["single"]["snr_threshold"])]
    season_of = {s: i for i, group in enumerate(season_list) for s in group}
    pairs = pair_events(detections, season_of, search_cfg["single"], search_cfg["duo"])
    base = _base(lc, variant, digest)
    context = {"spans": spans, "search_cfg": search_cfg, "stellar": stellar, "base": base}
    sde_threshold = float(search_cfg["periodic"]["sde_threshold"])
    rows = [_single_row(e, base, search_cfg["single"]) for e in detections]
    rows += _duos(lc, flux, pairs, job, context)
    rows += [_periodic_row(r, base) for r in periodic if r.sde >= sde_threshold]

    stem = f"tic{lc.tic_id}"
    pq.write_table(table(rows), out_dir / f"{stem}_tces.parquet")
    pd.DataFrame([asdict(e) for e in events]).to_parquet(
        out_dir / f"{stem}_events.parquet", index=False
    )
    periodic_frame = pd.DataFrame([{**asdict(r), "season": list(r.season)} for r in periodic])
    periodic_frame.to_parquet(out_dir / f"{stem}_periodic.parquet", index=False)
    finished = clock.perf_counter()
    summary = {
        "tic_id": lc.tic_id,
        "variant": variant,
        "config_hash": digest,
        "t14_max_days": t14_max,
        "window_days": window,
        "stellar_fallback": stellar["fallback_used"],
        "masks_removed": masks.removed,
        "n_events_recorded": len(events),
        "n_single": len(detections),
        "n_duo": len(pairs),
        "n_periodic": sum(r.sde >= sde_threshold for r in periodic),
        "seconds": {
            "detrend": t_detrended - started,
            "single": t_single - t_detrended,
            "periodic": t_periodic - t_single,
            "duo_aliases_write": finished - t_periodic,
            "total": finished - started,
        },
    }
    (out_dir / f"{stem}_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary
