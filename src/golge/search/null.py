"""Null realizations for the false-alarm rates: many per star, one detrend each.

A realization rearranges the star's search-pass residuals so that no real
signal stays where it was, then runs the single-event search, the masked
pass, duo pairing and (for the first ``periodic_realizations``) the periodic
search, exactly as for the observed light curve. Detrending does not depend
on the realization, so it is done once per star.

Families (``configs/search.toml`` [far]):

- ``shuffle``: within each sector the orbits are put in random order and each
  orbit's residuals are rolled by a random offset, then laid back on the
  sector's cadences in time order. Dips keep their shape but move, and the
  time coherence between orbits is broken (a TESS analogue of the scrambling
  of Thompson et al. 2018, Sec. II.3.2).
- ``inverted``: the same rearrangement of the inverted residuals (2 - f), so
  true dips become bumps (Thompson et al. 2018, Sec. II.3.2).

Realizations of one star share its noise and its systematics, so they are not
independent of each other; the false-alarm report gives a star-bootstrap
interval for that reason as well as the Poisson interval.
"""

import json
import time as clock
from collections.abc import Mapping
from dataclasses import asdict
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from golge.config import load_config
from golge.detrend.biweight import detrend
from golge.detrend.masks import orbit_numbers
from golge.detrend.window import windows_by_duration
from golge.search import single
from golge.search.periodic import seasons
from golge.search.pipeline import (
    Detection,
    _base,
    _duos,
    _periodic,
    _t14_max,
    masked_detection,
    prepare_light_curve,
    search_pass,
    sector_spans_btjd,
    star_windows,
    stellar_parameters,
    trials_json,
)
from golge.search.stitch import StarLightCurve, load_star

FAMILIES = ("shuffle", "inverted")


# Per sector: the finite cadences, and their index blocks per orbit (None when
# fewer than two cadences, which are copied as they are).
Layout = list[tuple[np.ndarray, list[np.ndarray] | None]]


def scramble_layout(lc: StarLightCurve, finite: np.ndarray, gap_days: float) -> Layout:
    """Return the sector and orbit index blocks ``scramble`` rearranges.

    They depend only on the cadences and on which values are finite, not on
    the realization, so a star's realizations share one layout per detrended
    flux (computed once instead of per realization).
    """
    layout: Layout = []
    for value in np.unique(lc.sector):
        idx = np.flatnonzero((lc.sector == value) & finite)
        if idx.size < 2:  # noqa: PLR2004
            layout.append((idx, None))
            continue
        ids = None if lc.orbit_id is None else lc.orbit_id[idx]
        orbit = orbit_numbers(lc.time[idx], lc.sector[idx], ids, gap_days)
        layout.append((idx, [idx[orbit == o] for o in np.unique(orbit)]))
    return layout


def scramble(
    lc: StarLightCurve,
    detrended: np.ndarray,
    seed: int,
    gap_days: float,
    *,
    layout: Layout | None = None,
) -> np.ndarray:
    """Return residuals with orbits shuffled and rolled within each sector.

    ``layout`` (``scramble_layout`` of ``np.isfinite(detrended)``) is
    computed here when not given; the random draws are the same either way.
    """
    rng = np.random.default_rng(seed)
    out = np.full(detrended.shape, np.nan)
    if layout is None:
        layout = scramble_layout(lc, np.isfinite(detrended), gap_days)
    for idx, blocks in layout:
        if blocks is None:
            out[idx] = detrended[idx]
            continue
        rolled = [np.roll(detrended[b], int(rng.integers(0, b.size))) for b in blocks]
        order = rng.permutation(len(rolled))
        out[idx] = np.concatenate([rolled[i] for i in order])
    return out


def _layouts(lc: StarLightCurve, fluxes: list[np.ndarray], gap_days: float) -> list[Layout]:
    """Return the scramble layout of each flux, one per distinct finite mask."""
    shared: dict[bytes, Layout] = {}
    out = []
    for flux in fluxes:
        finite = np.isfinite(flux)
        key = np.packbits(finite).tobytes()
        if key not in shared:
            shared[key] = scramble_layout(lc, finite, gap_days)
        out.append(shared[key])
    return out


def null_flux(  # noqa: PLR0913 - one realization of one family, with its layout
    lc: StarLightCurve,
    detrended: np.ndarray,
    family: str,
    seed: int,
    gap_days: float,
    *,
    layout: Layout | None = None,
) -> np.ndarray:
    """Return one realization of a null family."""
    flux = scramble(lc, detrended, seed, gap_days, layout=layout)
    if family == "inverted":
        return 2.0 - flux
    if family == "shuffle":
        return flux
    msg = f"unknown null family {family!r}"
    raise ValueError(msg)


def _detection_rows(detections: list[Detection], realization: int) -> list[dict[str, Any]]:
    rows = []
    for d in detections:
        row: dict[str, Any] = {"realization": realization}
        row.update({f"search_{k}": v for k, v in asdict(d.search).items()})
        if d.masked is not None:
            row.update({f"masked_{k}": v for k, v in asdict(d.masked).items()})
        row["masked_trials"] = trials_json(d.trials)
        rows.append(row)
    return rows


def _concat(frames: list[pd.DataFrame]) -> pd.DataFrame:
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def far_star(job: Mapping[str, Any]) -> dict[str, Any]:
    """Run every null realization of one family for one star and write the results.

    Parameters
    ----------
    job
        As for ``golge.search.pipeline.search_star``, with ``variant`` the
        family, plus ``realizations`` and ``periodic_realizations``.
    """
    started = clock.perf_counter()
    detrend_cfg, search_cfg = load_config("detrend"), load_config("search")
    family, seed = str(job["variant"]), int(job["seed"])
    out_dir = Path(job["out_dir"])
    out_dir.mkdir(parents=True, exist_ok=True)
    lc = load_star(
        Path(job["lightcurve_dir"]), int(job["tic_id"]), search_cfg["stitch"]["priority"]
    )
    stellar = stellar_parameters(job["stellar"], detrend_cfg["fallback"])
    t14_max = _t14_max(stellar, detrend_cfg["window"])
    lc, masks, cotrend_context = prepare_light_curve(lc, job, detrend_cfg)
    durations = single.duration_grid(search_cfg["single"], t14_max)
    windows = windows_by_duration(durations, lc.product_by_sector(), detrend_cfg["window"])
    raw_by_duration = search_pass(lc, masks.good, windows)
    per_star = star_windows(lc, t14_max, detrend_cfg["window"])
    periodic_raw = detrend(lc.time, lc.flux, masks.good, lc.sector, per_star)
    gap = float(detrend_cfg["masks"]["orbit_gap_days"])
    spans = sector_spans_btjd(load_config("tess_sectors"))
    season_list = seasons(
        {s: spans[s][0] for s in lc.sectors() if s in spans},
        float(search_cfg["stitch"]["season_gap_days"]),
    )
    season_of = {s: i for i, group in enumerate(season_list) for s in group}
    # A job may carry its own floor, to reproduce a run made with another one.
    threshold = float(job.get("detection_floor_snr", search_cfg["single"]["detection_floor_snr"]))
    base = _base(lc, family, str(job["config_hash"]), job.get("run_id"))
    t_prepared = clock.perf_counter()

    # Tables are built per realization: dict rows for every realization of a
    # noisy star took close to 2 GB per worker in the first pilot run.
    event_frames: list[pd.DataFrame] = []
    detection_frames: list[pd.DataFrame] = []
    periodic_rows: list[dict[str, Any]] = []
    duo_rows: list[dict[str, Any]] = []
    *layouts, periodic_layout = _layouts(lc, [*raw_by_duration, periodic_raw], gap)
    for r in range(int(job["realizations"])):
        r_seed = seed + 1_000_003 * r
        flux_by_duration = [
            null_flux(lc, f, family, r_seed, gap, layout=layout)
            for f, layout in zip(raw_by_duration, layouts, strict=True)
        ]
        context: dict[str, Any] = {
            "spans": spans,
            "search_cfg": search_cfg,
            "masked_cfg": detrend_cfg["masked"],
            "stellar": stellar,
            "base": base,
            "durations": durations,
            "flux_by_duration": flux_by_duration,
            "season_of": season_of,
            "width_factor": float(detrend_cfg["masked"]["width_factor"]),
            **cotrend_context,
        }
        events = single.search(lc, flux_by_duration, durations, windows, search_cfg["single"])
        if events:
            event_frames.append(pd.DataFrame([asdict(e) for e in events]).assign(realization=r))
        detections = []
        for event in (e for e in events if e.snr >= threshold):
            index = durations.index(event.duration_days)
            flats = (raw_by_duration[index], flux_by_duration[index])
            detections.append(masked_detection(lc, masks.good, flats, event, context))
        if detections:
            detection_frames.append(pd.DataFrame(_detection_rows(detections, r)))
        duo_rows.extend(
            {
                "realization": r,
                "n_aliases_surviving": row["n_aliases_surviving"],
                "depth_z": row["depth_z"],
                "duration_z": row["duration_z"],
                "snr": row["snr"],
                "products": list(row["products"]),
            }
            for row in _duos(lc, detections, job, context)
        )
        if r < int(job["periodic_realizations"]):
            flux = null_flux(lc, periodic_raw, family, r_seed, gap, layout=periodic_layout)
            periodic_rows.extend(
                {**asdict(result), "season": list(result.season), "realization": r}
                for result in _periodic(lc, flux, season_list, context)
            )
    stem = f"tic{lc.tic_id}"
    for name, rows in (
        ("events", _concat(event_frames)),
        ("detections", _concat(detection_frames)),
        ("periodic", pd.DataFrame(periodic_rows)),
        ("duos", pd.DataFrame(duo_rows)),
    ):
        rows.to_parquet(out_dir / f"{stem}_{name}.parquet", index=False)
    finished = clock.perf_counter()
    summary = {
        "tic_id": lc.tic_id,
        "family": family,
        "config_hash": job["config_hash"],
        "run_id": job.get("run_id"),
        "realizations": int(job["realizations"]),
        "periodic_realizations": int(job["periodic_realizations"]),
        "detection_floor_snr": threshold,
        "products_searched": sorted(set(lc.product_by_sector().values())),
        "season_of": {str(k): v for k, v in season_of.items()},
        "seconds": {"prepare": t_prepared - started, "total": finished - started},
    }
    (out_dir / f"{stem}_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary
