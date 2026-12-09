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

from golge.data.atomic import replacing, write_text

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


def eligible_test_rows(
    candidates: pd.DataFrame,
    listed: Mapping[str, Sequence[Key]],
    year_of: Mapping[int, int],
    exclude: Iterable[int],
    min_seasons: int,
) -> pd.DataFrame:
    """Return the cone observations of stars that could be test stars.

    ``candidates`` holds tic_id, sector, obsid and field; ``listed`` the
    CCD-sectors of each field. Kept: observations in a listed sector of the
    star's field, of stars outside ``exclude`` with such observations in at
    least ``min_seasons`` different years.
    """
    banned = {int(t) for t in exclude}
    sectors = {(f, int(k[0])) for f, keys in listed.items() for k in keys}
    keep_row = [
        (str(f), int(s)) in sectors and int(t) not in banned
        for f, s, t in zip(
            candidates["field"], candidates["sector"], candidates["tic_id"], strict=True
        )
    ]
    rows = candidates[keep_row].drop_duplicates(["tic_id", "sector"])
    years = rows["sector"].map(lambda s: year_of[int(s)])
    seasons = years.groupby(rows["tic_id"]).nunique()
    keep = set(seasons[seasons >= min_seasons].index)
    return rows[rows["tic_id"].isin(keep)].reset_index(drop=True)


def _on_listed(placed: pd.DataFrame, keys: Mapping[int, tuple[int, int]]) -> pd.DataFrame:
    """Return the placements that lie on the listed CCD of their sector."""
    on = [
        keys.get(int(s)) == (int(c), int(d))
        for s, c, d in zip(placed["sector"], placed["camera"], placed["ccd"], strict=True)
    ]
    return placed[on]


def draw_test_stars(
    eligible: pd.DataFrame,
    field: Mapping[str, Any],
    lookup: Callable[[pd.DataFrame], pd.DataFrame],
    year_of: Mapping[int, int],
    cfg: Mapping[str, Any],
) -> pd.DataFrame:
    """Return the test-star rows of one field: confirmed star-sectors with their Tmag.

    ``field`` holds name, index, ccd_sectors and n (stars wanted, an equal
    share per Tmag bin of ``cfg`` ``test_tmag_bins``). Stars are taken in
    seeded random order and looked up (``lookup`` returns tic_id, sector,
    camera, ccd and tmag from the light-curve headers) in batches of
    ``lookup_factor`` times the stars still missing. A star qualifies when its
    confirmed sectors on the listed CCD-sectors span at least ``min_seasons``
    years and its median header Tmag falls in a bin that is not yet full.
    """
    keys = {int(k[0]): (int(k[1]), int(k[2])) for k in field["ccd_sectors"]}
    bins = [float(b) for b in cfg["test_tmag_bins"]]
    quota = int(field["n"]) // (len(bins) - 1)
    rows = eligible[eligible["field"] == field["name"]]
    stars = np.array(sorted({int(t) for t in rows["tic_id"]}))
    rng = np.random.default_rng(int(cfg["seed"]) + int(field["index"]))
    order = rng.permutation(stars)
    taken: dict[int, list[int]] = {i: [] for i in range(len(bins) - 1)}
    found: list[pd.DataFrame] = []
    start = 0
    while start < order.size and any(len(v) < quota for v in taken.values()):
        missing = sum(quota - len(v) for v in taken.values())
        size = max(1, int(np.ceil(float(cfg["lookup_factor"]) * missing)))
        batch = order[start : start + size]
        start += size
        placed = _on_listed(lookup(rows[rows["tic_id"].isin(set(batch.tolist()))]), keys)
        for tic in batch:
            on = placed[placed["tic_id"] == tic]
            if len({year_of[int(s)] for s in on["sector"]}) < int(cfg["min_seasons"]):
                continue
            tmag = float(np.nanmedian(on["tmag"].to_numpy(dtype=float)))
            slot = int(np.searchsorted(bins, tmag, side="right")) - 1
            if not np.isfinite(tmag) or slot not in taken or len(taken[slot]) >= quota:
                continue
            taken[slot].append(int(tic))
            found.append(on.assign(field=str(field["name"]), tmag_star=tmag, tmag_bin=slot))
    columns = ["tic_id", "sector", "camera", "ccd", "tmag", "field", "tmag_star", "tmag_bin"]
    return pd.concat(found, ignore_index=True) if found else pd.DataFrame(columns=columns)


def split_roles(chosen: pd.DataFrame, n_retention: int, seed: int) -> pd.DataFrame:
    """Mark ``n_retention`` random stars per CCD-sector as retention stars, the rest as basis."""
    rng = np.random.default_rng(seed)
    parts = []
    for _, group in chosen.groupby(["sector", "camera", "ccd"], sort=True):
        ordered = group.sort_values("tic_id").reset_index(drop=True)
        pick = set(rng.permutation(len(ordered))[:n_retention].tolist())
        parts.append(
            ordered.assign(
                role=["retention" if i in pick else "basis" for i in range(len(ordered))]
            )
        )
    return pd.concat(parts, ignore_index=True) if parts else chosen.assign(role=[])


def paired_losses(retention: pd.DataFrame) -> pd.DataFrame:
    """Return the per-injection paired loss (none minus unmasked) per duration.

    ``retention`` is the table of ``golge.cotrend.study.retention``: for each
    star and duration the arms none, unmasked and masked, in that order. It
    is empty (no columns) when no star had enough usable cadences.
    """
    if retention.empty:
        return pd.DataFrame(columns=["duration_hours", "loss", "synthetic"])
    arms = retention["arm"].to_numpy()
    triples = (
        len(arms) % 3 == 0
        and bool(np.all(arms[0::3] == "none"))
        and bool(np.all(arms[1::3] == "unmasked"))
        and bool(np.all(arms[2::3] == "masked"))
    )
    if not triples:
        msg = "retention rows are not in (none, unmasked, masked) triples"
        raise ValueError(msg)
    none = retention.iloc[0::3]
    unmasked = retention.iloc[1::3]
    return pd.DataFrame(
        {
            "duration_hours": none["duration_hours"].to_numpy(dtype=float),
            "loss": none["retained"].to_numpy(dtype=float)
            - unmasked["retained"].to_numpy(dtype=float),
            "synthetic": True,
        }
    )


def retention_verdict(losses: pd.DataFrame, limit: float) -> dict[str, Any]:
    """Return the median paired loss per duration and whether each is within ``limit``.

    Without any injection the retention is "not measurable" (ADR 0005): not
    passed, and not counted as a failure either.
    """
    if losses.empty:
        return {"median_loss": {}, "n_injections": 0, "measurable": False, "passed": False}
    median = losses.groupby("duration_hours")["loss"].median()
    return {
        "median_loss": {f"{h:g}": float(v) for h, v in median.items()},
        "n_injections": len(losses),
        "measurable": True,
        "passed": bool((median <= limit).all()),
    }


def retention_gate(report: pd.DataFrame, cfg: Mapping[str, Any]) -> dict[str, Any]:
    """Return gate (a) of ADR 0005 from the per-CCD-sector bases report.

    ``report`` has one row per CCD-sector with ``enough_stars``,
    ``retention_measurable`` and ``retention_passed``. Failures count among
    the CCD-sectors with enough stars and measurable retention; not
    measurable ones are on neither side of ``max_failed_fraction``. More than
    ``max_not_measurable_fraction`` of all CCD-sectors not measurable makes
    the test inconclusive on retention.
    """
    keys = [f"{s}-{c}-{d}" for s, c, d in report[["sector", "camera", "ccd"]].to_numpy()]
    enough = report["enough_stars"].to_numpy(dtype=bool)
    measurable = report["retention_measurable"].to_numpy(dtype=bool)
    passed = report["retention_passed"].to_numpy(dtype=bool)
    tested = enough & measurable
    failed = tested & ~passed
    fraction = float(failed.sum() / tested.sum()) if tested.any() else 1.0
    not_measurable = enough & ~measurable
    unmeasured_fraction = float(not_measurable.sum() / len(report)) if len(report) else 1.0
    inconclusive = unmeasured_fraction > float(cfg["max_not_measurable_fraction"])
    return {
        "ccd_sectors": len(report),
        "tested": int(tested.sum()),
        "failed": [k for k, f in zip(keys, failed, strict=True) if f],
        "failed_fraction": fraction,
        "not_measurable": [k for k, f in zip(keys, not_measurable, strict=True) if f],
        "not_measurable_fraction": unmeasured_fraction,
        "too_few_stars": [k for k, e in zip(keys, enough, strict=True) if not e],
        "inconclusive": inconclusive,
        "passed": bool(not inconclusive and fraction <= float(cfg["max_failed_fraction"])),
    }


def adopted_rates(
    curves: Sequence[pd.DataFrame], snrs: Sequence[float], tolerance: float = 1e-6
) -> dict[float, dict[str, Any]]:
    """Return, per SNR, the row of the family with the larger rate (the adopted rate)."""
    both = pd.concat(curves, ignore_index=True)
    out: dict[float, dict[str, Any]] = {}
    for snr in snrs:
        rows = both[(both["threshold"] - float(snr)).abs() < tolerance]
        row = rows.loc[rows["rate"].idxmax()]
        out[float(snr)] = {
            "family": str(row["family"]),
            "count": int(row["count"]),
            **{
                k: float(row[k]) for k in ("rate", "poisson_lo", "poisson_hi", "boot_lo", "boot_hi")
            },
        }
    return out


def single_gate(off: Mapping[str, float], on: Mapping[str, float], target: float) -> str:
    """Return "pass", "fail" or "inconclusive" for one stratum of gate (b).

    Inconclusive ("no false-alarm rate to remove") when the off arm's lower
    bound is zero or its rate is at or below ``target`` (ADR 0005).
    """
    if float(off["boot_lo"]) <= 0.0 or float(off["rate"]) <= target:
        return "inconclusive"
    return "pass" if float(on["boot_hi"]) < float(off["boot_lo"]) else "fail"


def duo_gate(off: Mapping[str, float], on: Mapping[str, float]) -> bool:
    """Return whether the on-arm duo rate is at most the off arm's upper bound (gate c)."""
    if float(off["rate"]) == 0.0 and float(on["rate"]) == 0.0:
        return True
    return float(on["rate"]) <= float(off["boot_hi"])


def verdict(*, retention_ok: bool, singles: Mapping[str, str], duos: Mapping[float, bool]) -> str:
    """Return the ADR 0005 verdict: "pass", "fail" or "inconclusive".

    ``singles`` holds the gate (b) result per stratum, ``duos`` the gate (c)
    result per SNR. A failed gate fails the test; with none failed, both
    strata inconclusive make the verdict inconclusive.
    """
    if not retention_ok or "fail" in singles.values() or not all(duos.values()):
        return "fail"
    if all(v == "inconclusive" for v in singles.values()):
        return "inconclusive"
    return "pass"


def basis_job(job: Mapping[str, Any]) -> dict[str, Any]:
    """Run the retention test of one CCD-sector and, if it passes, write its basis.

    ``job`` holds the CCD-sector (sector, camera, ccd, tic_id as its ID), the
    light-curve paths of its basis and retention stars, ``out_dir`` (tables),
    ``bases_dir`` and ``cfg`` (``[confirm]`` with the ``[study]`` retention
    settings). Retention: labelled-synthetic transits in the retention stars,
    against a basis of the basis stars (``golge.cotrend.study.retention``).
    The basis is written only when the CCD-sector has ``basis_min`` stars and
    passes the retention limit (ADR 0005, gate a).
    """
    import hashlib  # noqa: PLC0415
    import json  # noqa: PLC0415
    from pathlib import Path  # noqa: PLC0415

    from golge.cotrend.apply import save_basis  # noqa: PLC0415
    from golge.cotrend.basis import residual_matrix  # noqa: PLC0415
    from golge.cotrend.study import (  # noqa: PLC0415
        BUILDERS,
        load_ccd_sector,
        load_compact_ccd_sector,
        retention,
    )

    cfg = job["cfg"]
    key = (int(job["sector"]), int(job["camera"]), int(job["ccd"]))
    basis_paths, retention_paths = list(job["basis_paths"]), list(job["retention_paths"])
    if job.get("compact"):
        # Streaming (ADR 0006): the compact tables hold the basis stars, then
        # the retention stars, in the order of the two lists; identical to
        # reading the FITS files (tests/unit/test_compact.py).
        cadences, files = (Path(p) for p in job["compact"])
        time, flux = load_compact_ccd_sector(cadences, files)
    else:
        time, flux = load_ccd_sector(basis_paths + retention_paths)
    build = residual_matrix(list(flux[: len(basis_paths)]))
    method_k = (str(cfg["method"]), int(cfg["k"]))
    kept = retention(time, build, flux[len(basis_paths) :], method_k, cfg)
    out = Path(job["out_dir"])
    out.mkdir(parents=True, exist_ok=True)
    name = f"s{key[0]:04d}_c{key[1]}_{key[2]}"
    with replacing(out / f"{name}_retention.parquet") as partial:
        kept.assign(sector=key[0], camera=key[1], ccd=key[2]).to_parquet(partial, index=False)
    result = retention_verdict(paired_losses(kept), float(cfg["max_retention_loss"]))
    enough = len(basis_paths) >= int(cfg["basis_min"])
    summary: dict[str, Any] = {
        "sector": key[0],
        "camera": key[1],
        "ccd": key[2],
        "n_basis": len(basis_paths),
        "n_retention": len(retention_paths),
        "enough_stars": enough,
        "retention": result,
        "retention_measurable": result["measurable"],
        "basis": False,
        "synthetic_injections": True,
        "config_hash": job["config_hash"],
        "run_id": job.get("run_id"),
    }
    if enough and result["passed"]:
        stars = ",".join(sorted(Path(p).name for p in basis_paths))
        save_basis(
            Path(job["bases_dir"]),
            key,
            time,
            BUILDERS[method_k[0]](build, method_k[1]),
            {
                "method": method_k[0],
                "k": method_k[1],
                "n_stars": len(basis_paths),
                "stars_sha256": hashlib.sha256(stars.encode()).hexdigest(),
            },
        )
        summary["basis"] = True
    # The summary is the recorded decision: whole or not at all.
    write_text(out / f"{name}_summary.json", json.dumps(summary, indent=2))
    return summary


def selection_table(test_rows: pd.DataFrame, candidates: pd.DataFrame) -> pd.DataFrame:
    """Return the selection table of the test-star campaign.

    One row per test star: position (from the cone), header Tmag and bin,
    field ("group"), and its confirmed sectors and placements on the listed
    CCD-sectors, in the columns ``golge.campaign.jobs.search_jobs`` reads.
    """
    ra = dict(
        zip(candidates["tic_id"].astype(int), candidates["ra_deg"].astype(float), strict=False)
    )
    dec = dict(
        zip(candidates["tic_id"].astype(int), candidates["dec_deg"].astype(float), strict=False)
    )
    rows = []
    for tic, group in test_rows.groupby("tic_id"):
        star = int(str(tic))
        ordered = group.sort_values("sector")
        rows.append(
            {
                "tic_id": star,
                "ra_deg": ra[star],
                "dec_deg": dec[star],
                "tmag": float(ordered["tmag_star"].iloc[0]),
                "tmag_bin": int(ordered["tmag_bin"].iloc[0]),
                "group": str(ordered["field"].iloc[0]),
                "observed_sectors": [int(s) for s in ordered["sector"]],
                "observed_ccds": [
                    [int(s), int(c), int(d)]
                    for s, c, d in ordered[["sector", "camera", "ccd"]].to_numpy()
                ],
                "selected": True,
            }
        )
    return pd.DataFrame(rows)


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


def cone_rows(  # noqa: PLR0913 - a cone, its tiling, and how its queries stop or overlap
    centre: tuple[float, float],
    radius_deg: float,
    tile_deg: float,
    query: Callable[[float, float, float], pd.DataFrame],
    *,
    stop_at: int | None = None,
    threads: int = 1,
) -> pd.DataFrame:
    """Return the QLP observations within ``radius_deg`` of a centre, from small cone queries.

    ``query(ra, dec, radius)`` returns observations (tic_id, ra_deg, dec_deg,
    sector, obsid) in one small cone. The rows within the full radius are kept
    and duplicates (overlapping tiles) dropped, so the result is the full
    cone's. With ``stop_at`` the tiles stop once that many distinct stars are
    found: enough to decide a ">= stop_at" condition, not a full count.

    Without ``stop_at``, up to ``threads`` tiles are queried at once; their
    rows are still taken in tile order, so the result (rows and their order)
    is the same as with one thread. With ``stop_at`` the queries stay
    sequential, so no tile beyond the stopping point is queried.
    """
    from concurrent.futures import ThreadPoolExecutor  # noqa: PLC0415

    ra, dec = centre
    middle = SkyCoord(ra * u.deg, dec * u.deg)
    tiles = tile_centres(ra, dec, radius_deg, tile_deg)
    workers = 1 if stop_at is not None else max(1, threads)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        replies = (
            pool.map(lambda t: query(t[0], t[1], tile_deg), tiles)
            if workers > 1
            else (query(t[0], t[1], tile_deg) for t in tiles)
        )
        found = _assemble(replies, middle, radius_deg, stop_at)
    columns = ["tic_id", "ra_deg", "dec_deg", "sector", "obsid", "field"]
    return pd.concat(found, ignore_index=True) if found else pd.DataFrame(columns=columns)


def _assemble(
    replies: Iterable[pd.DataFrame], middle: SkyCoord, radius_deg: float, stop_at: int | None
) -> list[pd.DataFrame]:
    """Keep each tile's rows within the cone and not seen before, in tile order."""
    found: list[pd.DataFrame] = []
    seen: set[str] = set()
    stars: set[int] = set()
    for reply in replies:
        rows = reply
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
    return found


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


def fields_markdown(report: Mapping[str, Any], sha256: str) -> str:
    """Return the ADR 0005 field list as Markdown, from ``fields.json``.

    One row per field with its centre, CCD-sectors (marked when a pilot or
    stage 1 / B CCD-sector had to be used) and QLP stars counted within the
    cone (a count that reached ``min_qlp_stars`` stopped there).
    """
    lines = [
        (
            f"Chosen by the field rule from metadata, queried {report['queried_utc']}"
            f" (`fields.json`, sha256 `{sha256}`). Written here before any light curve"
            " for the test was downloaded."
        ),
        "",
        "| Field | Centre (RA, Dec) | CCD-sectors (sector-camera-CCD) | QLP stars in the cone |",
        "|---|---|---|---|",
    ]
    for field in report["fields"]:
        keys = []
        for sector, camera, ccd in field["ccd_sectors"]:
            key = f"{sector}-{camera}-{ccd}"
            tier = field.get("tiers", {}).get(key, {})
            mark = " (pilot)" if tier.get("pilot") else ""
            mark += " (stage 1/B)" if tier.get("stage1_or_b") else ""
            keys.append(key + mark)
        counts = ", ".join(f"{k}: {n}" for k, n in field.get("qlp_stars", {}).items())
        lines.append(
            f"| {field['name']} | {float(field['ra_deg']):.4f}, {float(field['dec_deg']):.4f}"
            f" | {'; '.join(keys)} | {counts} |"
        )
    draws = report.get("draws", [])
    rejected: dict[str, int] = {}
    for draw in draws:
        if "rejected" in draw:
            rejected[str(draw["rejected"])] = rejected.get(str(draw["rejected"]), 0) + 1
    lines += [
        "",
        f"CCD-sectors: {report['n_ccd_sectors']}. Non-CVZ draws: {len(draws)}, rejected: "
        + (", ".join(f"{n} {why}" for why, n in sorted(rejected.items())) or "none")
        + ".",
        "",
    ]
    return "\n".join(lines)
