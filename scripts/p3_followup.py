# ruff: noqa: E501 - table rows and figure titles are kept on one line each
"""Follow-up of one vetted single event (docs/reports/p3-vetting.md, Part D; configs/exploratory.toml [followup]).

Usage: python scripts/p3_followup.py <TIC>

Writes ``<data>/previews/followup[@<tag>]/<TIC>/`` (the tag is
``GOLGE_PREVIEW_TAG``, which scripts/p3_followup.sh sets to the code's
commit): ``sectors.csv``, ``coverage.csv`` and ``events.csv`` (F1),
``periods_allowed.csv`` (F2, and after the archives, F3), ``archives/`` with
each archive's reply, ``archive_<name>.csv`` per archive, ``prf.csv`` (F4),
``catalogues.csv`` (F5), the arrays behind the figures (golge.followup.arrays:
``posterior_samples.parquet``, ``period_grid.parquet``, ``prf_images.fits``,
``prf_bootstrap.parquet``), ``figures/``, ``ctoi_draft.txt`` (a draft for the
author's review, never submitted), the one-page ``followup.md`` and
``followup.json``, written last. A star whose ``followup.json`` exists is
not followed up again.

Free, public data only: MAST (light curves, TESScut, TIC, PRF models),
HEASARC's sector table, the Gaia archive at ESA, SuperWASP at CERIT, ZTF at
IRSA, ASAS-SN Sky Patrol V3, VizieR at CfA (VSX) and SIMBAD's TAP mirrors. A
service that does not answer is named and its step goes on without it.
Nothing is called a planet; every output carries the label "exploratory,
validation incomplete".
"""

import functools
import json
import logging
import math
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict
from io import StringIO
from itertools import pairwise
from pathlib import Path
from typing import Any

import matplotlib as mpl

mpl.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from astropy import units as u
from astropy.coordinates import SkyCoord
from astropy.io import fits
from astropy.time import Time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import p3_vetting as vet
import record_sector_table
from golge.campaign.eb_candidates import eb_config
from golge.campaign.explore import preview_dir
from golge.campaign.fetch import write_tables
from golge.campaign.store import campaign_dir
from golge.catalog.gaia import gaia_from_config
from golge.catalog.known import known_dir
from golge.catalog.tap import run_query
from golge.catalog.tic import tic_from_config
from golge.config import load_config, search_config_hash
from golge.data import mast
from golge.data.atomic import write_text
from golge.data.cache import fetch_mast_file, fetch_url
from golge.endpoints import endpoint
from golge.followup import archives, arrays, coverage, ctoi, periods, prf
from golge.net import EndpointError, get, network_backoff
from golge.search.stitch import choose_products
from golge.validation.gate import GateError, require_gate, state
from golge.vetting import aliases, catalogues, neighbours, pixels, shape

LABEL = vet.LABEL
RSUN_IN_REARTH = float((1.0 * u.R_sun).to(u.R_earth).value)
RHO_SUN_G_CM3 = shape.RHO_SUN_KG_M3 / 1000.0
GAIA_EPOCH_JYEAR = 2016.0  # Gaia DR3 reference epoch (Gaia DR3 documentation)
MAS_PER_DEG = 3.6e6
TIC_MATCH_ARCSEC = 2.0  # D6: the neighbour's TIC entry lies within 2 arcsec of its Gaia position
LISTED_RANGES = (
    50  # allowed ranges written one by one into followup.json, then only the larger ones
)
MASS_BANDS_DAYS = (
    1.0,
    10.0,
    30.0,
    100.0,
    300.0,
    1000.0,
    3000.0,
)  # read-out bands of F2, not a rule
SPOC_SUFFIXES = ("_lc.fits", "_fast-lc.fits")
_LOG = logging.getLogger("p3_followup")


def cfg_followup() -> dict[str, Any]:
    """Return ``configs/exploratory.toml [followup]``."""
    return dict(load_config("exploratory")["followup"])


def attempt[T](name: str, call: Callable[[], T], failures: dict[str, str]) -> T | None:
    """Return ``call()``, or None with the failure recorded under ``name`` (a service that did not answer)."""
    try:
        return call()
    except (EndpointError, OSError, ValueError, KeyError, RuntimeError) as error:
        failures[name] = f"{type(error).__name__}: {error}"[:500]
        _LOG.warning("%s: %s", name, failures[name])
        return None


# F1: TESS light curves -----------------------------------------------------


def spoc_files(tic: int) -> list[tuple[str, str, str]]:
    """Return the SPOC 2-min and 20-s light-curve files of the star at MAST: (product, URI, name)."""
    from astroquery.mast import Observations  # noqa: PLC0415 - only this step needs it

    found = Observations.query_criteria(
        obs_collection="TESS", target_name=str(tic), dataproduct_type="timeseries"
    )
    if not len(found):
        return []
    products = Observations.get_product_list(found)
    out = []
    for name, uri in zip(products["productFilename"], products["dataURI"], strict=True):
        if str(name).endswith(SPOC_SUFFIXES):
            out.append(
                (
                    "SPOC-20s" if str(name).endswith("_fast-lc.fits") else "SPOC-2min",
                    str(uri),
                    str(name),
                )
            )
    return out


def read_spoc(path: Path, product: str) -> pd.DataFrame:
    """Return a SPOC mission light curve (PDCSAP) as points, normalised by its median."""
    with fits.open(path) as hdul:
        data = hdul["LIGHTCURVE"].data
        header = hdul[0].header
        flux = np.asarray(data["PDCSAP_FLUX"], dtype=float)
        frame = pd.DataFrame(
            {
                "time_btjd": np.asarray(data["TIME"], dtype=float),
                "flux_norm": flux / np.nanmedian(flux),
                "quality": np.asarray(data["QUALITY"]),
                "sector": int(header["SECTOR"]),
                "camera": int(header["CAMERA"]),
                "ccd": int(header["CCD"]),
                "cadence_s": float(hdul["LIGHTCURVE"].header["TIMEDEL"]) * 86400.0,
                "source_product": product,
            }
        )
    finite: pd.DataFrame = frame[np.isfinite(frame["time_btjd"])]
    return finite


def tesscut_points(cut: vet.Cutout, target_px: tuple[float, float], radius: float) -> pd.DataFrame:
    """Return a TESScut light curve through a circular aperture, normalised by its median."""
    mask = neighbours.circle_mask((cut.cube.shape[1], cut.cube.shape[2]), target_px, radius)
    flux = np.nansum(cut.cube[:, mask], axis=1)
    keep = cut.good & np.isfinite(flux)
    flux = flux[keep]
    return pd.DataFrame(
        {
            "time_btjd": cut.time[keep],
            "flux_norm": flux / np.median(flux),
            "quality": 0,
            "sector": cut.sector,
            "cadence_s": float(np.median(np.diff(cut.time))) * 86400.0,
            "source_product": "TESScut",
        }
    )


def sector_dates(failures: dict[str, str]) -> tuple[dict[int, dict[str, str]], str]:
    """Return HEASARC's sector table (every listed sector, future ones included) and its URL."""
    url = endpoint("heasarc", "sector_table")
    page = attempt(
        "HEASARC sector table",
        lambda: get(url, timeout_s=120.0, backoff=network_backoff()),
        failures,
    )
    return (record_sector_table.parse(page.decode("utf-8", errors="replace")) if page else {}), url


def on_silicon(tic: int, ra: float, dec: float) -> pd.DataFrame:
    """Return every sector tess-point puts the star on silicon in, with camera, CCD and pixel."""
    import tess_stars2px  # noqa: PLC0415 - only this step needs it

    found = tess_stars2px.tess_stars2px_function_entry(tic, ra, dec)
    _, _, _, sectors, cams, ccds, cols, rows, _ = found
    table = pd.DataFrame(
        {"sector": sectors, "camera": cams, "ccd": ccds, "column": cols, "row": rows}
    )
    return table[table["sector"] > 0].reset_index(drop=True)


def all_points(  # noqa: PLR0913, PLR0917 - the star, both config tables and where to write
    tic: int,
    ra: float,
    dec: float,
    cfg_v: Mapping[str, Any],
    cfg: Mapping[str, Any],
    out: Path,
    failures: dict[str, str],
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return every TESS light curve of the star as one points table, and the sector table (D2)."""
    hlsp = (
        attempt(
            "MAST HLSP files",
            lambda: [(p, u_, n) for p, u_, n in vet.mast_files(tic)] + tglc_files(tic),
            failures,
        )
        or []
    )
    downloaded = [(p, fetch_mast_file(p, uri, name)) for p, uri, name in hlsp]
    parts = []
    if downloaded:
        _, table, unread = write_tables(tic, downloaded, out / "lightcurves")
        for item in unread:
            failures[f"unreadable {item[:60]}"] = item
        parts.append(
            table.to_pandas()[
                [
                    "time_btjd",
                    "flux_norm",
                    "quality",
                    "sector",
                    "camera",
                    "ccd",
                    "cadence_s",
                    "source_product",
                ]
            ]
        )
    for product, uri, name in attempt("MAST SPOC files", lambda: spoc_files(tic), failures) or []:
        cached = fetch_mast_file(product, uri, name)
        parts.append(read_spoc(cached.path, product))
    points = (
        pd.concat(parts, ignore_index=True)
        if parts
        else pd.DataFrame(
            columns=["time_btjd", "flux_norm", "quality", "sector", "cadence_s", "source_product"]
        )
    )
    ffis = attempt("TESScut sectors", lambda: mast.observed_ccds(ra, dec), failures) or []
    silicon = attempt("tess-point", lambda: on_silicon(tic, ra, dec), failures)
    with_files = set(points["sector"].astype(int)) if len(points) else set()
    for sector, camera, ccd in ffis:
        if sector in with_files:
            continue
        cut = attempt(
            f"TESScut S{sector}",
            functools.partial(vet.tesscut, ra, dec, sector, int(cfg_v["cutout_px"]), tic),
            failures,
        )
        if cut is None:
            continue
        col, row = cut.wcs.world_to_pixel(SkyCoord(ra * u.deg, dec * u.deg))
        lc = tesscut_points(cut, (float(col), float(row)), float(cfg["tesscut_aperture_px"]))
        lc["camera"], lc["ccd"] = camera, ccd
        points = pd.concat([points, lc], ignore_index=True)
    dates, _ = sector_dates(failures)
    sectors = sector_table(points, ffis, silicon, dates)
    return points, sectors


def tglc_files(tic: int) -> list[tuple[str, str, str]]:
    """Return the star's TGLC light-curve files at MAST: (product, URI, name)."""
    observations = mast.product_observations(tic)
    products = mast.light_curve_products(observations) if len(observations) else []
    out = []
    for row in products:
        name = str(row["productFilename"])
        if mast.product_from_filename(name) == "TGLC":
            out.append(("TGLC", str(row["dataURI"]), name))
    return out


def sector_table(
    points: pd.DataFrame,
    ffis: Sequence[tuple[int, int, int]],
    silicon: pd.DataFrame | None,
    dates: Mapping[int, Mapping[str, str]],
) -> pd.DataFrame:
    """Return one row per sector: products, cadence, whether FFIs exist, dates and whether it is past."""
    today = Time.now().iso[:10]
    names: dict[int, dict[str, Any]] = {}
    for s, cam, ccd in ffis:
        names.setdefault(s, {})["ffi"], names[s]["camera"], names[s]["ccd"] = True, cam, ccd
    if silicon is not None:
        for sector, camera, ccd in zip(
            silicon["sector"], silicon["camera"], silicon["ccd"], strict=True
        ):
            entry = names.setdefault(int(sector), {})
            entry.setdefault("camera", int(camera))
            entry.setdefault("ccd", int(ccd))
            entry["tess_point"] = True
    if len(points):
        for key, rows in points.groupby(["sector", "source_product"]):
            s, product = int(str(key[0])), str(key[1])
            entry = names.setdefault(s, {})
            times = np.sort(rows["time_btjd"].to_numpy(dtype=float))
            cadence = float(np.median(np.diff(times))) * 86400.0 if len(times) > 1 else float("nan")
            entry.setdefault("products", []).append(f"{product} ({cadence:.0f} s)")
    rows_out = []
    for s in sorted(names):
        entry, when = names[s], dates.get(s, {})
        rows_out.append(
            {
                "sector": s,
                "camera": entry.get("camera"),
                "ccd": entry.get("ccd"),
                "products": "; ".join(entry.get("products", [])),
                "ffi_at_mast": bool(entry.get("ffi", False)),
                "tess_point": bool(entry.get("tess_point", False)),
                "start": when.get("start", ""),
                "stop": when.get("stop", ""),
                "future": bool(when.get("start", "9999") > today),
            }
        )
    return pd.DataFrame(rows_out)


def scan_all(
    points: pd.DataFrame, t0: float, t14: float, d0: tuple[float, float], cfg: Mapping[str, Any]
) -> tuple[pd.DataFrame, pd.DataFrame, list[tuple[float, float]]]:
    """Return the covered days per light curve, the events found and the covered intervals (D2)."""
    rows, found_events, spans = [], [], []
    step = float(cfg["scan_step_t14"]) * t14
    for key, lc in points.groupby(["sector", "source_product"]):
        s, product = int(str(key[0])), str(key[1])
        series = aliases.Series.of(lc)
        found = coverage.scan(series, t14, float(cfg["scan_step_t14"]))
        hit = coverage.covered(found, d0[0], cfg)
        part = coverage.intervals(found.centre[hit], 0.5 * step)
        spans.extend(part)
        rows.append(
            {
                "sector": s,
                "product": product,
                "first_btjd": float(series.time.min()) if len(series.time) else float("nan"),
                "last_btjd": float(series.time.max()) if len(series.time) else float("nan"),
                "windows": len(found.centre),
                "covered_days": float(sum(b - a for a, b in part)),
                "covered_intervals": len(part),
            }
        )
        ev = coverage.events(found, t0, t14, d0[0], d0[1], cfg)
        if len(ev):
            ev.insert(0, "product", str(product))
            ev.insert(0, "sector", s)
            found_events.append(ev)
    events = pd.concat(found_events, ignore_index=True) if found_events else pd.DataFrame()
    return pd.DataFrame(rows), events, spans


# F3: archives ---------------------------------------------------------------


def wasp(where: SkyCoord, cfg: Mapping[str, Any], raw: Path) -> pd.DataFrame:
    """Return the SuperWASP light curve of the object nearest the target (D4)."""
    base = endpoint("superwasp", "archive")
    params = {
        "ra": f"{where.ra.deg:.6f}",
        "dec": f"{where.dec.deg:+.6f}",
        "radius": f"{float(cfg['wasp_match_arcsec']):.1f}",
        "radiusUnit": "sec",
        "limit": "10",
        "ptsmin": "1",
    }
    page = get(base + "search", params=params, timeout_s=120.0, backoff=network_backoff()).decode(
        "utf-8", errors="replace"
    )
    best, best_sep = None, float("inf")
    for name in archives.wasp_objects(page):
        pos = archives.wasp_position(name)
        if pos is None:
            continue
        sep = float(where.separation(SkyCoord(pos[0] * u.deg, pos[1] * u.deg)).arcsec)
        if sep < best_sep:
            best, best_sep = name, sep
    if best is None or best_sep > float(cfg["wasp_match_arcsec"]):
        return pd.DataFrame(columns=archives.COLUMNS)
    data = get(
        base + "download", params={"object": best}, timeout_s=300.0, backoff=network_backoff()
    )
    (raw / "superwasp.fits").write_bytes(data)
    write_text(
        raw / "superwasp.json",
        json.dumps(
            {
                "object": best,
                "separation_arcsec": best_sep,
                "url": base,
                "retrieved_utc": vet.now(),
            },
            indent=2,
        ),
    )
    return archives.read_wasp(data, where, int(cfg["wasp_tamuz_flag"]))


def ztf(where: SkyCoord, cfg: Mapping[str, Any], raw: Path) -> pd.DataFrame:
    """Return the ZTF light curves of the objects within the match radius (D4)."""
    url = endpoint("ztf_lightcurves", "api")
    radius = float(cfg["archive_match_arcsec"]) / 3600.0
    text = get(
        url,
        params={
            "POS": f"CIRCLE {where.ra.deg:.6f} {where.dec.deg:+.6f} {radius:.6f}",
            "FORMAT": "csv",
        },
        timeout_s=600.0,
        backoff=network_backoff(),
    ).decode("utf-8", errors="replace")
    write_text(raw / "ztf.csv", text)
    write_text(
        raw / "ztf.json",
        json.dumps({"url": url, "radius_deg": radius, "retrieved_utc": vet.now()}, indent=2),
    )
    return (
        archives.read_ztf(text, where, float(cfg["ztf_chi_max"]), float(cfg["ztf_saturation_mag"]))
        if text.strip()
        else pd.DataFrame(columns=archives.COLUMNS)
    )


def asassn(where: SkyCoord, cfg: Mapping[str, Any], raw: Path) -> tuple[pd.DataFrame, int | None]:
    """Return the ASAS-SN Sky Patrol V3 light curve of the nearest star, and its V3 star ID (D4)."""
    base = endpoint("asassn_v3", "api")
    cone = json.loads(
        get(
            base + "stars/cone",
            params={
                "ra": f"{where.ra.deg:.6f}",
                "dec": f"{where.dec.deg:+.6f}",
                "r": f"{float(cfg['archive_match_arcsec']):.1f}",
            },
            timeout_s=120.0,
            backoff=network_backoff(),
        )
    )
    rows = sorted(cone.get("rows", []), key=lambda r: float(r["sep_arcsec"]))
    if not rows:
        return pd.DataFrame(columns=archives.COLUMNS), None
    star = int(rows[0]["star_id"])
    text = get(
        base + f"stars/{star}/lc",
        params={"format": "csv"},
        timeout_s=300.0,
        backoff=network_backoff(),
    ).decode("utf-8", errors="replace")
    write_text(raw / "asassn.csv", text)
    write_text(
        raw / "asassn.json",
        json.dumps(
            {
                "url": base,
                "star": rows[0],
                "serve_id": cone.get("serve_id"),
                "retrieved_utc": vet.now(),
            },
            indent=2,
        ),
    )
    return archives.read_asassn(text), star


def gaia_dr3_epochs(source: int, raw: Path) -> pd.DataFrame:
    """Return Gaia DR3 epoch photometry of a source (empty when it has none) (D4)."""
    from astroquery.gaia import Gaia  # noqa: PLC0415 - only this step needs it

    found = Gaia.load_data(
        ids=[source],
        data_release="Gaia DR3",
        retrieval_type="EPOCH_PHOTOMETRY",
        data_structure="DATAMODEL_STANDARD",
        format="votable",
    )
    tables = [item.to_table().to_pandas() for items in found.values() for item in items]
    table = pd.concat(tables, ignore_index=True) if tables else pd.DataFrame()
    table.to_csv(raw / "gaia_dr3_epochs.csv", index=False)
    return archives.read_gaia(table)


def gaia_dr4_epochs(star: int, raw: Path) -> pd.DataFrame:
    """Return Gaia DR4 G-band epoch photometry served by Sky Patrol V3 for a V3 star (D4)."""
    base = endpoint("asassn_v3", "api")
    text = get(
        base + f"stars/{star}/gaia/photometry",
        params={"format": "csv"},
        timeout_s=300.0,
        backoff=network_backoff(),
    ).decode("utf-8", errors="replace")
    write_text(raw / "gaia_dr4_epochs.csv", text)
    table = pd.read_csv(StringIO(text), comment="#")
    band = table[table["band"].astype(str).str.upper() == "G"] if "band" in table else table
    time_col = next((c for c in ("bjd_tdb_g", "bjd", "g_transit_time") if c in band), None)
    flux_col = next((c for c in ("g_flux", "flux", "g_transit_flux") if c in band), None)
    if time_col is None or flux_col is None:
        msg = f"Gaia DR4 epochs: no G time or flux column in {list(band.columns)[:30]}"
        raise ValueError(msg)
    times = band[time_col].to_numpy(dtype=float)
    btjd = (
        archives.gaia_to_btjd(times) if time_col == "g_transit_time" else times - archives.BTJD_ZERO
    )
    flagged = band["q_g"].to_numpy() != 0 if "q_g" in band else np.zeros(len(band), dtype=bool)
    return archives.points(
        btjd, band[flux_col].to_numpy(dtype=float), "G (DR4)", [("q_g not 0", flagged)]
    )


def fetch_archives(
    where: SkyCoord, source: int, cfg: Mapping[str, Any], raw: Path, failures: dict[str, str]
) -> dict[str, pd.DataFrame]:
    """Return each archive's light curve as read (empty when the archive has no object)."""
    raw.mkdir(parents=True, exist_ok=True)
    out: dict[str, pd.DataFrame] = {}
    found = attempt("SuperWASP", lambda: wasp(where, cfg, raw), failures)
    if found is not None:
        out["SuperWASP"] = found
    found = attempt("ZTF", lambda: ztf(where, cfg, raw), failures)
    if found is not None:
        out["ZTF"] = found
    sky = attempt("ASAS-SN Sky Patrol V3", lambda: asassn(where, cfg, raw), failures)
    if sky is not None:
        out["ASAS-SN"] = sky[0]
        if sky[1] is not None:
            dr4 = attempt(
                "Gaia DR4 epochs (Sky Patrol V3)",
                functools.partial(gaia_dr4_epochs, sky[1], raw),
                failures,
            )
            if dr4 is not None:
                out["Gaia DR4"] = dr4
    found = attempt("Gaia DR3 epochs (ESA)", lambda: gaia_dr3_epochs(source, raw), failures)
    if found is not None:
        out["Gaia DR3"] = found
    return out


def judge(
    grid_p: np.ndarray,
    prep: pd.DataFrame,
    when: tuple[float, float],
    d0: tuple[float, float],
    cfg: Mapping[str, Any],
) -> tuple[periods.Folded, np.ndarray, np.ndarray, np.ndarray]:
    """Return an archive's fold on the grid, and per period: tested, excluded, event found (D4).

    ``when`` is the event's mid-time and T14.
    """
    t0, t14 = when
    folded = periods.fold(
        grid_p,
        prep["time_btjd"].to_numpy(dtype=float),
        prep["flux"].to_numpy(dtype=float),
        prep["sigma"].to_numpy(dtype=float),
        t0,
        t14,
    )
    depth = 1.0 - folded.mean
    tested = folded.count >= int(cfg["archive_min_points"])
    excluded = tested & (d0[0] - depth > float(cfg["cover_sigma"]) * folded.error)
    found = (
        tested
        & (depth / folded.error >= float(cfg["event_snr"]))
        & (np.abs(depth - d0[0]) <= float(cfg["match_sigma"]) * np.hypot(folded.error, d0[1]))
    )
    return folded, tested, excluded, found


# F4: PRF ---------------------------------------------------------------------


def prf_models(camera: int, ccd: int, failures: dict[str, str]) -> list[prf.Model]:
    """Return the 25 PRF models of one CCD (Sector 4 on), kept under ``<data>/cache/prf/``."""
    base = endpoint("tess_prf", "start_s0004") + f"cam{camera}_ccd{ccd}/"
    listing = get(base, timeout_s=120.0, backoff=network_backoff()).decode(
        "utf-8", errors="replace"
    )
    import re  # noqa: PLC0415

    names = sorted(set(re.findall(r'href="([^"]*-prf-\d-\d-row\d+-col\d+\.fits)"', listing)))
    models = []
    for name in names:
        cached = fetch_url("TESS-PRF", base + name)
        with fits.open(cached.path) as hdul:
            header = hdul[0].header
            models.append(
                prf.Model(
                    float(header["CCD_RREF"]),
                    float(header["CCD_CREF"]),
                    np.asarray(hdul[0].data, dtype=float),
                )
            )
    if not models:
        failures["PRF models"] = f"no PRF files listed under {base}"
    return models


def gaia_field(ra: float, dec: float, radius_arcsec: float) -> pd.DataFrame:
    """Return the Gaia DR3 sources of the cutout with proper motions."""
    r = radius_arcsec / 3600.0
    adql = (
        "SELECT source_id, ra, dec, pmra, pmdec, phot_g_mean_mag FROM gaiadr3.gaia_source WHERE 1 = CONTAINS(POINT('ICRS', ra, dec), "  # noqa: S608 - numbers only
        f"CIRCLE('ICRS', {ra:.7f}, {dec:.7f}, {r:.7f}))"
    )
    frame = run_query(gaia_from_config().tap_url, adql).to_pandas()
    frame["source_id"] = frame["source_id"].astype("int64")
    out: pd.DataFrame = frame
    return out


def moved(gaia: pd.DataFrame, btjd: float) -> SkyCoord:
    """Return Gaia DR3 positions moved by their proper motions to a BTJD."""
    years = (
        float(Time(btjd + archives.BTJD_ZERO, format="jd", scale="tdb").jyear) - GAIA_EPOCH_JYEAR
    )
    pmra = gaia["pmra"].fillna(0.0).to_numpy(dtype=float)
    pmdec = gaia["pmdec"].fillna(0.0).to_numpy(dtype=float)
    dec = gaia["dec"].to_numpy(dtype=float) + pmdec * years / MAS_PER_DEG
    ra = gaia["ra"].to_numpy(dtype=float) + pmra * years / MAS_PER_DEG / np.cos(np.radians(dec))
    return SkyCoord(ra * u.deg, dec * u.deg)


def prf_test(  # noqa: PLR0913, PLR0917, PLR0915 - the cutout, the stars and the rule of D5
    cut: vet.Cutout,
    t0: float,
    t14: float,
    target: int,
    neighbour: int,
    cfg_v: Mapping[str, Any],
    cfg: Mapping[str, Any],
    figures: Path,
    failures: dict[str, str],
) -> tuple[pd.DataFrame, dict[str, Any], dict[str, Any] | None]:
    """Run F4 on one cutout: fluxes of every star, the dip's shares, the verdict (D5).

    Also returns the arrays behind its figure (golge.followup.arrays): the
    images, the fitted models and residuals, and the bootstrap draws.
    """
    with fits.open(cut.path) as hdul:
        camera = int(hdul[0].header.get("CAMERA", hdul[1].header.get("CAMERA", 0)))
        ccd = int(hdul[0].header.get("CCD", hdul[1].header.get("CCD", 0)))
    models = prf_models(camera, ccd, failures)
    if not models:
        return pd.DataFrame(), {"verdict": "not decided", "reason": "no PRF models"}, None
    shape_ = (cut.cube.shape[1], cut.cube.shape[2])
    half = 0.5 * max(shape_) + float(cfg["prf_margin_px"])
    centre = cut.wcs.pixel_to_world((shape_[1] - 1) / 2.0, (shape_[0] - 1) / 2.0)
    field = gaia_field(
        float(centre.ra.deg), float(centre.dec.deg), half * cut.arcsec_per_px * math.sqrt(2.0)
    )
    g_target = float(field.loc[field["source_id"] == target, "phot_g_mean_mag"].iloc[0])
    cols, rows = cut.wcs.world_to_pixel(moved(field, t0))
    field["col"], field["row"] = np.asarray(cols, dtype=float), np.asarray(rows, dtype=float)
    margin = float(cfg["prf_margin_px"])
    on = (field["col"].between(-0.5 - margin, shape_[1] - 0.5 + margin)) & (
        field["row"].between(-0.5 - margin, shape_[0] - 0.5 + margin)
    )
    bright = field["phot_g_mean_mag"] <= g_target + float(cfg["prf_delta_g"])
    keep = field[(on & bright) | field["source_id"].isin([target, neighbour])].copy()
    keep["order"] = np.where(
        keep["source_id"] == target, 0, np.where(keep["source_id"] == neighbour, 1, 2)
    )
    keep = keep.sort_values(["order", "phot_g_mean_mag"]).reset_index(drop=True)
    t_col, t_row = (
        float(keep["col"].to_numpy(dtype=float)[0]),
        float(keep["row"].to_numpy(dtype=float)[0]),
    )
    model = prf.interpolate(models, cut.origin[1] + t_row, cut.origin[0] + t_col)
    inside, outside = pixels.event_masks(cut.time, cut.good, t0, t14, cfg_v)
    out_image = np.nanmean(cut.cube[outside], axis=0)
    in_image = np.nanmean(cut.cube[inside], axis=0)
    weight = 1.0 / (np.nanvar(cut.cube[outside], axis=0, ddof=1) / max(int(outside.sum()), 1))
    mask = prf.central_mask(shape_, (t_col, t_row), int(cfg["prf_fit_px"]))
    positions = list(zip(keep["col"], keep["row"], strict=True))
    shift = prf.fit_shift(out_image, weight, model, positions, mask, float(cfg["prf_max_shift_px"]))

    def drops(
        a: np.ndarray, b: np.ndarray, delta: tuple[float, float] = (0.0, 0.0)
    ) -> tuple[np.ndarray, prf.Fit, prf.Fit]:
        stars = [
            prf.render(model, shape_, c + shift[0] + delta[0], r + shift[1] + delta[1])
            for c, r in positions
        ]
        fit_out, fit_in = (
            prf.fit_fluxes(a, weight, stars, mask),
            prf.fit_fluxes(b, weight, stars, mask),
        )
        return fit_out.fluxes - fit_in.fluxes, fit_out, fit_in

    drop, fit_out, fit_in = drops(out_image, in_image)
    s_t, s_n, total = prf.shares(drop)
    rng = np.random.default_rng(int(cfg_v["fit_seed"]))
    in_idx, out_idx = np.flatnonzero(inside), np.flatnonzero(outside)
    boot_t, boot_total = [], []
    for _ in range(pixels.BOOTSTRAP_DRAWS):
        a = np.nanmean(cut.cube[rng.choice(out_idx, len(out_idx))], axis=0)
        b = np.nanmean(cut.cube[rng.choice(in_idx, len(in_idx))], axis=0)
        d, _, _ = drops(a, b)
        st, _, tot = prf.shares(d)
        boot_t.append(st)
        boot_total.append(tot)
    sigma_boot = float(np.nanstd(boot_t, ddof=1))
    step = float(cfg["prf_shift_test_px"])
    moved_shares = [
        prf.shares(drops(out_image, in_image, delta)[0])[0]
        for delta in ((step, 0.0), (-step, 0.0), (0.0, step), (0.0, -step))
    ]
    sigma_sys = float(np.nanmax(np.abs(np.asarray(moved_shares) - s_t)))
    sigma = float(np.hypot(sigma_boot, sigma_sys))
    total_error = float(np.nanstd(boot_total, ddof=1))
    verdict = prf.verdict(s_t, sigma, total, total_error, cfg)
    stars = [prf.render(model, shape_, c + shift[0], r + shift[1]) for c, r in positions]
    saved = {
        "images": arrays.prf_images(
            out_image, in_image, stars, (fit_out, fit_in), mask=mask, weight=weight
        ),
        "header": {
            "SHIFTCOL": float(shift[0]),
            "SHIFTROW": float(shift[1]),
            "SHARETGT": float(s_t),
            "SHARENBR": float(s_n),
            "SIGMA": sigma,
            "DROPTOT": float(total),
            "NSTARS": len(keep),
            "CAMERA": camera,
            "CCD": ccd,
        },
        "bootstrap": (boot_t, boot_total),
    }
    keep["flux_out"], keep["flux_in"], keep["drop"] = fit_out.fluxes, fit_in.fluxes, drop
    keep["own_depth"] = np.divide(
        drop, fit_out.fluxes, out=np.full(len(drop), np.nan), where=fit_out.fluxes > 0
    )
    figure_prf(
        figures / "f4_prf.png",
        cut,
        (out_image, in_image),
        model,
        keep,
        (shift, fit_out.background),
        shape_,
        mask,
    )
    numbers = {
        "camera": camera,
        "ccd": ccd,
        "stars_fitted": len(keep),
        "shift_px": shift,
        "share_target": s_t,
        "share_neighbour": s_n,
        "sigma_bootstrap": sigma_boot,
        "sigma_shift": sigma_sys,
        "sigma": sigma,
        "drop_total": total,
        "drop_total_error": total_error,
        "chi2_reduced_out": fit_out.chi2_reduced,
        "chi2_reduced_in": fit_in.chi2_reduced,
        "background_out": fit_out.background,
        "verdict": verdict,
        "cutout": cut.path,
    }
    return keep, numbers, saved


# F5: catalogues of both stars -------------------------------------------------


def gaia_rows(table: str, columns: str, ids: Sequence[int]) -> pd.DataFrame:
    """Return the rows of a Gaia DR3 table for the given sources."""
    adql = f"SELECT {columns} FROM gaiadr3.{table} WHERE source_id IN ({', '.join(str(int(i)) for i in ids)})"  # noqa: S608 - names from this module, numbers only
    frame: pd.DataFrame = run_query(gaia_from_config().tap_url, adql).to_pandas()
    return frame


def both_catalogues(
    stars: Mapping[str, tuple[int, float, float]],
    tic_cone: pd.DataFrame,
    cfg: Mapping[str, Any],
    failures: dict[str, str],
) -> pd.DataFrame:
    """Return every catalogue entry of the target and the neighbour (D6)."""
    radius = float(cfg["star_match_arcsec"])
    rows: list[dict[str, Any]] = []
    ids = [s[0] for s in stars.values()]
    for name, (source, ra, dec) in stars.items():
        here = SkyCoord(ra * u.deg, dec * u.deg)
        found = attempt(
            f"SIMBAD ({name})",
            functools.partial(vet.simbad_cone, ra, dec, radius, ("tap_cds", "tap_cfa", "tap_idia")),
            failures,
        )
        if found is not None:
            objects, paths, url = found
            for o in objects.itertuples(index=False):
                parent = catalogues.simbad_parent(str(o.otype), paths)
                rows.append(
                    {
                        "star": name,
                        "catalogue": "SIMBAD",
                        "entry": str(o.main_id),
                        "detail": f"otype {o.otype} ({parent})",
                        "source": url,
                    }
                )
        vsx = attempt(
            f"VSX ({name})", functools.partial(vet.vsx_cone, ra, dec, radius, eb_config()), failures
        )
        if vsx is not None:
            rows.extend(
                {
                    "star": name,
                    "catalogue": "VSX",
                    "entry": str(v.Name),
                    "detail": f"type {v.Type}, period {v.Period}",
                    "source": "VizieR CfA B/vsx/vsx",
                }
                for v in vsx[0].itertuples(index=False)
            )
        tics = tic_cone.copy()
        sep = here.separation(
            SkyCoord(tics["ra"].to_numpy() * u.deg, tics["dec"].to_numpy() * u.deg)
        ).arcsec
        tic = (
            int(tics.iloc[int(np.argmin(sep))]["ID"])
            if len(tics) and np.min(sep) <= TIC_MATCH_ARCSEC
            else None
        )
        rows.append(
            {
                "star": name,
                "catalogue": "TIC",
                "entry": str(tic),
                "detail": f"nearest TIC within 2 arcsec of Gaia DR3 {source}",
                "source": "MAST TIC v8.2",
            }
        )
        ebs = pd.read_parquet(known_dir() / "tess_ebs.parquet")
        hit = ebs[pd.to_numeric(ebs["tess_id"], errors="coerce") == tic] if tic else ebs.iloc[0:0]
        rows.extend(
            {
                "star": name,
                "catalogue": "tess_ebs",
                "entry": str(e.tess_id),
                "detail": f"period {getattr(e, 'period', '')}",
                "source": "local tess_ebs (Prsa et al. 2022)",
            }
            for e in hit.itertuples(index=False)
        )
    for table, columns in (
        (
            "vari_summary",
            "source_id, in_vari_classification_result, in_vari_eclipsing_binary, in_vari_planetary_transit",
        ),
        ("vari_classifier_result", "source_id, classifier_name, best_class_name, best_class_score"),
        ("nss_two_body_orbit", "source_id, nss_solution_type, period, eccentricity"),
        ("nss_acceleration_astro", "source_id, nss_solution_type"),
        ("nss_non_linear_spectro", "source_id, nss_solution_type"),
        ("nss_vim_fl", "source_id, nss_solution_type"),
        (
            "gaia_source",
            "source_id, ruwe, non_single_star, ipd_frac_multi_peak, ipd_gof_harmonic_amplitude, phot_variable_flag",
        ),
    ):
        gaia_found = attempt(
            f"Gaia DR3 {table}", functools.partial(gaia_rows, table, columns, ids), failures
        )
        if gaia_found is None:
            continue
        for r in gaia_found.to_dict("records"):
            name = next(k for k, v in stars.items() if v[0] == int(r["source_id"]))
            detail = ", ".join(f"{k} {v}" for k, v in r.items() if k != "source_id")
            rows.append(
                {
                    "star": name,
                    "catalogue": f"Gaia DR3 {table}",
                    "entry": f"Gaia DR3 {int(r['source_id'])}",
                    "detail": detail,
                    "source": gaia_from_config().tap_url,
                }
            )
    return pd.DataFrame(rows, columns=["star", "catalogue", "entry", "detail", "source"])


# F6: the draft row and the gate -------------------------------------------------


def gate_state() -> str:
    """Return the validation gate's state as the export path reads it (CONVENTIONS: no export before it passes)."""
    if bool(load_config("validation").get("provisional", True)):
        return "refused: the gate sample is not frozen (configs/validation.toml)"
    record = campaign_dir("validation") / "gate_record.json"
    fold = (
        json.loads(record.read_text(encoding="utf-8"))["state"]["fold_sha256"]
        if record.is_file()
        else ""
    )
    try:
        require_gate(record, state(Path(__file__).resolve().parents[1], search_config_hash(), fold))
    except (GateError, OSError, RuntimeError, ValueError) as error:
        return f"refused: {error}"
    return "passed for the current state"


def draft_row(  # noqa: PLR0913, PLR0917 - the fit, the depth, the star and the gate
    tic: int,
    fit: shape.ShapeResult,
    d0: tuple[float, float],
    radius: tuple[float, float],
    gate: str,
    cfg: Mapping[str, Any],
) -> str:
    """Return the draft ExoFOP row with its warnings (D7)."""
    p = fit.percentiles

    def mid(name: str, scale: float = 1.0) -> tuple[float, float]:
        lo, med, hi = p[name]
        return med * scale, 0.5 * (hi - lo) * scale

    t0, t14, b, k = mid("t0"), mid("t14_days", 24.0), mid("b"), mid("k")
    dens = mid("rho", RHO_SUN_G_CM3)
    radius_earth = (
        k[0] * radius[0] * RSUN_IN_REARTH,
        k[0] * radius[0] * RSUN_IN_REARTH * float(np.hypot(k[1] / k[0], radius[1] / radius[0])),
    )
    values = {
        "target": f"TIC{tic}.nn",
        "flag": "newctoi",
        "epoch": ctoi.cell(t0[0] + archives.BTJD_ZERO, 5),
        "epoch_unc": ctoi.cell(t0[1], 5),
        "depth": ctoi.cell(d0[0] * 1e6, 0),
        "depth_unc": ctoi.cell(d0[1] * 1e6, 0),
        "duration": ctoi.cell(t14[0], 3),
        "duration_unc": ctoi.cell(t14[1], 3),
        "imp": ctoi.cell(b[0], 3),
        "imp_unc": ctoi.cell(b[1], 3),
        "r_planet": ctoi.cell(k[0], 4),
        "r_planet_err": ctoi.cell(k[1], 4),
        "radius": ctoi.cell(radius_earth[0], 2),
        "radius_unc": ctoi.cell(radius_earth[1], 2),
        "dens": ctoi.cell(dens[0], 3),
        "dens_unc": ctoi.cell(dens[1], 3),
        "tag": "YYYYMMDD_username_description_nnnnn",
        "prop_period": "0",
        "notes": f"Single transit TESS S85, period unknown; {LABEL}",
    }
    header = [
        "DRAFT for review by the author. NOT SUBMITTED; nothing here submits anything.",
        f"Label: {LABEL}. No planet is named; the period is unknown (one transit).",
        f"Validation gate (CONVENTIONS: no candidate may be exported before it passes): {gate}.",
        "ExoFOP (guidelines for community candidates, read 2026-12-19): a newctoi needs a published, refereed paper URL",
        "(column paper, empty here), and a TESS cTOI is considered only with period, epoch, depth and duration all above zero.",
        "Columns: ExoFOP templates/params_planet_YYYYMMDD_001.txt (read 2026-12-19). target: choose the next free TIC<id>.nn on ExoFOP.",
        "epoch: BJD_TDB; depth: ppm (window depth, docs/reports/p3-vetting.md Part B); duration: hours; dens: fitted stellar density, g/cm3.",
    ]
    return ctoi.draft([str(c) for c in cfg["ctoi_columns"]], values, header)


# figures ----------------------------------------------------------------------


def figure_coverage(  # noqa: PLR0913, PLR0917 - one figure and what it shows
    path: Path,
    tic: int,
    points: pd.DataFrame,
    spans: Sequence[tuple[float, float]],
    events: pd.DataFrame,
    t0: float,
) -> None:
    """Write every TESS light curve with its covered times and the events found."""
    groups = list(points.groupby(["sector", "source_product"]))
    fig, axes = plt.subplots(len(groups), 1, figsize=(12, 1.8 * len(groups) + 1), squeeze=False)
    for ax, ((s, product), rows) in zip(axes[:, 0], groups, strict=True):
        lc = rows[rows["quality"] == 0]
        ax.plot(lc["time_btjd"], lc["flux_norm"], ".", ms=1, color="k")
        lo, hi = float(lc["time_btjd"].min()), float(lc["time_btjd"].max())
        for a, b in spans:
            if b >= lo and a <= hi:
                ax.axvspan(a, b, color="tab:green", alpha=0.08, lw=0)
        if lo <= t0 <= hi:
            ax.axvline(t0, color="tab:red", lw=1)
        if len(events):
            here = events[(events["sector"] == s) & (events["product"] == product)]
            for e in here.itertuples(index=False):
                ax.axvline(
                    e.time_btjd, color="tab:orange" if e.matches else "tab:blue", lw=1, ls="--"
                )
        ax.set_ylabel(f"S{s}\n{product}", fontsize=7)
        ax.tick_params(labelsize=7)
    axes[-1, 0].set_xlabel("BTJD")
    fig.suptitle(
        f"TIC {tic}: F1 every TESS light curve; green covered, red the event, orange a matching event, blue another; {LABEL}",
        fontsize=9,
    )
    fig.tight_layout()
    fig.savefig(path, dpi=100)
    plt.close(fig)


def figure_periods(
    path: Path,
    tic: int,
    grid_p: np.ndarray,
    excluded: Mapping[str, np.ndarray],
    samples: np.ndarray,
) -> None:
    """Write the posterior of the period with what each data set excludes."""
    fig, (top, bottom) = plt.subplots(2, 1, figsize=(11, 6.5), sharex=True, height_ratios=[2, 1])
    bins = np.geomspace(grid_p[0], grid_p[-1], 200)
    top.hist(samples, bins=bins, color="0.6", label="posterior (T14, b, TIC density)")
    allowed = ~np.logical_or.reduce(list(excluded.values()))
    idx = np.clip(np.searchsorted(grid_p, samples), 0, len(grid_p) - 1)
    top.hist(samples[allowed[idx]], bins=bins, color="tab:red", label="allowed by every data set")
    top.set_xscale("log")
    top.legend(fontsize=8)
    for i, (name, mask) in enumerate(excluded.items()):
        bottom.fill_between(grid_p, i, i + 0.8, where=mask, color="0.3", step="mid")
        bottom.text(grid_p[0], i + 0.4, f" {name}", va="center", fontsize=7, color="tab:blue")
    bottom.set_yticks([])
    bottom.set_xlabel("period (days)")
    bottom.set_title("excluded periods (dark)", fontsize=8)
    fig.suptitle(f"TIC {tic}: F2/F3 periods; {LABEL}", fontsize=10)
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


def figure_archive(  # noqa: PLR0913, PLR0917 - one figure and what it shows
    path: Path,
    tic: int,
    name: str,
    grid_p: np.ndarray,
    folded: periods.Folded,
    prepared: pd.DataFrame,
    d0: float,
    best: float | None,
    t0: float,
    t14: float,
) -> None:
    """Write one archive's depth over error against period, and its fold at one allowed period."""
    fig, (left, right) = plt.subplots(1, 2, figsize=(13, 4.5))
    snr = (1.0 - folded.mean) / folded.error
    left.plot(grid_p, snr, lw=0.3, color="k")
    left.axhline(0.0, color="0.5", lw=0.5)
    left.plot(grid_p, d0 / folded.error, lw=0.3, color="tab:red", label=f"{1e3 * d0:.1f} ppt event")
    left.set_xscale("log")
    left.set_xlabel("period (days)")
    left.set_ylabel("in-transit depth / error")
    left.legend(fontsize=8)
    if best is not None and len(prepared):
        phase = ((prepared["time_btjd"].to_numpy() - t0 + 0.5 * best) % best) - 0.5 * best
        near = np.abs(phase) <= 5.0 * t14
        right.plot(24.0 * phase[near], prepared["flux"].to_numpy()[near], ".", ms=2, color="k")
        right.axvspan(-12.0 * t14, 12.0 * t14, color="tab:red", alpha=0.1)
        right.set_xlabel(f"hours from predicted transit, P = {best:.4f} d")
    right.set_ylabel("relative flux")
    fig.suptitle(f"TIC {tic}: F3 {name}; {LABEL}", fontsize=10)
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


def figure_prf(  # noqa: PLR0913, PLR0917 - one figure and what it shows
    path: Path,
    cut: vet.Cutout,
    images: tuple[np.ndarray, np.ndarray],
    model: np.ndarray,
    stars: pd.DataFrame,
    placed: tuple[tuple[float, float], float],
    shape_: tuple[int, int],
    mask: np.ndarray,
) -> None:
    """Write the PRF fit: data, residual, and the out-minus-in difference with its model."""
    out_image, in_image = images
    shift, background = placed
    rendered = [
        prf.render(model, shape_, c + shift[0], r + shift[1])
        for c, r in zip(stars["col"], stars["row"], strict=True)
    ]
    model_out = sum(f * s for f, s in zip(stars["flux_out"], rendered, strict=True))
    model_drop = sum(f * s for f, s in zip(stars["drop"], rendered, strict=True))
    panels = (
        (out_image, "out of event"),
        (np.where(mask, out_image - model_out - background, np.nan), "residual (fit region)"),
        (out_image - in_image, "out minus in"),
        (np.where(mask, model_drop, np.nan), "model of out minus in (fit region)"),
    )
    fig, axes = plt.subplots(1, 4, figsize=(18, 4.6))
    for ax, (image, title) in zip(axes, panels, strict=True):
        shown = ax.imshow(image, origin="lower", cmap="viridis")
        fig.colorbar(shown, ax=ax, fraction=0.046)
        ax.scatter(
            stars["col"][2:] + shift[0],
            stars["row"][2:] + shift[1],
            s=12,
            facecolors="none",
            edgecolors="white",
        )
        ax.scatter(
            [stars["col"][0] + shift[0]],
            [stars["row"][0] + shift[1]],
            marker="x",
            color="red",
            s=60,
        )
        ax.scatter(
            [stars["col"][1] + shift[0]],
            [stars["row"][1] + shift[1]],
            marker="+",
            color="orange",
            s=80,
        )
        ax.set_xlim(-0.5, shape_[1] - 0.5)
        ax.set_ylim(-0.5, shape_[0] - 0.5)
        ax.set_title(title, fontsize=9)
    fig.suptitle(
        f"F4 PRF fit, S{cut.sector}: red x target, orange + neighbour; {LABEL}", fontsize=10
    )
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


# one star ---------------------------------------------------------------------


def run(tic: int) -> dict[str, Any]:  # noqa: PLR0915 - the steps in their pre-registered order
    """Run F1 to F6 on one star and write its outputs; return the summary."""
    cfg_v, cfg = vet.cfg_vetting(), cfg_followup()
    out = preview_dir("followup") / str(tic)
    if (out / "followup.json").is_file():
        done: dict[str, Any] = json.loads((out / "followup.json").read_text(encoding="utf-8"))
        return done
    figures = out / "figures"
    figures.mkdir(parents=True, exist_ok=True)
    began = time.time()
    failures: dict[str, str] = {}

    tce, table_path = vet.find_tce(tic)
    row = vet.tic_row(tic)
    ra, dec = float(row["ra"]), float(row["dec"])
    gaia = vet.gaia_cone(ra, dec, float(cfg_v["neighbour_arcsec"]))
    target_source, matched_by = vet.dr3_source(row, gaia)
    table = neighbours.neighbour_table(
        gaia, target_source, float(tce["depth"]), float(cfg_v["max_needed_depth"])
    )
    open_ = table[~table["ruled_out"].astype(bool)]
    neighbour = int((open_ if len(open_) else table).iloc[0]["source_id"])
    own = gaia[gaia["source_id"] == target_source].iloc[0]
    other = gaia[gaia["source_id"] == neighbour].iloc[0]

    points, sectors = all_points(tic, ra, dec, cfg_v, cfg, out, failures)
    sectors.to_csv(out / "sectors.csv", index=False)
    if points.empty:
        msg = f"TIC {tic}: no TESS light curve could be read"
        raise SystemExit(msg)
    segments = pd.DataFrame(
        {"sector": points["sector"], "source_product": points["source_product"]}
    ).drop_duplicates()
    priority = [*load_config("search")["stitch"]["priority"], "SPOC-2min", "SPOC-20s", "TESScut"]
    products = {int(k): str(v) for k, v in choose_products(segments, priority).items()}
    star = vet.Star(
        tic, row, tce, str(table_path), vet.campaign_of(table_path), points, products, "MAST"
    )
    star.events = vet.events_of(star)
    event = star.events[0]

    fit_input = vet.fit_star(star)
    data = vet.fit_data(star, event, float(tce["duration_days"]), cfg_v)
    fit = shape.fit(
        data, fit_input, {"t0_btjd": event.t0, "duration_days": float(tce["duration_days"])}, cfg_v
    )
    t0 = fit.percentiles["t0"][1]
    t14 = float(tce["duration_days"])
    d0 = vet.event_depth(vet.product_points(star, event.sector, event.product), t0, t14)
    vet.figure_fit(
        figures / "f2_fit.png",
        tic,
        event,
        data,
        fit,
        f"refit of T3; T14 {24 * fit.percentiles['t14_days'][1]:.2f} h",
    )

    coverage_table, events, spans = scan_all(points, t0, t14, d0, cfg)
    coverage_table.to_csv(out / "coverage.csv", index=False)
    events.to_csv(out / "events.csv", index=False)
    figure_coverage(figures / "f1_coverage.png", tic, points, spans, events, t0)
    matching = events[events["matches"]] if len(events) else events

    where = SkyCoord(float(own["ra"]) * u.deg, float(own["dec"]) * u.deg)
    raw_archives = fetch_archives(where, target_source, cfg, out / "archives", failures)
    cleaned = {
        name: archives.clean(t, d0[0], float(cfg["archive_outlier_sigma"]))
        for name, t in raw_archives.items()
    }
    prepared = {name: archives.prepare(t, t14) for name, t in cleaned.items()}
    restored = {name: archives.prepare(t, t14, removed_too=True) for name, t in cleaned.items()}
    times = [
        points["time_btjd"].to_numpy(dtype=float),
        *(p["time_btjd"].to_numpy(dtype=float) for p in prepared.values()),
    ]
    span = float(max(np.max(np.abs(t - t0)) for t in times if len(t)))
    grid_p = periods.grid(
        float(cfg_v["period_min_days"]),
        float(cfg_v["period_max_days"]),
        t14,
        span,
        float(cfg["grid_t14_fraction"]),
    )
    pad = 0.5 * float(np.log(grid_p[1] / grid_p[0]))
    samples = fit.samples["period"]
    arrays.write_samples(out, fit.samples)
    excluded = {"TESS": periods.exclude(grid_p, t0, spans, pad)}
    judged: dict[str, dict[str, np.ndarray]] = {
        "tested": {},
        "found": {},
        "depth": {},
        "error": {},
    }
    ranges_tess = periods.allowed_ranges(grid_p, excluded["TESS"], samples)

    archive_rows: list[dict[str, Any]] = []
    archive_numbers: dict[str, dict[str, Any]] = {}
    tess_allowed = ~excluded["TESS"]
    tess_mass = max(periods.sample_mass(grid_p, tess_allowed, samples), 1e-12)
    for name, prep in prepared.items():
        cleaned[name].to_csv(out / f"archive_{name.replace(' ', '_')}_cuts.csv", index=False)
        info = {**archives.summary(prep), "cuts": archives.cut_counts(cleaned[name])}
        if prep.empty:
            archive_numbers[name] = {**info, "note": "no good points"}
            continue
        folded, tested, excl_kept, found_kept = judge(grid_p, prep, (t0, t14), d0, cfg)
        _, _, excl_all, found_all = judge(grid_p, restored[name], (t0, t14), d0, cfg)
        excl = excl_kept & excl_all
        found = found_kept & found_all
        depth = 1.0 - folded.mean
        snr = depth / folded.error
        excluded[name] = excl
        judged["tested"][name], judged["found"][name] = tested, found
        judged["depth"][name], judged["error"][name] = depth, folded.error
        use = tess_allowed & tested
        limit = float(np.nanmedian(3.0 * folded.error[use])) if use.any() else float("nan")
        mass_excluded = periods.sample_mass(grid_p, excl & tess_allowed, samples) / tess_mass
        check = {
            "excluded_only_without_removed_points": int(
                (excl_kept & ~excl_all & tess_allowed).sum()
            ),
            "mass_excluded_only_without_removed_points": periods.sample_mass(
                grid_p, excl_kept & ~excl_all & tess_allowed, samples
            )
            / tess_mass,
            "excluded_only_with_removed_points": int((excl_all & ~excl_kept & tess_allowed).sum()),
            "found_only_without_removed_points": int(
                (found_kept & ~found_all & tess_allowed).sum()
            ),
            "found_only_with_removed_points": int((found_all & ~found_kept & tess_allowed).sum()),
        }
        best_idx = int(np.nanargmax(np.where(use, snr, -np.inf))) if use.any() else None
        archive_numbers[name] = {
            **info,
            "grid_periods_tested_tess_allowed": int(use.sum()),
            "detection_limit_3sigma_ppt": 1e3 * limit,
            "share_tess_allowed_mass_excluded": mass_excluded,
            "events_found": int((found & tess_allowed).sum()),
            "best_period_days": float(grid_p[best_idx]) if best_idx is not None else None,
            "best_snr": float(snr[best_idx]) if best_idx is not None else None,
            "check": check,
        }
        figure_archive(
            figures / f"f3_{name.replace(' ', '_')}.png",
            tic,
            name,
            grid_p,
            folded,
            prep,
            d0[0],
            float(grid_p[best_idx]) if best_idx is not None else None,
            t0,
            t14,
        )
        hits = np.flatnonzero(found & tess_allowed)
        archive_rows.extend(
            {
                "archive": name,
                "period_days": float(grid_p[i]),
                "depth_ppt": 1e3 * float(depth[i]),
                "error_ppt": 1e3 * float(folded.error[i]),
                "points": int(folded.count[i]),
            }
            for i in hits[:500]
        )
        prep.to_csv(out / f"archive_{name.replace(' ', '_')}.csv", index=False)
    pd.DataFrame(
        archive_rows, columns=["archive", "period_days", "depth_ppt", "error_ppt", "points"]
    ).to_csv(out / "archive_events.csv", index=False)
    arrays.write_grid(out, arrays.grid_table(grid_p, excluded, **judged))
    all_excluded = np.logical_or.reduce(list(excluded.values()))
    ranges_all = periods.allowed_ranges(grid_p, all_excluded, samples)
    for frame, name in (
        (ranges_tess, "periods_allowed_tess.csv"),
        (ranges_all, "periods_allowed.csv"),
    ):
        frame["implied_t14_hours_b0"] = (
            24.0
            * shape.implied_t14_days(
                fit_input.rho_solar,
                np.sqrt(
                    (frame["period_min_days"] * frame["period_max_days"]).to_numpy(dtype=float)
                ),
                fit.percentiles["k"][1],
            )
            if len(frame)
            else []
        )
        frame.to_csv(out / name, index=False)
    figure_periods(figures / "f2_periods.png", tic, grid_p, excluded, samples)

    cut = vet.tesscut(ra, dec, event.sector, int(cfg_v["cutout_px"]), tic)
    prf_table, prf_numbers, prf_saved = prf_test(
        cut, t0, t14, target_source, neighbour, cfg_v, cfg, figures, failures
    )
    prf_table.to_csv(out / "prf.csv", index=False)
    if prf_saved is not None:
        arrays.write_prf(out, prf_saved["images"], prf_saved["header"])
        arrays.write_bootstrap(out, *prf_saved["bootstrap"])

    tic_cone = (
        tic_from_config().region(ra, dec, float(cfg_v["neighbour_arcsec"]) / 3600.0).to_pandas()
    )
    cats = both_catalogues(
        {
            "target": (target_source, float(own["ra"]), float(own["dec"])),
            "neighbour": (neighbour, float(other["ra"]), float(other["dec"])),
        },
        tic_cone,
        cfg,
        failures,
    )
    cats.to_csv(out / "catalogues.csv", index=False)

    gate = gate_state()
    radius = (fit_input.radius_rsun, fit_input.radius_error_rsun)
    write_text(out / "ctoi_draft.txt", draft_row(tic, fit, d0, radius, gate, cfg))

    big = (
        ranges_all[ranges_all["mass_allowed"] >= float(cfg["report_mass"])]
        if len(ranges_all)
        else ranges_all
    )
    small = ranges_all[~ranges_all.index.isin(big.index)] if len(ranges_all) else ranges_all
    allowed_mass = periods.sample_mass(grid_p, ~all_excluded, samples)
    bands = [
        {
            "period_min_days": lo,
            "period_max_days": hi,
            "mass_allowed": periods.sample_mass(
                grid_p, ~all_excluded & (grid_p >= lo) & (grid_p < hi), samples
            )
            / allowed_mass
            if allowed_mass > 0
            else float("nan"),
        }
        for lo, hi in pairwise(MASS_BANDS_DAYS)
    ]
    summary = {
        "label": LABEL,
        "tic_id": tic,
        "tce": tce,
        "triage_table": str(table_path),
        "gaia_dr3_target": target_source,
        "gaia_dr3_matched_by": matched_by,
        "gaia_dr3_neighbour": neighbour,
        "neighbour_separation_arcsec": float(other["separation_arcsec"]),
        "neighbour_delta_g": float(other["phot_g_mean_mag"] - own["phot_g_mean_mag"]),
        "event": {
            "t0_btjd": fit.percentiles["t0"],
            "t14_days": fit.percentiles["t14_days"],
            "t14_window_days": t14,
            "depth": d0,
            "sector": event.sector,
            "product": event.product,
        },
        "fit": {
            "percentiles": fit.percentiles,
            "grazing_probability": fit.grazing_probability,
            "radius_rjup_p2_5": fit.radius_rjup_p2_5,
            "star": asdict(fit_input),
        },
        "F1": {
            "sectors": len(sectors),
            "sectors_with_data": int(sectors["products"].astype(bool).sum()),
            "future_sectors": sectors.loc[sectors["future"], "sector"].astype(int).tolist(),
            # The union of the light curves' covered intervals: TESS-SPOC and QLP of one
            # sector cover the same days (the sum counted them once per product).
            "covered_days": coverage.union_days(spans),
            "events_found": len(events),
            "events_matching": len(matching),
        },
        "F2": {
            "grid_periods": len(grid_p),
            "span_days": span,
            "posterior_samples": len(samples),
            "mass_excluded_by_tess": 1.0 - periods.sample_mass(grid_p, tess_allowed, samples),
            "ranges_tess": len(ranges_tess),
            "ranges_allowed": len(ranges_all),
            "small_ranges": {
                "below_mass": float(cfg["report_mass"]),
                "count": len(small),
                "mass_allowed": float(small["mass_allowed"].sum()) if len(small) else 0.0,
            },
            "allowed_mass_by_band": bands,
            "ranges": ranges_all.to_dict("records")
            if len(ranges_all) <= LISTED_RANGES
            else big.to_dict("records"),
        },
        "F3": archive_numbers,
        "F3_mass_excluded_total": 1.0 - periods.sample_mass(grid_p, ~all_excluded, samples),
        "F4": prf_numbers,
        "F5_entries": len(cats),
        "gate": gate,
        "not_reached": failures,
        "code": preview_dir("followup").name,
        "written_utc": vet.now(),
        "run_s": round(time.time() - began, 1),
    }
    write_text(out / "followup.md", page(summary, sectors, matching, big, cats))
    write_text(out / "followup.json", json.dumps(vet.plain(summary), indent=2, default=str))
    return summary


def page(
    s: Mapping[str, Any],
    sectors: pd.DataFrame,
    matching: pd.DataFrame,
    ranges: pd.DataFrame,
    cats: pd.DataFrame,
) -> str:
    """Return the one-page summary."""
    ev, f1, f2, f4 = s["event"], s["F1"], s["F2"], s["F4"]
    lines = [
        f"# TIC {s['tic_id']}: follow-up ({s['label']})",
        "",
        f"Pre-registered: docs/reports/p3-vetting.md, Part D. Code {s['code']}. Written {s['written_utc']}. No planet is named; nothing is submitted.",
        "",
        f"- **Event:** BTJD {ev['t0_btjd'][1]:.4f} (S{ev['sector']}, {ev['product']}), window depth {1e3 * ev['depth'][0]:.2f} ± {1e3 * ev['depth'][1]:.2f} ppt at the event's T14 of {24 * ev['t14_window_days']:.2f} h (refit T14 {24 * ev['t14_days'][1]:.2f} h).",
        f"- **F1, TESS:** {f1['sectors_with_data']} sectors with data of {f1['sectors']} listed; {f1['covered_days']:.1f} days covered; other events found: {f1['events_found']}, matching: {f1['events_matching']}. Future sectors: {', '.join(map(str, f1['future_sectors'])) or 'none'}.",
        f"- **F2, periods:** TESS excludes {100 * f2['mass_excluded_by_tess']:.1f} % of the posterior mass; with the archives {100 * s['F3_mass_excluded_total']:.1f} %.",
        f"- **F4, PRF:** target share {f4.get('share_target', float('nan')):.2f} ± {f4.get('sigma', float('nan')):.2f}, neighbour {f4.get('share_neighbour', float('nan')):.2f}: **{f4.get('verdict')}**.",
        f"- **F5:** {s['F5_entries']} catalogue rows for the two stars (catalogues.csv).",
        f"- **Gate:** {s['gate']}. The ExoFOP draft (ctoi_draft.txt) is for review only.",
        "",
        "| Allowed period range (d) | Mass among allowed | T14 at b = 0 (h) |",
        "|---|---|---|",
    ]
    lines += [
        f"| {r['period_min_days']:.2f} to {r['period_max_days']:.2f} | {100 * r['mass_allowed']:.1f} % | {r.get('implied_t14_hours_b0', float('nan')):.1f} |"
        for r in ranges.to_dict("records")[:15]
    ]
    small = f2["small_ranges"]
    if small["count"]:
        lines.append(
            f"| {small['count']} ranges under {100 * small['below_mass']:.0f} % each, together | {100 * small['mass_allowed']:.1f} % | |"
        )
    lines += [
        "",
        "| Period band (d) | Mass among allowed |",
        "|---|---|",
        *(
            f"| {b['period_min_days']:g} to {b['period_max_days']:g} | {100 * b['mass_allowed']:.1f} % |"
            for b in f2["allowed_mass_by_band"]
        ),
    ]
    lines += [
        "",
        "| Archive | Points | Span (BTJD) | 3-sigma limit (ppt) | TESS-allowed mass it excludes | Events |",
        "|---|---|---|---|---|---|",
    ]
    for name, a in s["F3"].items():
        if not a.get("points", 0):
            served = sum(a.get("cuts", {}).values())
            why = "no point kept by the cuts" if served else "no epoch photometry served"
            lines.append(f"| {name} | 0 | | | | {why} |")
            continue
        lines.append(
            f"| {name} | {a.get('points', 0)} | {a.get('first_btjd', float('nan')):.0f} to {a.get('last_btjd', float('nan')):.0f} | {a.get('detection_limit_3sigma_ppt', float('nan')):.1f} | {100 * a.get('share_tess_allowed_mass_excluded', float('nan')):.1f} % | {a.get('events_found', 0)} |"
        )
    lines += [
        "",
        "Points removed (D9: documented cuts, then the outlier rule), and the check: TESS-allowed grid periods excluded or with an event found only without the removed points, and only with them. Only periods both folds agree on count.",
        "",
        "| Archive | Served | Kept | Removed by | Excluded only without / only with | Events only without / only with |",
        "|---|---|---|---|---|---|",
    ]
    for name, a in s["F3"].items():
        cuts = dict(a.get("cuts", {}))
        kept = cuts.pop("kept", 0)
        removed = "; ".join(f"{k}: {v}" for k, v in cuts.items()) or "none"
        c = a.get("check", {})
        lines.append(
            f"| {name} | {kept + sum(cuts.values())} | {kept} | {removed} | {c.get('excluded_only_without_removed_points', '')} / {c.get('excluded_only_with_removed_points', '')} | {c.get('found_only_without_removed_points', '')} / {c.get('found_only_with_removed_points', '')} |"
        )
    if len(matching):
        lines += [
            "",
            "Matching events (read the figure before anything else):",
            *(
                f"- S{sector} {product}: BTJD {t:.3f}, {1e3 * d:.2f} ppt ({snr:.1f} sigma)"
                for sector, product, t, d, snr in zip(
                    matching["sector"],
                    matching["product"],
                    matching["time_btjd"].to_numpy(dtype=float),
                    matching["depth"].to_numpy(dtype=float),
                    matching["snr"].to_numpy(dtype=float),
                    strict=True,
                )
            ),
        ]
    if s["not_reached"]:
        lines += [
            "",
            "Not reached: " + "; ".join(f"{k} ({v[:300]})" for k, v in s["not_reached"].items()),
        ]
    lines += [
        "",
        f"Sectors: sectors.csv ({len(sectors)} rows); catalogue entries: catalogues.csv ({len(cats)} rows); every number in followup.json.",
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    """Follow up one star given by its TIC."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if len(sys.argv) != 2 or not sys.argv[1].isdigit():  # noqa: PLR2004 - one argument
        msg = "usage: python scripts/p3_followup.py <TIC>"
        raise SystemExit(msg)
    tic = int(sys.argv[1])
    s = run(tic)
    print(
        f"TIC {tic}: F1 {s['F1']['events_matching']} matching events; F2/F3 {100 * s['F3_mass_excluded_total']:.1f} % of the period mass excluded; F4 {s['F4'].get('verdict')} -> {preview_dir('followup') / str(tic)}"
    )


if __name__ == "__main__":
    main()
