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
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from astropy.time import Time

from golge import __version__
from golge.config import load_config, search_config_hash
from golge.detrend.biweight import detrend
from golge.detrend.masks import build_masks, orbit_numbers
from golge.detrend.window import k_for, t14_days, window_days, windows_by_duration
from golge.search import single, t0_inflation
from golge.search.aliases import Alias, enumerate_aliases
from golge.search.duo import DuoPair, duration_err, pair_events
from golge.search.periodic import PeriodicResult, search_season, seasons
from golge.search.stitch import StarLightCurve, load_star
from golge.search.tce import STATISTIC_DEFINITIONS, table, tce_id
from golge.vetting.background import excursion_cadences, flag_rows

_LOG = logging.getLogger(__name__)

VARIANTS = ("observed", "inverted", "orbit_shift")
BTJD_EPOCH_JD = 2457000.0
SECONDS_PER_DAY = 86400.0


@dataclass(frozen=True, slots=True)
class Detection:
    """A single event at or above threshold: its search-pass and masked-pass values."""

    search: single.SingleEvent
    masked: single.SingleEvent | None
    # The masked pass's (duration, depth, depth error, SNR) at each trial
    # duration (golge.search.single.duration_trials), for the duo depth test.
    trials: tuple[tuple[float, float, float, float], ...] = ()

    @property
    def best(self) -> single.SingleEvent:
        """Return the masked-pass event when there is one, else the search-pass event."""
        return self.masked if self.masked is not None else self.search


def trials_json(trials: Sequence[Sequence[float]]) -> str:
    """Return a detection's per-duration boxes as the JSON text stored with it."""
    return json.dumps([[float(x) for x in trial] for trial in trials])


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
        gap = float(load_config("detrend")["masks"]["orbit_gap_days"])
        orbit = orbit_numbers(lc.time, lc.sector, lc.orbit_id, gap)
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
            "n_partial_epochs": a.n_partial,
            "duration_likelihood": a.duration_likelihood,
            "geometric_prior": a.geometric_prior,
            "weight": a.weight,
        }
        for a in aliases
    ]


def _measurement(
    event: single.SingleEvent, index: int, label: str, width_days: float | None
) -> dict[str, Any]:
    return {
        "event": index,
        "pass": label,
        "t0_btjd": event.t0_btjd,
        "duration_days": event.duration_days,
        "depth": event.depth,
        "depth_err": event.depth_err,
        "snr": event.snr,
        "window_days": event.window_days,
        "mask_width_days": width_days,
        "sector": event.sector,
        "product": event.product,
    }


def _measurements(detections: Sequence[Detection], width_factor: float) -> list[dict[str, Any]]:
    rows = []
    for index, detection in enumerate(detections, start=1):
        rows.append(_measurement(detection.search, index, "search", None))
        if detection.masked is not None:
            width = width_factor * detection.search.duration_days
            rows.append(_measurement(detection.masked, index, "masked", width))
    return rows


def _single_row(
    detection: Detection,
    base: Mapping[str, Any],
    cfg: Mapping[str, Any],
    widths: tuple[float, float],
) -> dict[str, Any]:
    """Return a single TCE row; ``widths`` is (mask width factor, t0_err inflation)."""
    width_factor, inflation = widths
    found, masked = detection.search, detection.masked
    best = masked if masked is not None else found
    return {
        **base,
        "tce_id": tce_id(
            base["tic_id"], "single", base["variant"], found.t0_btjd, found.duration_days
        ),
        "kind": "single",
        "t0_btjd": best.t0_btjd,
        "t0_err_days": inflation
        * (
            best.t0_err_days
            if np.isfinite(best.t0_err_days)
            else best.duration_days * float(cfg["step_fraction"]) / 2
        ),
        "duration_days": best.duration_days,
        "duration_err_days": duration_err(best, float(cfg["step_factor"])),
        "depth": best.depth,
        "depth_err": best.depth_err,
        "snr": found.snr,
        "measurement_pass": "masked" if masked is not None else "search",
        "search_t0_btjd": found.t0_btjd,
        "search_duration_days": found.duration_days,
        "search_depth": found.depth,
        "search_depth_err": found.depth_err,
        "search_snr": found.snr,
        "search_window_days": found.window_days,
        "masked_t0_btjd": None if masked is None else masked.t0_btjd,
        "masked_duration_days": None if masked is None else masked.duration_days,
        "masked_depth": None if masked is None else masked.depth,
        "masked_depth_err": None if masked is None else masked.depth_err,
        "masked_snr": None if masked is None else masked.snr,
        "masked_width_days": width_factor * found.duration_days,
        "event_measurements": _measurements([detection], width_factor),
        "statistic_definitions": STATISTIC_DEFINITIONS["single"],
        "products": [found.product],
        "sectors": [found.sector],
    }


def _duo_row(
    pair: DuoPair,
    aliases: Sequence[Alias],
    detections: tuple[Detection, Detection],
    base: Mapping[str, Any],
    width_factor: float,
) -> dict[str, Any]:
    first, second = pair.first, pair.second
    found = (detections[0].search, detections[1].search)
    return {
        **base,
        "tce_id": tce_id(
            base["tic_id"], "duo", base["variant"], found[0].t0_btjd, found[1].t0_btjd
        ),
        "kind": "duo",
        "t0_btjd": first.t0_btjd,
        "t0_2_btjd": second.t0_btjd,
        "duration_days": 0.5 * (first.duration_days + second.duration_days),
        "depth": 0.5 * (first.depth + second.depth),
        "depth_err": 0.5 * float(np.hypot(first.depth_err, second.depth_err)),
        "snr": float(np.hypot(found[0].snr, found[1].snr)),
        "measurement_pass": "masked",
        "search_depth": 0.5 * (found[0].depth + found[1].depth),
        "search_snr": float(np.hypot(found[0].snr, found[1].snr)),
        "masked_snr": float(np.hypot(first.snr, second.snr)),
        "event_measurements": _measurements(detections, width_factor),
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


def _base(
    lc: StarLightCurve, variant: str, digest: str, run_id: str | None = None
) -> dict[str, Any]:
    p2p = float(np.mean(lc.flux_err_method == "p2p_mad")) if lc.flux_err_method.size else 0.0
    return {
        "tic_id": lc.tic_id,
        "variant": variant,
        "synthetic": lc.synthetic,
        "config_hash": digest,
        "run_id": run_id,
        "golge_version": __version__,
        "products": sorted(set(lc.product_by_sector().values())),
        "sectors": lc.sectors(),
        "photometry_methods": sorted(set(lc.photometry.values())),
        "flux_err_p2p_fraction": p2p,
    }


def _removed_by_product(lc: StarLightCurve, good: np.ndarray) -> dict[str, float]:
    return {
        str(product): float(np.mean(~good[lc.product == product]))
        for product in np.unique(lc.product)
    }


def _t14_max(stellar: Mapping[str, Any], cfg: Mapping[str, Any]) -> float:
    return t14_days(
        float(cfg["p_max_days"]),
        stellar["radius_rsun"],
        stellar["mass_msun"],
        float(cfg["rp_rs_max"]),
    ) * float(cfg["eccentricity_margin"])


def star_windows(lc: StarLightCurve, t14_max: float, cfg: Mapping[str, Any]) -> dict[int, float]:
    """Return the per-sector window for periodic search: clip(k * T14_max, floor, cap)."""
    limits = float(cfg["floor_days"]), float(cfg["cap_days"])
    return {
        sector: window_days(t14_max, k_for(product, cfg["k"]), *limits)
        for sector, product in lc.product_by_sector().items()
    }


def search_pass(
    lc: StarLightCurve, good: np.ndarray, windows: Mapping[int, Sequence[float]]
) -> list[np.ndarray]:
    """Return the detrended flux for each trial duration, reusing equal windows."""
    n_durations = len(next(iter(windows.values()))) if windows else 0
    cache: dict[tuple[int, float], np.ndarray] = {}
    out = []
    for index in range(n_durations):
        flux = np.full(lc.flux.shape, np.nan)
        for sector, values in windows.items():
            members = lc.sector == sector
            key = (sector, float(values[index]))
            if key not in cache:
                cache[key] = detrend(
                    lc.time[members], lc.flux[members], good[members], lc.sector[members], key[1]
                )
            flux[members] = cache[key]
        out.append(flux)
    return out


def local_masked_flux(
    segment: tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray],
    search_flux: np.ndarray,
    mask: tuple[float, float],
    window: float,
) -> np.ndarray:
    """Return the masked detrend of one sector, computed only where it differs.

    The biweight trend at a cadence depends only on cadences within half a
    window of it (wotan time-windowed sliders, edge_cutoff 0). With the event
    excluded over t0 +/- half_width, the trend therefore changes only within
    half_width + window / 2 of t0; there it is computed from a slice reaching
    half a window further, and the search-pass flux, detrended with the same
    window and cadences, is kept elsewhere. For unaltered flux this equals
    detrending the whole sector with the exclusion.

    Parameters
    ----------
    segment
        Time, flux, cadences to use and sector of the sector's cadences.
    search_flux
        The same cadences detrended with ``window`` and no exclusion.
    mask
        Event centre and half-width of the excluded span.
    window
        Biweight window in days.
    """
    time, flux, ok, sector = segment
    t0, half_width = mask
    affected = np.abs(time - t0) <= half_width + window / 2
    piece = np.abs(time - t0) <= half_width + window
    out = search_flux.copy()
    if not piece.any():
        return out
    local = detrend(
        time[piece],
        flux[piece],
        ok[piece],
        sector[piece],
        window,
        exclude=np.abs(time[piece] - t0) < half_width,
    )
    out[affected] = local[affected[piece]]
    return out


def masked_pass(
    lc: StarLightCurve,
    good: np.ndarray,
    variant_flat: tuple[np.ndarray, np.ndarray],
    event: single.SingleEvent,
    context: Mapping[str, Any],
) -> single.SingleEvent | None:
    """Re-detrend around the event with the event excluded and measure it again.

    The masked flux is ``masked_sector``; the measurement is ``single.refine``.
    """
    return masked_detection(lc, good, variant_flat, event, context).masked


def masked_detection(
    lc: StarLightCurve,
    good: np.ndarray,
    variant_flat: tuple[np.ndarray, np.ndarray],
    event: single.SingleEvent,
    context: Mapping[str, Any],
) -> Detection:
    """Return the event's detection: its masked-pass measurement and per-duration boxes."""
    sector_data = masked_sector(lc, good, variant_flat, event, context)
    cfg = (context["search_cfg"]["single"], context["masked_cfg"])
    found = single.refine(sector_data, event, context["durations"], cfg)
    if found is None:
        return Detection(event, None)
    trials = single.duration_trials(sector_data, event, context["durations"], cfg)
    masked = replace(
        event,
        t0_btjd=found["t0_btjd"],
        duration_days=found["duration_days"],
        depth=found["depth"],
        depth_err=found["depth_err"],
        snr=found["snr"],
        coverage=found["coverage"],
        n_points=int(found["n_points"]),
        sigma_w=found["sigma_w"],
        sigma_r=found["sigma_r"],
        t0_err_days=found["t0_err_days"],
    )
    return Detection(event, masked, trials)


def masked_sector(
    lc: StarLightCurve,
    good: np.ndarray,
    variant_flat: tuple[np.ndarray, np.ndarray],
    event: single.SingleEvent,
    context: Mapping[str, Any],
) -> tuple[np.ndarray, np.ndarray, float]:
    """Return (time, masked-pass flux, cadence in days) of the event's sector.

    ``variant_flat`` holds the search-pass flux at the event's duration before
    and after the variant transform. The variant residuals are put back on the
    search-pass trend, so the same masked detrend applies to the observed and
    the null variants; for ``observed`` this is the original flux. The masked
    detrend is computed locally (``local_masked_flux``); elsewhere in the
    sector the search-pass flux is kept.
    """
    raw_flat, flat = variant_flat
    members = lc.sector == event.sector
    with np.errstate(invalid="ignore", divide="ignore"):
        pseudo = flat[members] * lc.flux[members] / raw_flat[members]
    half_width = 0.5 * float(context["masked_cfg"]["width_factor"]) * event.duration_days
    if int(event.sector) in context.get("cotrended", []):
        # Redo the cotrend fit with the event excluded, as the masked detrend does.
        from golge.cotrend.apply import cotrend_sector  # noqa: PLC0415

        key = (int(event.sector), *context["placements"][int(event.sector)])
        raw = np.asarray(context["raw_flux"])[members]
        masked_flux, _ = cotrend_sector(
            raw,
            lc.time[members],
            good[members],
            context["bases"][key],
            exclude=np.abs(lc.time[members] - event.t0_btjd) < half_width,
        )
        with np.errstate(invalid="ignore", divide="ignore"):
            pseudo = pseudo * masked_flux / lc.flux[members]
    time = lc.time[members]
    ok = good[members] & np.isfinite(pseudo)
    flux = local_masked_flux(
        (time, pseudo, ok, lc.sector[members]),
        flat[members],
        (event.t0_btjd, half_width),
        event.window_days,
    )
    cadence_days = float(np.median(lc.cadence_s[members])) / SECONDS_PER_DAY
    return time, flux, cadence_days


def scale_keys(lc: StarLightCurve, from_sector: int) -> np.ndarray:
    """Return each cadence's depth-scale key: its product, "QLP S94+" for QLP from ``from_sector``.

    QLP moved to TGLC-based photometry at Sector 94 (configs/products.toml
    [qlp] tglc_photometry_from_sector); its depths differ from earlier QLP
    (``configs/search.toml [aliases] product_depth_scale``).
    """
    keys = np.asarray(lc.product, dtype=object).astype(str)
    late = (keys == "QLP") & (lc.sector >= from_sector)
    keys = keys.astype(object)
    keys[late] = "QLP S94+"
    return keys


def _scale_key(product: str, sector: int, from_sector: int) -> str:
    return "QLP S94+" if product == "QLP" and int(sector) >= from_sector else product


def own_product_coverage(
    job: Mapping[str, Any], product: str, index: int, context: Mapping[str, Any]
) -> dict[str, np.ndarray] | None:
    """Return the duo events' own product's light curve at one trial duration, or None.

    The star's light curve stitched with ``product`` first, kept where it is
    that product, then put through the search's steps: the job's injections,
    cleaning and cotrending, the search-pass detrend at the duration, and the
    variant. None when it would add no sector the stitched curve lacks.
    """
    cache: dict[tuple[str, int], dict[str, np.ndarray] | None] = context["own_cache"]
    if (product, index) in cache:
        return cache[(product, index)]
    detrend_cfg, search_cfg = context["detrend_cfg"], context["search_cfg"]
    priority = [product, *[p for p in search_cfg["stitch"]["priority"] if p != product]]
    alt = load_star(Path(job["lightcurve_dir"]), int(job["tic_id"]), priority)
    if job.get("injections"):
        from golge.validation.injection import apply_job_injections  # noqa: PLC0415

        alt = apply_job_injections(alt, job)
    stitched = context["product_by_sector"]
    extra_sectors = {
        s for s, p in alt.product_by_sector().items() if p == product and stitched.get(s) != product
    }
    result = None
    if extra_sectors:
        alt, masks, _ = prepare_light_curve(alt, job, detrend_cfg)
        windows = windows_by_duration(
            context["durations"], alt.product_by_sector(), detrend_cfg["window"]
        )
        flat = search_pass(alt, masks.good, windows)[index]
        flux = apply_variant(alt, flat, context["variant"], context["seed"])
        keep = np.asarray(alt.product, dtype=object).astype(str) == product
        result = {
            "time": alt.time[keep],
            "flux": flux[keep],
            "cadence_days": alt.cadence_s[keep] / SECONDS_PER_DAY,
        }
    cache[(product, index)] = result
    return result


def _duos(
    lc: StarLightCurve,
    detections: Sequence[Detection],
    job: Mapping[str, Any],
    context: Mapping[str, Any],
) -> list[dict[str, Any]]:
    """Pair masked-pass events across seasons and enumerate their aliases.

    Depth and duration consistency use the masked-pass values. Alias pruning
    compares the search-pass event depth with search-pass flux at the
    predicted epochs, so both sides carry the same detrending loss.
    """
    search_cfg = context["search_cfg"]
    by_masked = {d.masked: d for d in detections if d.masked is not None}
    pairs = pair_events(
        list(by_masked),
        context["season_of"],
        search_cfg["single"],
        search_cfg["duo"],
        int(context["qlp_tglc_from_sector"]),
        trials={masked: d.trials for masked, d in by_masked.items() if d.trials},
    )
    spans = context["spans"]
    lc_sectors = set(lc.sectors())
    unconstrained = [
        spans[s] for s in job["observed_sectors"] if s not in lc_sectors and s in spans
    ]
    step = float(search_cfg["single"]["step_factor"])
    durations = np.asarray(context["durations"])
    rows = []
    for pair in pairs:
        found = (by_masked[pair.first], by_masked[pair.second])
        mean_duration = 0.5 * (found[0].search.duration_days + found[1].search.duration_days)
        index = int(np.argmin(np.abs(durations - mean_duration)))
        # Cross-product epochs (configs/search.toml [aliases]): cadence and
        # event depth-scale keys, and the events' own product where shared.
        from_sector = int(context["qlp_tglc_from_sector"])
        coverage: dict[str, Any] = {
            "time": lc.time,
            "flux": context["flux_by_duration"][index],
            "cadence_days": lc.cadence_s / SECONDS_PER_DAY,
            "scale_key": context["scale_keys"],
        }
        products = {found[0].search.product, found[1].search.product}
        if len(products) == 1:
            coverage["own"] = own_product_coverage(job, next(iter(products)), index, context)
        first, second = (
            {
                **asdict(masked),
                # Empirical inflation of the timing error (golge.search.t0_inflation).
                "t0_err_days": masked.t0_err_days * inflation(lc, masked, search_cfg),
                "depth": detection.search.depth,
                "depth_err": detection.search.depth_err,
                "duration_err_days": duration_err(masked, step),
                "scale_key": _scale_key(masked.product, masked.sector, from_sector),
            }
            for masked, detection in ((pair.first, found[0]), (pair.second, found[1]))
        )
        alias_cfg = {
            **search_cfg["aliases"],
            "cross_product_depth_frac": search_cfg["duo"]["cross_product_depth_frac"],
        }
        aliases = enumerate_aliases(
            (first, second), coverage, unconstrained, context["stellar"], alias_cfg
        )
        rows.append(_duo_row(pair, aliases, found, context["base"], context["width_factor"]))
    return rows


def _periodic(
    lc: StarLightCurve,
    flux: np.ndarray,
    season_list: Sequence[tuple[int, ...]],
    context: Mapping[str, Any],
) -> list[PeriodicResult]:
    out = []
    for group in season_list:
        inside = np.isin(lc.sector, group)
        result = search_season(
            lc.time[inside],
            flux[inside],
            group,
            context["stellar"],
            context["search_cfg"]["periodic"],
        )
        if result is not None:
            out.append(result)
    return out


def inflation(
    lc: StarLightCurve, event: single.SingleEvent, search_cfg: Mapping[str, Any]
) -> float:
    """Return the t0_err inflation of an event from its product, sector cadence and duration."""
    members = lc.sector == event.sector
    cadence = float(np.median(lc.cadence_s[members])) if members.any() else float("nan")
    return t0_inflation.factor(
        search_cfg["t0_calibration"], event.product, cadence, event.duration_days
    )


def threshold_key(product: str, sector: int | None, cotrend: Mapping[str, Any] | None) -> str:
    """Return the threshold key of an event: its product, or "<product> uncotrended".

    With cotrending applied (``cotrend``: the job's cotrended ``products`` and
    the ``sectors`` actually cotrended), an event of a cotrended product in a
    sector that stayed uncotrended (no basis: retention failure, too few
    basis stars, retention not measurable) takes the uncotrended thresholds
    (``configs/search.toml [uncotrended]``, operator decision 2026-11-16).
    """
    if (
        cotrend
        and sector is not None
        and product in cotrend["products"]
        and int(sector) not in cotrend["sectors"]
    ):
        return f"{product} uncotrended"
    return product


def promotion(
    row: dict[str, Any],
    single_cfg: Mapping[str, Any],
    uncotrended: Mapping[str, Any] | None = None,
    cotrend: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Return a single TCE row with its promotion status (two-tier rule, 2026-11-15).

    Products whose single-event false-alarm rate never meets the target
    (``unpromoted_products``) keep their single TCEs, labelled with the
    product and the measured rate at the event's SNR (the curve point at or
    below it, the higher rate); their events still feed duo TCEs. An event in
    a sector left uncotrended takes the uncotrended curve and label.
    """
    product = str(row["products"][0])
    if product not in {str(p) for p in single_cfg["unpromoted_products"]}:
        return {**row, "promotion": "single, promoted"}
    sectors = row.get("sectors") or [None]
    key = threshold_key(product, sectors[0], cotrend)
    curve = (
        uncotrended["unpromoted_far"][product]
        if key != product and uncotrended is not None
        else single_cfg["unpromoted_far"][product]
    )
    snrs = [float(s) for s in curve["snr"]]
    below = [i for i, s in enumerate(snrs) if s <= float(row["snr"])]
    rate = float(curve["rate"][below[-1]]) if below else float("nan")
    return {
        **row,
        "promotion": f"single, {key}, FAR target not met",
        "far_rate_per_star": rate,
    }


def promoted(
    row: Mapping[str, Any],
    thresholds: Mapping[str, float],
    cotrend: Mapping[str, Any] | None = None,
) -> bool:
    """Return whether every event of a TCE row passes its threshold (``threshold_key``).

    The search-pass SNR of each event is taken from ``event_measurements``.
    """
    return all(
        float(m["snr"]) >= thresholds[threshold_key(str(m["product"]), m.get("sector"), cotrend)]
        for m in row["event_measurements"]
        if m["pass"] == "search"  # noqa: S105 - a pass label, not a secret
    )


def _write_outputs(
    stem: Path,
    tables: Mapping[str, Sequence[Mapping[str, Any]]],
    found: tuple[Sequence[single.SingleEvent], Sequence[Detection], Sequence[PeriodicResult]],
) -> None:
    """Write the TCE tables and the per-event records of one star and variant."""
    events, detections, periodic = found
    for name, rows in tables.items():
        pq.write_table(table(rows), stem.with_name(f"{stem.name}_{name}.parquet"))
    pd.DataFrame([asdict(e) for e in events]).to_parquet(
        stem.with_name(f"{stem.name}_events.parquet"), index=False
    )
    masked_frame = pd.DataFrame(
        [
            {
                **{f"search_{k}": v for k, v in asdict(d.search).items()},
                **(
                    {f"masked_{k}": v for k, v in asdict(d.masked).items()}
                    if d.masked is not None
                    else {}
                ),
                "masked_trials": trials_json(d.trials),
            }
            for d in detections
        ]
    )
    masked_frame.to_parquet(stem.with_name(f"{stem.name}_detections.parquet"), index=False)
    periodic_frame = pd.DataFrame([{**asdict(r), "season": list(r.season)} for r in periodic])
    periodic_frame.to_parquet(stem.with_name(f"{stem.name}_periodic.parquet"), index=False)


def prepare_light_curve(
    lc: StarLightCurve, job: Mapping[str, Any], detrend_cfg: Mapping[str, Any]
) -> tuple[StarLightCurve, Any, dict[str, Any]]:
    """Return the cleaned (and, when enabled, cotrended) light curve, its masks and context.

    The context carries what the masked pass needs to redo the cotrend fit
    with an event excluded: the uncotrended flux, the bases and placements,
    and the cotrended sectors.
    """
    veto = {int(k): [tuple(v) for v in values] for k, values in job.get("veto", {}).items()}
    masks = build_masks(lc, detrend_cfg["masks"], detrend_cfg["outliers"], veto)
    # A job may carry its own cotrending switch (``cotrend_apply``: enabled,
    # products, bases_path); the ADR 0004 diagnostic runs use it so that the
    # configured [apply] switch stays off.
    apply_cfg = job.get("cotrend_apply") or load_config("cotrend")["apply"]
    extra: dict[str, Any] = {"cotrended": [], "raw_flux": lc.flux, "cotrend_products": []}
    if not apply_cfg["enabled"]:
        return lc, masks, extra
    extra["cotrend_products"] = [str(p) for p in apply_cfg["products"]]
    from golge.campaign.store import campaign_dir  # noqa: PLC0415
    from golge.cotrend.apply import cotrend, load_bases  # noqa: PLC0415

    bases = load_bases(
        Path(apply_cfg["bases_path"])
        if "bases_path" in apply_cfg
        else campaign_dir(apply_cfg["bases_campaign"]) / apply_cfg["bases_dir"]
    )
    placements = {int(k): (int(v[0]), int(v[1])) for k, v in job.get("placements", {}).items()}
    flux, done = cotrend(lc, masks.good, bases, placements, list(apply_cfg["products"]))
    if not done:
        return lc, masks, extra
    cotrended = lc.with_flux(flux, synthetic=lc.synthetic)
    masks = build_masks(cotrended, detrend_cfg["masks"], detrend_cfg["outliers"], veto)
    extra.update({"cotrended": done, "bases": bases, "placements": placements})
    return cotrended, masks, extra


def _tce_rows(
    lc: StarLightCurve,
    found: tuple[Sequence[Detection], Sequence[PeriodicResult]],
    job: Mapping[str, Any],
    context: Mapping[str, Any],
    thresholds: Mapping[str, float],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], int]:
    """Return the TCE rows, the duo candidates and the number of single TCEs (two-tier rule).

    Single TCEs at their product's single-event threshold, labelled by
    ``promotion``; duo TCEs whose events pass the duo thresholds; periodic
    TCEs at the SDE threshold.
    """
    detections, periodic = found
    search_cfg, base = context["search_cfg"], context["base"]
    width_factor = float(context["width_factor"])
    cotrend = {
        "products": list(context.get("cotrend_products", [])),
        "sectors": [int(s) for s in context.get("cotrended", [])],
    }
    uncotrended = search_cfg["uncotrended"]
    rows = [
        promotion(
            _single_row(
                d, base, search_cfg["single"], (width_factor, inflation(lc, d.best, search_cfg))
            ),
            search_cfg["single"],
            uncotrended,
            cotrend,
        )
        for d in detections
        if d.search.snr >= thresholds[d.search.product]
    ]
    n_single = len(rows)
    duo_candidates = _duos(lc, detections, job, context)
    duo_thresholds = {str(k): float(v) for k, v in search_cfg["duo"]["snr_threshold"].items()}
    duo_thresholds.update(
        {f"{k} uncotrended": float(v) for k, v in uncotrended["duo_snr_threshold"].items()}
    )
    rows += [
        {**r, "promotion": "duo, promoted"}
        for r in duo_candidates
        if promoted(r, duo_thresholds, cotrend)
    ]
    sde_threshold = float(search_cfg["periodic"]["sde_threshold"])
    rows += [
        {**_periodic_row(r, base), "promotion": "periodic, promoted"}
        for r in periodic
        if r.sde >= sde_threshold
    ]
    return rows, duo_candidates, n_single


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
    digest = str(job.get("config_hash") or search_config_hash())
    # An injection-recovery job carries its own label as variant and searches
    # as "observed" (search_variant); every other job searches its variant.
    variant, seed = str(job.get("search_variant", job["variant"])), int(job["seed"])
    out_dir = Path(job["out_dir"])
    out_dir.mkdir(parents=True, exist_ok=True)

    lc = load_star(
        Path(job["lightcurve_dir"]), int(job["tic_id"]), search_cfg["stitch"]["priority"]
    )
    if job.get("injections"):
        # Labelled-synthetic injections into the raw flux (validation P3.2);
        # imported here because golge.validation imports the search.
        from golge.validation.injection import apply_job_injections  # noqa: PLC0415

        lc = apply_job_injections(lc, job)
    stellar = stellar_parameters(job["stellar"], detrend_cfg["fallback"])
    t14_max = _t14_max(stellar, detrend_cfg["window"])
    lc, masks, cotrend_context = prepare_light_curve(lc, job, detrend_cfg)
    durations = single.duration_grid(search_cfg["single"], t14_max)
    windows = windows_by_duration(durations, lc.product_by_sector(), detrend_cfg["window"])
    raw_by_duration = search_pass(lc, masks.good, windows)
    flux_by_duration = [apply_variant(lc, f, variant, seed) for f in raw_by_duration]
    per_star = star_windows(lc, t14_max, detrend_cfg["window"])
    periodic_flux = apply_variant(
        lc, detrend(lc.time, lc.flux, masks.good, lc.sector, per_star), variant, seed
    )
    t_detrended = clock.perf_counter()

    events = single.search(lc, flux_by_duration, durations, windows, search_cfg["single"])
    t_single = clock.perf_counter()

    spans = sector_spans_btjd(load_config("tess_sectors"))
    season_list = seasons(
        {s: spans[s][0] for s in lc.sectors() if s in spans},
        float(search_cfg["stitch"]["season_gap_days"]),
    )
    base = _base(lc, variant, digest, job.get("run_id"))
    width_factor = float(detrend_cfg["masked"]["width_factor"])
    context: dict[str, Any] = {
        "spans": spans,
        "search_cfg": search_cfg,
        "masked_cfg": detrend_cfg["masked"],
        "stellar": stellar,
        "base": base,
        "durations": durations,
        "flux_by_duration": flux_by_duration,
        "season_of": {s: i for i, group in enumerate(season_list) for s in group},
        "width_factor": width_factor,
        "detrend_cfg": detrend_cfg,
        "variant": variant,
        "seed": seed,
        "product_by_sector": lc.product_by_sector(),
        "qlp_tglc_from_sector": int(load_config("products")["qlp"]["tglc_photometry_from_sector"]),
        "scale_keys": scale_keys(
            lc, int(load_config("products")["qlp"]["tglc_photometry_from_sector"])
        ),
        "own_cache": {},
        **cotrend_context,
    }
    periodic = _periodic(lc, periodic_flux, season_list, context)
    t_periodic = clock.perf_counter()

    floor = float(search_cfg["single"]["detection_floor_snr"])
    thresholds = {str(k): float(v) for k, v in search_cfg["single"]["snr_threshold"].items()}
    detections = []
    for event in (e for e in events if e.snr >= floor):
        index = durations.index(event.duration_days)
        flats = (raw_by_duration[index], flux_by_duration[index])
        detections.append(masked_detection(lc, masks.good, flats, event, context))
    t_masked = clock.perf_counter()

    rows, duo_candidates, n_single = _tce_rows(lc, (detections, periodic), job, context, thresholds)
    # Vetting flag on the TCE output only; the search above does not see it.
    excursion = excursion_cadences(lc, detrend_cfg["masks"], search_cfg["background_flag"])
    rows = flag_rows(rows, lc, excursion)

    _write_outputs(
        out_dir / f"tic{lc.tic_id}",
        {"tces": rows, "duo_candidates": duo_candidates},
        (events, detections, periodic),
    )
    finished = clock.perf_counter()
    summary = {
        "tic_id": lc.tic_id,
        "variant": variant,
        "config_hash": digest,
        "run_id": job.get("run_id"),
        # The sha256 of the star's own bases, when its job carries one (gate
        # and injection searches, golge.validation.run).
        "bases_tag": job.get("bases_tag"),
        "t14_max_days": t14_max,
        "n_durations": len(durations),
        "n_distinct_windows": len({(s, w) for s, ws in windows.items() for w in ws}),
        "periodic_window_days": per_star,
        "stellar_fallback": stellar["fallback_used"],
        "masks_removed": masks.removed,
        "masks_removed_by_product": _removed_by_product(lc, masks.good),
        "products_searched": sorted(set(lc.product_by_sector().values())),
        # Sectors cotrended, and sectors of a cotrended product left
        # uncotrended (uncotrended thresholds; the gate reports them apart).
        "cotrended_sectors": sorted(int(s) for s in context.get("cotrended", [])),
        "uncotrended_sectors": sorted(
            int(s)
            for s, p in lc.product_by_sector().items()
            if p in context.get("cotrend_products", [])
            and int(s) not in {int(c) for c in context.get("cotrended", [])}
        ),
        "season_of": {str(k): v for k, v in context["season_of"].items()},
        "n_events_recorded": len(events),
        "snr_thresholds": thresholds,
        "detection_floor_snr": floor,
        "n_detections": len(detections),
        "n_single": n_single,
        "n_masked_failed": sum(d.masked is None for d in detections),
        "n_duo_candidates": len(duo_candidates),
        "n_duo": sum(str(r.get("promotion")) == "duo, promoted" for r in rows),
        "n_periodic": sum(str(r.get("promotion")) == "periodic, promoted" for r in rows),
        "seconds": {
            "detrend": t_detrended - started,
            "single": t_single - t_detrended,
            "periodic": t_periodic - t_single,
            "masked": t_masked - t_periodic,
            "duo_aliases_write": finished - t_masked,
            "total": finished - started,
        },
    }
    (out_dir / f"tic{lc.tic_id}_summary.json").write_text(
        json.dumps(summary, indent=2), encoding="utf-8"
    )
    return summary
