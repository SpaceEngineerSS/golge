"""Field rule of the ADR 0005 confirmatory test (configs/cotrend.toml [confirm]).

The CCD-sectors of the test are chosen from metadata only: TESScut sector
lists at each field centre and MAST QLP observation counts. No light curve is
read, so the choice cannot depend on the test's own false alarms.
"""

from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

import astropy.units as u
import numpy as np
import pandas as pd
from astropy.coordinates import BarycentricMeanEcliptic, SkyCoord

Key = tuple[int, int, int]


def band_centre(
    rng: np.random.Generator, lat_min_deg: float, lat_max_deg: float
) -> tuple[float, float]:
    """Return one (ra_deg, dec_deg) drawn uniformly on the sky within an ecliptic latitude band.

    The band is taken in both hemispheres; uniform on the sphere means uniform
    in the sine of the latitude.
    """
    lo, hi = np.sin(np.radians(lat_min_deg)), np.sin(np.radians(lat_max_deg))
    lat = np.degrees(np.arcsin(rng.uniform(lo, hi))) * rng.choice([-1.0, 1.0])
    lon = rng.uniform(0.0, 360.0)
    icrs = SkyCoord(lon * u.deg, lat * u.deg, frame=BarycentricMeanEcliptic).icrs
    return float(icrs.ra.deg), float(icrs.dec.deg)


def far_from(
    ra_deg: float, dec_deg: float, others: Sequence[tuple[float, float]], min_deg: float
) -> bool:
    """Return whether a position is at least ``min_deg`` from every other position."""
    if not others:
        return True
    here = SkyCoord(ra_deg * u.deg, dec_deg * u.deg)
    there = SkyCoord([o[0] for o in others] * u.deg, [o[1] for o in others] * u.deg)
    return bool(np.all(here.separation(there).deg >= min_deg))


def preferred(
    keys: Iterable[Key], tiers: Sequence[set[Key]], n: int, rng: np.random.Generator
) -> list[Key]:
    """Return ``n`` CCD-sectors, drawn at random tier by tier.

    ``tiers`` are sets of CCD-sectors to avoid, strongest first. Keys are
    ranked by their memberships in that order: keys in no set come first,
    then keys in the last set only, and keys in the first set come last.
    """
    pool = sorted(set(keys))
    rank = {key: tuple(key in tier for tier in tiers) for key in pool}
    chosen: list[Key] = []
    for level in sorted(set(rank.values())):
        group = [key for key in pool if rank[key] == level]
        take = min(n - len(chosen), len(group))
        picks = rng.permutation(len(group))[:take]
        chosen += [group[int(i)] for i in sorted(picks)]
        if len(chosen) == n:
            break
    return sorted(chosen)


def cvz_ccd_sectors(
    placements: Sequence[Key],
    cfg: Mapping[str, Any],
    year_of: Mapping[int, int],
    tiers: Sequence[set[Key]],
    rng: np.random.Generator,
) -> list[Key]:
    """Return the CVZ CCD-sectors, ``cvz_per_year`` from the earliest and the latest year.

    Only the CCD-sectors on ``cfg`` ``cvz_camera`` / ``cvz_ccd`` count.
    """
    ccd = (int(cfg["cvz_camera"]), int(cfg["cvz_ccd"]))
    on_ccd = [p for p in placements if (p[1], p[2]) == ccd]
    if not on_ccd:
        return []
    years = sorted({year_of[p[0]] for p in on_ccd})
    chosen: list[Key] = []
    for year in dict.fromkeys([years[0], years[-1]]):
        here = [p for p in on_ccd if year_of[p[0]] == year]
        chosen += preferred(here, tiers, int(cfg["cvz_per_year"]), rng)
    return sorted(chosen)


def field_ccd_sectors(
    placements: Sequence[Key],
    era_sector: int,
    tiers: Sequence[set[Key]],
    rng: np.random.Generator,
) -> list[Key] | None:
    """Return one CCD-sector before ``era_sector`` and one from it on.

    None when either era has no CCD-sector.
    """
    before = [p for p in placements if p[0] < era_sector]
    after = [p for p in placements if p[0] >= era_sector]
    if not before or not after:
        return None
    return preferred(before, tiers, 1, rng) + preferred(after, tiers, 1, rng)


def draw_fields(
    cfg: Mapping[str, Any],
    avoid_positions: Sequence[tuple[float, float]],
    tiers: Sequence[set[Key]],
    placements_at: Callable[[float, float], list[Key]],
    qlp_count: Callable[[float, float, int], int],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return the accepted non-CVZ fields and the log of every draw.

    ``placements_at`` gives the TESScut (sector, camera, ccd) list of a
    position; ``qlp_count`` the number of QLP observations within
    ``cone_radius_deg`` of a position in one sector. Draws continue, in seeded
    order, until ``n_fields`` are accepted or ``max_field_draws`` are used.
    """
    rng = np.random.default_rng(int(cfg["seed"]))
    accepted: list[dict[str, Any]] = []
    log: list[dict[str, Any]] = []
    taken = list(avoid_positions)
    for draw in range(int(cfg["max_field_draws"])):
        if len(accepted) == int(cfg["n_fields"]):
            break
        ra, dec = band_centre(
            rng, float(cfg["ecliptic_lat_min_deg"]), float(cfg["ecliptic_lat_max_deg"])
        )
        entry: dict[str, Any] = {"draw": draw, "ra_deg": ra, "dec_deg": dec}
        log.append(entry)
        if not far_from(ra, dec, taken, float(cfg["min_separation_deg"])):
            entry["rejected"] = "too close to a stage 1 field, pilot star or accepted field"
            continue
        keys = field_ccd_sectors(placements_at(ra, dec), int(cfg["era_sector"]), tiers, rng)
        if keys is None:
            entry["rejected"] = "not observed in both eras"
            continue
        counts = {key: qlp_count(ra, dec, key[0]) for key in keys}
        entry["qlp_stars"] = {f"{s}-{c}-{d}": n for (s, c, d), n in counts.items()}
        if min(counts.values()) < int(cfg["min_qlp_stars"]):
            entry["rejected"] = "too few QLP stars"
            continue
        entry["accepted"] = True
        name = f"field{len(accepted) + 1}"
        accepted.append({"name": name, "ra_deg": ra, "dec_deg": dec, "ccd_sectors": keys})
        taken.append((ra, dec))
    return accepted, log


def tile_centres(
    ra_deg: float, dec_deg: float, radius_deg: float, tile_deg: float
) -> list[tuple[float, float]]:
    """Return centres of small cones of radius ``tile_deg`` that together cover a cone.

    A hexagonal grid (spacing sqrt(3) x tile, rows 1.5 x tile apart) in offsets
    from the centre covers the plane; every grid point within
    ``radius_deg + tile_deg`` of the centre is kept, nearest first.
    """
    step, row = np.sqrt(3.0) * tile_deg, 1.5 * tile_deg
    reach = radius_deg + tile_deg
    n_x, n_y = int(np.ceil(reach / step)) + 1, int(np.ceil(reach / row)) + 1
    offsets = []
    for j in range(-n_y, n_y + 1):
        shift = 0.5 * step if j % 2 else 0.0
        for i in range(-n_x, n_x + 1):
            x, y = i * step + shift, j * row
            if np.hypot(x, y) <= reach:
                offsets.append((float(np.hypot(x, y)), x, y))
    centre = SkyCoord(ra_deg * u.deg, dec_deg * u.deg)
    out = []
    for _, x, y in sorted(offsets):
        point = centre.spherical_offsets_by(x * u.deg, y * u.deg)
        out.append((float(point.ra.deg), float(point.dec.deg)))
    return out


def cone_rows(
    centre: tuple[float, float],
    radius_deg: float,
    tile_deg: float,
    query: Callable[[float, float, float], pd.DataFrame],
    stop_at: int | None = None,
) -> pd.DataFrame:
    """Return the QLP observations within ``radius_deg`` of a centre, from small cone queries.

    ``query(ra, dec, radius)`` returns observations (tic_id, ra_deg, dec_deg,
    sector, obsid) in one small cone. The rows within the full radius are kept
    and duplicates (overlapping tiles) dropped, so the result is the full
    cone's. With ``stop_at`` the tiles stop once that many distinct stars are
    found: enough to decide a ">= stop_at" condition, not a full count.
    """
    ra, dec = centre
    middle = SkyCoord(ra * u.deg, dec * u.deg)
    found: list[pd.DataFrame] = []
    seen: set[str] = set()
    stars: set[int] = set()
    for tile in tile_centres(ra, dec, radius_deg, tile_deg):
        rows = query(tile[0], tile[1], tile_deg)
        if len(rows):
            points = SkyCoord(
                rows["ra_deg"].to_numpy(dtype=float) * u.deg,
                rows["dec_deg"].to_numpy(dtype=float) * u.deg,
            )
            rows = rows[middle.separation(points).deg <= radius_deg]
            rows = rows[~rows["obsid"].astype(str).isin(seen)]
            seen |= set(rows["obsid"].astype(str))
            stars |= {int(t) for t in rows["tic_id"]}
            found.append(rows)
        if stop_at is not None and len(stars) >= stop_at:
            break
    columns = ["tic_id", "ra_deg", "dec_deg", "sector", "obsid", "field"]
    return pd.concat(found, ignore_index=True) if found else pd.DataFrame(columns=columns)


def tile_query(
    sectors: Sequence[int], cache_dir: Path, pause_s: float
) -> Callable[[float, float, float], pd.DataFrame]:
    """Return a small-cone QLP query for ``sectors``, cached on disk and retried.

    Each tile's rows are kept in ``cache_dir``, so a rerun after an
    interruption repeats no query. Queries go through
    ``golge.cotrend.sample.field_candidates`` (MAST, retried as every
    cotrending query) and are paced at ``pause_s``.
    """
    import functools  # noqa: PLC0415
    import time  # noqa: PLC0415

    from golge.cotrend.sample import _with_retries, field_candidates  # noqa: PLC0415

    wanted = sorted(int(s) for s in sectors)

    def query(ra: float, dec: float, radius: float) -> pd.DataFrame:
        key = f"tile_{ra:.5f}_{dec:+.5f}_{radius:g}_s{'-'.join(map(str, wanted))}"
        path = cache_dir / f"{key}.parquet"
        if path.is_file():
            return pd.read_parquet(path)
        started = time.monotonic()
        field = {"name": key, "ra_deg": ra, "dec_deg": dec, "sectors": wanted}
        rows = _with_retries(functools.partial(field_candidates, field, radius))
        cache_dir.mkdir(parents=True, exist_ok=True)
        partial = path.with_name(path.name + ".partial")
        rows.to_parquet(partial, index=False)
        partial.replace(path)
        time.sleep(max(0.0, pause_s - (time.monotonic() - started)))
        return rows

    return query
