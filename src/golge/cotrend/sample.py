"""Cotrending sample: QLP stars per CCD-sector for an ensemble basis (ADR 0004).

The sample is built in four resumable steps, each writing a table in the
cotrending campaign directory:

1. ``candidates_<field>.parquet``: QLP observations in a cone around the field
   centre for the field's sectors (MAST, one query per field).
2. ``ccd_lookup.parquet``: the camera and CCD of each thinned candidate star
   in every sector (TESScut, one query per star, appended as it goes).
3. ``sample.parquet``: per field and sector, the most populated CCD (and the
   second one in ``second_ccd_sectors``), capped at ``cap_per_ccd_sector``.
4. The light-curve files of the sample, fetched into the cache.

Campaign stars are excluded, so a basis never contains the transits of the
stars it corrects.
"""

import logging
import time
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

import astropy.units as u
import numpy as np
import pandas as pd
from astropy.coordinates import SkyCoord
from astroquery.mast import Observations

from golge.data import mast
from golge.data.cache import fetch_mast_file
from golge.net import EndpointError

_LOG = logging.getLogger(__name__)


def field_candidates(field: Mapping[str, Any], radius_deg: float) -> pd.DataFrame:
    """Return the QLP observations in a field's cone for its sectors."""
    centre = SkyCoord(float(field["ra_deg"]) * u.deg, float(field["dec_deg"]) * u.deg)
    table = Observations.query_criteria(
        coordinates=centre,
        radius=radius_deg * u.deg,
        provenance_name="QLP",
        sequence_number=[int(s) for s in field["sectors"]],
    )
    frame = table.to_pandas() if len(table) else pd.DataFrame()
    if frame.empty:
        return pd.DataFrame(columns=["tic_id", "ra_deg", "dec_deg", "sector", "obsid", "field"])
    return pd.DataFrame(
        {
            "tic_id": pd.to_numeric(frame["target_name"], errors="coerce").astype("Int64"),
            "ra_deg": frame["s_ra"].astype(float),
            "dec_deg": frame["s_dec"].astype(float),
            "sector": frame["sequence_number"].astype(int),
            "obsid": frame["obsid"].astype(str),
            "field": str(field["name"]),
        }
    ).dropna(subset=["tic_id"])


def thin(candidates: pd.DataFrame, n_stars: int, exclude: Iterable[int], seed: int) -> pd.DataFrame:
    """Keep the observations of at most ``n_stars`` random stars not in ``exclude``."""
    banned = {int(t) for t in exclude}
    stars = np.array(sorted({int(t) for t in candidates["tic_id"]} - banned))
    rng = np.random.default_rng(seed)
    kept = set(rng.permutation(stars)[:n_stars].tolist())
    return candidates[candidates["tic_id"].astype(int).isin(kept)]


RATE_LIMIT_STATUS = 429
RATE_LIMIT_WAIT_S = 60.0
RATE_LIMIT_ATTEMPTS = 5


def _placements(star: tuple[int, float, float], pause_s: float) -> pd.DataFrame:
    """Return one star's placements; on HTTP 429 wait and retry (MAST rate limit)."""
    tic, ra, dec = star
    for attempt in range(1, RATE_LIMIT_ATTEMPTS + 1):
        started = time.monotonic()
        try:
            placements = mast.observed_ccds(ra, dec)
            break
        except EndpointError as error:
            if error.status != RATE_LIMIT_STATUS or attempt == RATE_LIMIT_ATTEMPTS:
                raise
            _LOG.warning("MAST rate limit (HTTP 429); waiting %.0f s", RATE_LIMIT_WAIT_S)
            time.sleep(RATE_LIMIT_WAIT_S)
    time.sleep(max(0.0, pause_s - (time.monotonic() - started)))
    return pd.DataFrame(
        [{"tic_id": tic, "sector": s, "camera": c, "ccd": d} for s, c, d in placements]
        or [{"tic_id": tic, "sector": -1, "camera": -1, "ccd": -1}]
    )


def lookup_ccds(stars: pd.DataFrame, path: Path, pause_s: float, threads: int = 1) -> pd.DataFrame:
    """Return (tic_id, sector, camera, ccd) for the stars, querying only new ones.

    Queries run in ``threads`` parallel threads; results are appended to
    ``path`` every 25 stars, so the step resumes.
    """
    from concurrent.futures import ThreadPoolExecutor  # noqa: PLC0415

    columns = ["tic_id", "sector", "camera", "ccd"]
    done = pd.read_parquet(path) if path.is_file() else pd.DataFrame(columns=columns)
    seen = {int(t) for t in done["tic_id"]} if len(done) else set()
    unique = stars.drop_duplicates("tic_id")
    todo = [
        (int(t), float(ra), float(dec))
        for t, ra, dec in zip(
            unique["tic_id"].to_numpy(dtype=int),
            unique["ra_deg"].to_numpy(dtype=float),
            unique["dec_deg"].to_numpy(dtype=float),
            strict=True,
        )
        if int(t) not in seen
    ]
    rows = [done] if len(done) else []
    with ThreadPoolExecutor(max_workers=max(1, threads)) as pool:
        for index, found in enumerate(pool.map(lambda s: _placements(s, pause_s), todo), 1):
            rows.append(found)
            if index % 25 == 0 or index == len(todo):
                pd.concat(rows, ignore_index=True).to_parquet(path, index=False)
    return pd.concat(rows, ignore_index=True) if rows else done


def choose(
    candidates: pd.DataFrame, ccds: pd.DataFrame, field: Mapping[str, Any], cap: int, seed: int
) -> pd.DataFrame:
    """Return the sample rows of one field: per sector the chosen CCDs, capped."""
    merged = candidates.merge(ccds, on=["tic_id", "sector"], how="inner")
    rng = np.random.default_rng(seed)
    rows = []
    for sector in field["sectors"]:
        here = merged[merged["sector"] == int(sector)]
        if here.empty:
            continue
        sizes = here.groupby(["camera", "ccd"]).size().sort_values(ascending=False)
        keep = 2 if int(sector) in {int(s) for s in field["second_ccd_sectors"]} else 1
        for camera, ccd in list(sizes.index[:keep]):
            group = here[(here["camera"] == camera) & (here["ccd"] == ccd)]
            order = rng.permutation(len(group))[:cap]
            rows.append(group.iloc[order])
    return pd.concat(rows, ignore_index=True) if rows else merged.iloc[0:0]


def fetch_sample(sample: pd.DataFrame, pause_s: float, chunk: int = 200) -> pd.DataFrame:
    """Fetch the QLP light curves of the sample; return their cache paths per row."""
    paths: dict[str, str] = {}
    obsids = list(dict.fromkeys(sample["obsid"].astype(str)))
    for start in range(0, len(obsids), chunk):
        part = obsids[start : start + chunk]
        products = mast.light_curve_products(Observations.query_criteria(obsid=part))
        for row in products:
            began = time.monotonic()
            provenance = fetch_mast_file("qlp", str(row["dataURI"]), str(row["productFilename"]))
            paths[str(row["obsID"])] = str(provenance.path)
            time.sleep(max(0.0, pause_s - (time.monotonic() - began)))
        _LOG.info("fetched %d of %d observations", len(paths), len(obsids))
    out = sample.copy()
    out["path"] = out["obsid"].astype(str).map(paths)
    return out


def campaign_tics(directories: Sequence[Path]) -> set[int]:
    """Return the TIC IDs selected in the given campaign directories."""
    tics: set[int] = set()
    for directory in directories:
        path = directory / "selection.parquet"
        if path.is_file():
            selection = pd.read_parquet(path)
            if "selected" in selection:
                selection = selection[selection["selected"]]
            tics |= {int(t) for t in selection["tic_id"]}
    return tics
