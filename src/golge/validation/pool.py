"""Gate pool from the cached catalogues and per-object MAST checks (Phase 3 plan P3.1).

For every object in the niche (``golge.validation.sample.in_niche`` without
the FFI-only test) the checks record, once and resumably:

- whether the star ever had a 2-min or 20-s target (FFI-only test, with the
  query date; ``configs/selection.toml [ffi_only]``);
- the (sector, camera, ccd) TESScut gives for its position (our light-curve
  sectors and the windows a duo test case needs);
- the HLSP products with light curves and their sectors (the product of the
  most sectors, by the stitch priority, is the star's product for the fold
  strata).
"""

import json
import time
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import astropy.units as u
import numpy as np
import pandas as pd
from astropy.coordinates import SkyCoord

from golge.data import mast, target_lists
from golge.validation.sample import components, duo_case, in_niche

CHECK_COLUMNS = (
    "tic_id",
    "ffi_only",
    "observed_ccds",
    "products",
    "product",
    "checked_utc",
)


def exofop_positions(table: pd.DataFrame) -> pd.DataFrame:
    """Return tic_id, ra_deg, dec_deg of the ExoFOP rows (sexagesimal RA in hours, Dec in deg)."""
    coords = SkyCoord(
        table["RA"].astype(str).to_numpy(),
        table["Dec"].astype(str).to_numpy(),
        unit=(u.hourangle, u.deg),
    )
    return pd.DataFrame(
        {
            "tic_id": pd.to_numeric(table["TIC ID"], errors="coerce"),
            "ra_deg": coords.ra.deg,
            "dec_deg": coords.dec.deg,
        }
    )


def stitched_product(sectors: Mapping[str, Sequence[int]], priority: Sequence[str]) -> str:
    """Return the product that the stitch would use in the most sectors ("none" without any)."""
    used: dict[str, int] = dict.fromkeys(priority, 0)
    taken: set[int] = set()
    for product in priority:
        fresh = {int(s) for s in sectors.get(product, [])} - taken
        used[product] = len(fresh)
        taken |= fresh
    best = max(priority, key=lambda p: used[p])
    return best if used[best] else "none"


def check_star(
    tic_id: int, ra_deg: float, dec_deg: float, cfg: Mapping[str, Any]
) -> dict[str, Any]:
    """Return the FFI-only test, TESScut placements and HLSP products of one star."""
    short = target_lists.short_cadence_sectors(
        [int(tic_id)], [float(x) for x in cfg["exptimes_s"]]
    )[int(tic_id)]
    ccds = mast.observed_ccds(ra_deg, dec_deg)
    observations = mast.product_observations(tic_id)
    sectors = mast.product_sectors(observations) if len(observations) else {}
    return {
        "tic_id": int(tic_id),
        "ffi_only": not short,
        "observed_ccds": [list(c) for c in ccds],
        "products": {p: [int(s) for s in v] for p, v in sectors.items()},
        "product": stitched_product(sectors, list(cfg["priority"])),
        "checked_utc": datetime.now(UTC).isoformat(timespec="seconds"),
    }


def run_checks(
    stars: pd.DataFrame, path: Path, cfg: Mapping[str, Any], pause_s: float
) -> pd.DataFrame:
    """Return the checks of every star, querying only those not yet in ``path``.

    Results are appended every 20 stars, so the step resumes after any stop.
    """
    done = pd.read_parquet(path) if path.is_file() else pd.DataFrame(columns=CHECK_COLUMNS)
    seen = {int(t) for t in done["tic_id"]} if len(done) else set()
    found: list[dict[str, Any]] = [
        {str(k): v for k, v in r.items()} for r in done.to_dict("records")
    ]
    todo = stars[~stars["tic_id"].astype(int).isin(seen)].drop_duplicates("tic_id")
    for index, star in enumerate(todo.to_dict("records"), 1):
        started = time.monotonic()
        record = check_star(int(star["tic_id"]), float(star["ra_deg"]), float(star["dec_deg"]), cfg)
        found.append({**record, "products": json.dumps(record["products"])})
        time.sleep(max(0.0, pause_s - (time.monotonic() - started)))
        if index % 20 == 0 or index == len(todo):
            partial = path.with_name(path.name + ".partial")
            pd.DataFrame(found).to_parquet(partial, index=False)
            partial.replace(path)
    return pd.DataFrame(found) if found else done


def windows(
    observed_ccds: Sequence[Sequence[int]],
    spans: Mapping[int, tuple[float, float]],
    season_gap_days: float,
) -> tuple[list[tuple[float, float]], dict[float, int]]:
    """Return the BTJD windows of a star's observed sectors and the season of each window.

    Seasons group windows whose starts are within ``season_gap_days`` of the
    previous one (as the search groups sectors).
    """
    sectors = sorted({int(c[0]) for c in observed_ccds if int(c[0]) in spans})
    found = [spans[s] for s in sectors]
    season_of: dict[float, int] = {}
    season, last = -1, None
    for start, _ in found:
        if last is None or start - last > season_gap_days:
            season += 1
        season_of[start] = season
        last = start
    return found, season_of


def build_pool(
    tables: tuple[pd.DataFrame, pd.DataFrame],
    checks: pd.DataFrame,
    exclude: set[int],
    cfg: Mapping[str, Any],
    spans: Mapping[int, tuple[float, float]],
) -> pd.DataFrame:
    """Return the gate pool: components a, b, c with their checks and duo test cases.

    ``tables`` is (confirmed, tois) in the pool's columns
    (``confirmed_from_archive``, ``tois_from_exofop``); their ``ffi_only``
    and ``product`` columns are replaced by the checks'. Component a rows get
    ``duo_case`` from their ephemeris and the star's windows.
    """
    confirmed, tois = tables
    by_tic = checks.set_index(checks["tic_id"].astype(int))

    def with_checks(table: pd.DataFrame) -> pd.DataFrame:
        known = table["tic_id"].astype(int).isin(by_tic.index)
        out = table[known].copy()
        tics = out["tic_id"].astype(int)
        out["ffi_only"] = by_tic.loc[tics, "ffi_only"].astype(bool).to_numpy()
        out["product"] = by_tic.loc[tics, "product"].astype(str).to_numpy()
        out["observed_ccds"] = list(by_tic.loc[tics, "observed_ccds"])
        return out

    pool = components(with_checks(confirmed), with_checks(tois), exclude, cfg["pool"])
    pool = pool[pool["product"] != "none"].reset_index(drop=True)
    gap = float(cfg["duo_cases"]["season_gap_days"])
    flags = []
    for raw in pool.to_dict("records"):
        row = {str(k): v for k, v in raw.items()}
        if row["component"] != "a" or not np.isfinite(float(row.get("t0_btjd", np.nan))):
            flags.append(False)
            continue
        found, season_of = windows(row["observed_ccds"], spans, gap)
        flags.append(duo_case(row, found, season_of))
    pool["duo_case"] = flags
    pool["observed_sectors"] = [sorted({int(c[0]) for c in v}) for v in pool["observed_ccds"]]
    return pool


def prefilter(confirmed: pd.DataFrame, tois: pd.DataFrame, cfg: Mapping[str, Any]) -> pd.DataFrame:
    """Return the stars to check: niche by period and Tmag before the FFI-only test."""
    loose = {**cfg, "tmag_min": cfg["tmag_min"], "tmag_max": cfg["tmag_max"]}
    stars = []
    for table in (confirmed, tois):
        trial = table.assign(ffi_only=True)
        keep = in_niche(trial, loose)
        stars.append(table.loc[keep, ["tic_id", "ra_deg", "dec_deg"]])
    return pd.concat(stars, ignore_index=True).drop_duplicates("tic_id").reset_index(drop=True)
