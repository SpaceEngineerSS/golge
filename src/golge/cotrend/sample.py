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

import functools
import logging
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

import astropy.units as u
import numpy as np
import pandas as pd
from astropy.coordinates import SkyCoord
from astropy.table import Table
from astroquery.mast import Observations

from golge.config import load_config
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


def _products(obsids: list[str]) -> Table:
    """Return the light-curve product rows of MAST observations."""
    return mast.light_curve_products(Observations.query_criteria(obsid=obsids))


def _with_retries[T](query: Callable[[], T]) -> T:
    """Run a MAST query, retrying after a pause (``runtime.toml [cotrend]``)."""
    cfg = load_config("runtime")["cotrend"]
    attempts, pause = int(cfg["query_attempts"]), float(cfg["query_retry_pause_s"])
    for attempt in range(1, attempts + 1):
        try:
            return query()
        except (EndpointError, ConnectionError, TimeoutError) as error:
            if attempt == attempts:
                raise
            _LOG.warning(
                "MAST query failed (%s); retry %d of %d in %.0f s",
                error,
                attempt,
                attempts - 1,
                pause,
            )
            time.sleep(pause)
    msg = "unreachable"
    raise AssertionError(msg)


def _fetch_obsids(
    obsids: Sequence[str], pause_s: float, threads: int, chunk: int = 200
) -> dict[str, str]:
    """Fetch the light curves of MAST observations; return the cache path per obsid.

    Product queries go to MAST in chunks, paced at ``pause_s``. The files are
    fetched in ``threads`` threads by ``fetch_mast_file`` (AWS copy first;
    MAST fallbacks paced there), so only the query rate touches MAST.
    """
    from concurrent.futures import ThreadPoolExecutor  # noqa: PLC0415

    paths: dict[str, str] = {}
    unique = list(dict.fromkeys(str(o) for o in obsids))
    for start in range(0, len(unique), chunk):
        began = time.monotonic()
        part = unique[start : start + chunk]
        products = _with_retries(functools.partial(_products, part))
        rows = [(str(r["obsID"]), str(r["dataURI"]), str(r["productFilename"])) for r in products]
        with ThreadPoolExecutor(max_workers=max(1, threads)) as pool:
            done = pool.map(lambda r: (r[0], fetch_mast_file("qlp", r[1], r[2]).path), rows)
            paths.update({obsid: str(path) for obsid, path in done})
        _LOG.info("fetched %d of %d observations", len(paths), len(unique))
        time.sleep(max(0.0, pause_s - (time.monotonic() - began)))
    return paths


def fetch_sample(sample: pd.DataFrame, pause_s: float, threads: int = 1) -> pd.DataFrame:
    """Fetch the QLP light curves of the sample; return their cache paths per row."""
    paths = _fetch_obsids(list(sample["obsid"].astype(str)), pause_s, threads)
    out = sample.copy()
    out["path"] = out["obsid"].astype(str).map(paths)
    return out


HEADER_COLUMNS = ["tic_id", "sector", "camera", "ccd", "obsid", "tmag"]


def _header_placement(path: str) -> tuple[int, int, int, int, float]:
    """Return (TICID, SECTOR, CAMERA, CCD, TESSMAG) from a QLP light curve's primary header.

    TESSMAG is NaN when the header lacks it.
    """
    from astropy.io import fits  # noqa: PLC0415

    header = fits.getheader(path, 0)
    tmag = float(header.get("TESSMAG", float("nan")))
    placement = (int(header["TICID"]), int(header["SECTOR"]), int(header["CAMERA"]))
    return (*placement, int(header["CCD"]), tmag)


def header_ccds(rows: pd.DataFrame, path: Path, pause_s: float, threads: int = 1) -> pd.DataFrame:
    """Return (tic_id, sector, camera, ccd) of observations from their light-curve headers.

    ``rows`` holds tic_id, sector and obsid. Each observation's file is
    fetched (it is needed anyway if the star is chosen) and its primary
    header gives the CCD QLP extracted it on; this replaces the TESScut
    lookup of ``lookup_ccds`` (identical on all 9,056 stage 1 sample files,
    2026-11-04). Observations without a light curve get camera = ccd = -1.
    Results are appended to ``path``, so the step resumes; the table also
    keeps each header's TESSMAG (ADR 0005 test stars are binned by it).
    """
    done = pd.read_parquet(path) if path.is_file() else pd.DataFrame(columns=HEADER_COLUMNS)
    seen = set(done["obsid"].astype(str)) if len(done) else set()
    todo = rows[~rows["obsid"].astype(str).isin(seen)].drop_duplicates("obsid")
    found = []
    if len(todo):
        files = _fetch_obsids(list(todo["obsid"].astype(str)), pause_s, threads)
        for want_tic, want_sector, raw_obsid in zip(
            todo["tic_id"].to_numpy(dtype=int),
            todo["sector"].to_numpy(dtype=int),
            todo["obsid"].astype(str),
            strict=True,
        ):
            obsid = str(raw_obsid)
            camera = ccd = -1
            tmag = float("nan")
            if obsid in files:
                tic, sector, camera, ccd, tmag = _header_placement(files[obsid])
                if (tic, sector) != (int(want_tic), int(want_sector)):
                    msg = f"obsid {obsid}: header TIC {tic} sector {sector} != the query's"
                    raise ValueError(msg)
            found.append(
                {
                    "tic_id": int(want_tic),
                    "sector": int(want_sector),
                    "camera": camera,
                    "ccd": ccd,
                    "obsid": obsid,
                    "tmag": tmag,
                }
            )
    table = pd.concat([done, pd.DataFrame(found, columns=HEADER_COLUMNS)], ignore_index=True)
    if found:
        partial = path.with_name(path.name + ".partial")
        table.to_parquet(partial, index=False)
        partial.replace(path)
    wanted = set(rows["obsid"].astype(str))
    return table[table["obsid"].astype(str).isin(wanted)][["tic_id", "sector", "camera", "ccd"]]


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


def placed_candidates(candidates: pd.DataFrame, placements: pd.DataFrame) -> pd.DataFrame:
    """Return the candidate observations with the camera and CCD of their placement."""
    merged = candidates.merge(
        placements[["tic_id", "sector", "camera", "ccd"]].drop_duplicates(["tic_id", "sector"]),
        on=["tic_id", "sector"],
        how="inner",
    )
    return merged[merged["camera"] >= 0]


def extend_sample(current: pd.DataFrame, placed: pd.DataFrame, cap: int, seed: int) -> pd.DataFrame:
    """Add random placed stars to each CCD-sector of ``current`` until it holds ``cap``.

    ``current`` is the stage 1 sample (one row per star-sector, with sector,
    camera, ccd and tic_id); ``placed`` the candidate observations with their
    CCD (``placed_candidates``). Every stage 1 row is kept; the added stars
    of a CCD-sector are a seeded random draw from the placed stars of that
    CCD-sector not already in it (ADR 0004, extended minimum-N study).
    """
    rng = np.random.default_rng(seed)
    keys = ["sector", "camera", "ccd"]
    columns = list(current.columns.drop("path", errors="ignore"))
    rows = [current[columns]]
    groups = sorted(current.groupby(keys), key=lambda kv: tuple(int(str(v)) for v in kv[0]))
    for key, group in groups:
        sector, camera, ccd = (int(str(v)) for v in key)
        here = placed[
            (placed["sector"] == sector) & (placed["camera"] == camera) & (placed["ccd"] == ccd)
        ].drop_duplicates("tic_id")
        pool = here[~here["tic_id"].isin(set(group["tic_id"]))].sort_values("tic_id")
        need = max(0, cap - len(group))
        pick = rng.permutation(len(pool))[:need]
        rows.append(pool.iloc[np.sort(pick)][columns])
    return pd.concat(rows, ignore_index=True)
