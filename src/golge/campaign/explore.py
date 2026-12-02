"""The exploratory campaign: target draw and header lookups through the indexed path.

Rules and numbers are in ``configs/exploratory.toml``. Nothing here is a
validated result: every table of the campaign carries the campaign label.
"""

import os
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from golge.campaign.select import SectorDates, baseline_days
from golge.config import load_config

HEADER_COLUMNS = ["tic_id", "sector", "camera", "ccd", "obsid", "tmag"]
CAMPAIGN_ENV = "GOLGE_CAMPAIGN"


def campaign_config(name: str | None = None) -> dict[str, Any]:
    """Return the configuration of one exploratory campaign.

    ``name``, else the environment variable ``GOLGE_CAMPAIGN``, else
    ``[campaign] default``. The result holds ``campaign`` (``name`` and
    ``label``), ``field`` (the campaign's ``[fields.<name>]`` table) and the
    shared ``targets``, ``bases`` and ``review`` tables.

    Raises
    ------
    KeyError
        If the campaign has no field table.
    """
    cfg = load_config("exploratory")
    chosen = name or os.environ.get(CAMPAIGN_ENV) or str(cfg["campaign"]["default"])
    if chosen not in cfg["fields"]:
        msg = f"no [fields.{chosen}] in configs/exploratory.toml"
        raise KeyError(msg)
    return {
        "campaign": {"name": chosen, "label": str(cfg["campaign"]["label"])},
        "field": dict(cfg["fields"][chosen]),
        "targets": dict(cfg["targets"]),
        "bases": dict(cfg["bases"]),
        "review": dict(cfg["review"]),
    }


def novelty_columns(
    tce_sectors: Sequence[int],
    tess_spoc_sectors: Sequence[int],
    hawthorn_sectors: Sequence[int],
    *,
    in_hawthorn: bool,
) -> dict[str, bool]:
    """Return the first-look novelty tags of one TCE (ADR 0001, axes 3 and 4).

    ``event_outside_hawthorn_sectors``: one of the TCE's sectors is not among
    the sectors Hawthorn et al. (2024) used (axis 3 at the level of the
    event: a baseline they could not have). ``star_has_tess_spoc``: the star
    has a TESS-SPOC light curve at all, the product of their sample.
    ``star_in_hawthorn_sample``: it has one in a sector they used, or is one
    of their candidates, so their search could have covered it.
    """
    used = {int(s) for s in hawthorn_sectors}
    spoc = {int(s) for s in tess_spoc_sectors}
    return {
        "event_outside_hawthorn_sectors": any(int(s) not in used for s in tce_sectors),
        "star_has_tess_spoc": bool(spoc),
        "star_in_hawthorn_sample": bool(in_hawthorn or (spoc & used)),
    }


def ring_points(
    ra_deg: float, dec_deg: float, radius_deg: float, n: int
) -> list[tuple[float, float]]:
    """Return the field centre and ``n`` points on the circle of ``radius_deg`` around it."""
    from astropy import units as u  # noqa: PLC0415
    from astropy.coordinates import SkyCoord  # noqa: PLC0415

    centre = SkyCoord(ra_deg, dec_deg, unit="deg")
    points = [(float(ra_deg), float(dec_deg))]
    for angle in np.arange(n) * (360.0 / n):
        spot = centre.directional_offset_by(angle * u.deg, radius_deg * u.deg)
        points.append((float(spot.ra.deg), float(spot.dec.deg)))
    return points


def evaluate(  # noqa: PLR0913 - the field table and what each test reads
    tic: pd.DataFrame,
    *,
    tic_filter: Mapping[str, Any],
    short: Mapping[int, Sequence[int]],
    excluded: set[int],
    sectors: Mapping[int, Sequence[int]],
    dates: SectorDates,
    min_days: float,
) -> pd.DataFrame:
    """Return one row per TIC star of the field with the reason it is not eligible, if any.

    ``tic`` holds the TIC rows of the field in the target magnitude range;
    ``short`` each star's short-cadence sectors from the official target
    lists; ``excluded`` the stars held out (validation stars, basis and
    retention stars); ``sectors`` each star's sectors with a QLP or
    TESS-SPOC light curve in the indexes. The tests are applied in this
    order and the first that fails is the reason: the TIC filter of
    ``configs/selection.toml``, FFI-only, held out, a light curve at all, a
    baseline of at least ``min_days`` between light-curve sectors.
    """
    rows = []
    for raw in tic.to_dict("records"):
        tic_id = int(raw["ID"])
        lumclass = None if pd.isna(raw["lumclass"]) else str(raw["lumclass"])
        disposition = "" if pd.isna(raw["disposition"]) else str(raw["disposition"])
        lc = sorted(int(s) for s in sectors.get(tic_id, ()))
        baseline = baseline_days(lc, dates)
        if str(raw["objType"]) != tic_filter["obj_type"] or disposition in set(
            tic_filter["exclude_dispositions"]
        ):
            reason = "not a usable TIC star"
        elif lumclass in set(tic_filter["exclude_lumclass"]):
            reason = "excluded luminosity class"
        elif short.get(tic_id):
            reason = "not FFI-only"
        elif tic_id in excluded:
            reason = "held out (validation, basis or retention star)"
        elif not lc:
            reason = "no QLP or TESS-SPOC light curve"
        elif baseline < min_days:
            reason = "light curves in one season only"
        else:
            reason = ""
        rows.append(
            {
                "tic_id": tic_id,
                "ra_deg": float(raw["ra"]),
                "dec_deg": float(raw["dec"]),
                "tmag": float(raw["Tmag"]),
                "teff_k": None if pd.isna(raw["Teff"]) else float(raw["Teff"]),
                "lumclass": lumclass,
                "short_cadence_sectors": [int(s) for s in short.get(tic_id, ())],
                "ffi_only": not short.get(tic_id),
                "lc_sectors": lc,
                "baseline_days": float(baseline),
                "flag": tic_filter["flag_missing_lumclass"] if lumclass is None else "",
                "reason": reason,
            }
        )
    return pd.DataFrame(rows)


def draw(evaluated: pd.DataFrame, n: int, seed: int) -> pd.Series:
    """Return the ``selected`` column: ``n`` eligible stars drawn at random, or all if fewer.

    The eligible stars are shuffled in TIC order with ``seed``, so the draw
    does not depend on the order of the table.
    """
    eligible = sorted(int(t) for t in evaluated.loc[evaluated["reason"] == "", "tic_id"])
    order = np.random.default_rng(seed).permutation(len(eligible))
    chosen = {eligible[i] for i in order[:n]}
    return evaluated["tic_id"].astype(int).isin(chosen)


def placements(segments: pd.DataFrame) -> list[list[int]]:
    """Return the sorted (sector, camera, CCD) of a star's light curves, from their headers."""
    keys = {
        (int(r["sector"]), int(r["camera"]), int(r["ccd"])) for r in segments.to_dict("records")
    }
    return [list(k) for k in sorted(keys)]


def header_lookup(
    rows: pd.DataFrame,
    path: Path,
    fetch: Callable[[str], str],
    read: Callable[[str], tuple[int, int, int, int, float]],
    connections: int,
) -> pd.DataFrame:
    """Return (tic_id, sector, camera, ccd) of indexed QLP files from their headers.

    The indexed counterpart of ``golge.cotrend.sample.header_ccds``: ``rows``
    holds tic_id, sector and obsid, where obsid is the file's URL on its
    bulk-script line. ``fetch(url)`` returns the cached file's path
    (downloading it if needed) and ``read(path)`` its header placement
    (TIC, sector, camera, CCD, Tmag). Results are appended to ``path``, so the
    step resumes. A file that cannot be fetched gets camera = ccd = -1.

    Raises
    ------
    ValueError
        If a header names another TIC or sector than its index row.
    """
    done = pd.read_parquet(path) if path.is_file() else pd.DataFrame(columns=HEADER_COLUMNS)
    seen = set(done["obsid"].astype(str)) if len(done) else set()
    todo = rows[~rows["obsid"].astype(str).isin(seen)].drop_duplicates("obsid")

    def one(url: str) -> tuple[int, int, int, int, float] | None:
        try:
            return read(fetch(url))
        except (OSError, RuntimeError):
            return None

    found = []
    if len(todo):
        urls = [str(u) for u in todo["obsid"]]
        with ThreadPoolExecutor(max_workers=max(1, connections)) as pool:
            headers = list(pool.map(one, urls))
        for want_tic, want_sector, url, header in zip(
            todo["tic_id"].tolist(), todo["sector"].tolist(), urls, headers, strict=True
        ):
            camera = ccd = -1
            tmag = float("nan")
            if header is not None:
                tic, sector, camera, ccd, tmag = header
                if (tic, sector) != (int(want_tic), int(want_sector)):
                    msg = f"{url}: header TIC {tic} sector {sector} != the index row's"
                    raise ValueError(msg)
            found.append(
                {
                    "tic_id": int(want_tic),
                    "sector": int(want_sector),
                    "camera": camera,
                    "ccd": ccd,
                    "obsid": url,
                    "tmag": tmag,
                }
            )
    table = pd.concat([done, pd.DataFrame(found, columns=HEADER_COLUMNS)], ignore_index=True)
    if found:
        partial = path.with_name(path.name + ".partial")
        table.to_parquet(partial, index=False)
        partial.replace(path)
    wanted = set(rows["obsid"].astype(str))
    return pd.DataFrame(
        table[table["obsid"].astype(str).isin(wanted)][["tic_id", "sector", "camera", "ccd"]]
    )


def set_aside(promoted_per_star: Mapping[int, int], max_promoted: int) -> set[int]:
    """Return the stars with more than ``max_promoted`` promoted TCEs (not reviewed one by one)."""
    return {int(t) for t, n in promoted_per_star.items() if int(n) > int(max_promoted)}
