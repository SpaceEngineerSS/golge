# ruff: noqa: E501 - table rows and figure titles are kept on one line each
"""Vetting of triage survivors (docs/reports/p3-vetting.md, Part A; configs/exploratory.toml [vetting]).

Usage: python scripts/p3_vetting.py <TIC> [<TIC>...]

Runs the pre-registered tests T1 to T6 and the verdict of A3 on each star and
writes ``<data>/previews/vetting[@<tag>]/<TIC>/`` (the tag is
``GOLGE_PREVIEW_TAG``, which scripts/p3_vetting.sh sets to the code's commit):

- ``table.csv``: one row per test and event, with the result and its reason;
- ``figures/``: difference images with the stars of the field, per-pixel
  light curves, the fit of each event, the period list of a duo, the
  aperture curve of T5;
- ``neighbours.csv``, ``periods.csv``, ``catalogues.csv``: the tables behind
  T2, T4 and T6;
- ``vetting.md``: one page; ``vetting.json``: every number and verdict with
  the provenance of each catalogue and product, written last. A star whose
  ``vetting.json`` exists is not vetted again.

The events are read from the newest triage table that lists the star; the
light curves from the campaign that holds them, or from MAST. Only free,
public services: MAST (light curves, TESScut, TIC), the Gaia archive at ESA,
VizieR at CfA (VSX), SIMBAD's TAP mirrors. Nothing in a campaign, its triage
or the search changes, and no threshold. Every output carries the label
"exploratory, validation incomplete"; nothing is called a planet.
"""

import json
import logging
import math
import sys
import time
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from io import StringIO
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
from astropy.wcs import WCS
from astropy.wcs.utils import proj_plane_pixel_scales

sys.path.insert(0, str(Path(__file__).resolve().parent))

import p3_eb_candidates as eb_script
from golge.campaign.eb_candidates import eb_config
from golge.campaign.explore import preview_dir
from golge.campaign.fetch import write_tables
from golge.catalog import claret
from golge.catalog.gaia import gaia_from_config, match_dr2_to_dr3
from golge.catalog.tap import run_query
from golge.catalog.tic import tic_from_config
from golge.config import load_config
from golge.data import mast
from golge.data.atomic import write_text
from golge.data.cache import fetch_mast_file
from golge.endpoints import endpoint
from golge.net import EndpointError, get, network_backoff
from golge.paths import data_dir
from golge.search.stitch import choose_products
from golge.validation.limb_darkening import (
    ClaretModel,
    GridModel,
    LimbDarkeningError,
    star_parameters,
)
from golge.vetting import aliases, catalogues, neighbours, pixels, shape

LABEL = "exploratory, validation incomplete"
TRIAGE = Path("triage") / "triage_tces.csv"
TESSCUT_ATTEMPTS = 3
TESSCUT_PAUSE_S = 60.0
EDGE = -0.5  # pixel centres are integers: a pixel spans -0.5 to +0.5
PIXEL_GRID = 7  # per-pixel light curves of the central 7 x 7
LD_FALLBACK = (0.4, 0.2, 1.0)  # u1, u2 and a wide prior when the TIC has no Teff or log g
_LOG = logging.getLogger("p3_vetting")


@dataclass
class Event:
    """One event of the TCE: its time, the sector it falls in, the product searched there."""

    index: int
    t0: float
    sector: int
    product: str


@dataclass
class Star:
    """What the tests read about one star."""

    tic: int
    row: dict[str, Any]
    tce: dict[str, Any]
    triage_table: str
    campaign: str
    points: pd.DataFrame
    products: dict[int, str]
    lightcurve_source: str
    events: list[Event] = field(default_factory=list)


def cfg_vetting() -> dict[str, Any]:
    """Return ``configs/exploratory.toml [vetting]``."""
    return dict(load_config("exploratory")["vetting"])


def number(value: Any) -> float:  # noqa: ANN401 - a catalogue cell
    """Return a float, NaN for a masked or empty cell."""
    try:
        out = float(value)
    except (TypeError, ValueError):
        return float("nan")
    return out if np.isfinite(out) else float("nan")


def plain(value: Any) -> Any:  # noqa: ANN401 - anything json.dumps meets
    """Return a JSON-safe value: numpy scalars as Python ones, NaN as None."""
    if isinstance(value, dict):
        return {str(k): plain(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [plain(v) for v in value]
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


# --- events and light curves -------------------------------------------------


def find_tce(tic: int) -> tuple[dict[str, Any], Path]:
    """Return the star's TCE from the newest triage table that lists it.

    The surviving TCE of highest SNR; a star with none surviving is vetted on
    its TCE of highest SNR, and the table says so.
    """
    previews = data_dir() / "previews"
    tables = sorted(
        [
            *previews.glob(f"campaign-*/{TRIAGE.as_posix()}"),
            *previews.glob(f"campaign-*@*/{TRIAGE.as_posix()}"),
        ],
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for path in tables:
        frame = pd.read_csv(path)
        rows = frame[frame["tic_id"].astype("int64") == tic]
        if rows.empty:
            continue
        kept = rows[rows["survives"].astype(str) == "True"] if "survives" in rows else rows
        chosen = (kept if not kept.empty else rows).sort_values("snr", ascending=False).iloc[0]
        tce: dict[str, Any] = {
            str(k): (None if pd.isna(v) else v) for k, v in chosen.to_dict().items()
        }
        tce["survives_triage"] = not kept.empty
        return tce, path
    msg = f"TIC {tic}: no triage table under {previews} lists it"
    raise SystemExit(msg)


def campaign_of(table: Path) -> str:
    """Return the campaign name of a triage table (``campaign-20@tag`` -> ``campaign-20``)."""
    return table.parent.parent.name.split("@", 1)[0]


def mast_files(tic: int) -> list[tuple[str, str, str]]:
    """Return the star's QLP and TESS-SPOC light-curve files at MAST: (product, data URI, name)."""
    observations = mast.product_observations(tic)
    products = mast.light_curve_products(observations) if len(observations) else []
    out = []
    for row in products:
        name = str(row["productFilename"])
        product = mast.product_from_filename(name)
        if product in {"QLP", "TESS-SPOC"}:
            out.append((product, str(row["dataURI"]), name))
    return out


def load_lightcurves(tic: int, campaign: str, out: Path) -> tuple[pd.DataFrame, pd.DataFrame, str]:
    """Return the star's points and segments: the campaign's tables, else fetched from MAST."""
    root = data_dir() / "campaigns" / campaign / "lightcurves"
    points_path, segments_path = (
        root / f"tic{tic}_points.parquet",
        root / f"tic{tic}_segments.parquet",
    )
    if points_path.is_file() and segments_path.is_file():
        return pd.read_parquet(points_path), pd.read_parquet(segments_path), str(root)
    target = out / "lightcurves"
    downloaded = [(p, fetch_mast_file(p, uri, name)) for p, uri, name in mast_files(tic)]
    segments, points, failures = write_tables(tic, downloaded, target)
    for failure in failures:
        _LOG.warning("TIC %d: %s", tic, failure)
    return points.to_pandas(), segments.to_pandas(), f"MAST, written to {target}"


def events_of(star: Star) -> list[Event]:
    """Return the TCE's events with the sector and the searched product of each."""
    times = [float(star.tce["t0_btjd"])]
    if star.tce.get("t0_2_btjd") is not None:
        times.append(float(star.tce["t0_2_btjd"]))
    out = []
    for i, t0 in enumerate(times):
        apart = (star.points["time_btjd"] - t0).abs()
        sector = int(star.points["sector"].to_numpy()[int(np.argmin(apart.to_numpy()))])
        out.append(Event(i + 1, t0, sector, star.products.get(sector, "")))
    return out


def product_points(star: Star, sector: int, product: str) -> pd.DataFrame:
    """Return one product's points in one sector."""
    p = star.points
    return p[(p["sector"] == sector) & (p["source_product"] == product)]


def searched_points(star: Star) -> pd.DataFrame:
    """Return, for every sector with data of either product, the points of the product searched there."""
    p = star.points
    keep = np.zeros(len(p), dtype=bool)
    for sector, product in star.products.items():
        keep |= ((p["sector"] == sector) & (p["source_product"] == product)).to_numpy()
    return p[keep]


def event_depth(points: pd.DataFrame, t0: float, t14: float) -> tuple[float, float]:
    """Return the depth at an event and its error, measured as the period windows are."""
    if points.empty:
        return float("nan"), float("nan")
    found = aliases.window(aliases.Series.of(points), t0, t14)
    return (float("nan"), float("nan")) if found is None else (found.depth, found.error)


# --- catalogues --------------------------------------------------------------


def tic_row(tic: int) -> dict[str, Any]:
    """Return the star's TIC v8.2 row."""
    table = tic_from_config().fetch_by_ids([tic])
    if not len(table):
        msg = f"TIC {tic}: not in the TIC"
        raise SystemExit(msg)
    return {name: table[name][0] for name in table.colnames}


def gaia_cone(ra: float, dec: float, radius_arcsec: float) -> pd.DataFrame:
    """Return the Gaia DR3 sources within a radius, with separation, RUWE and the variability flags."""
    r = radius_arcsec / 3600.0
    adql = (
        "SELECT source_id, ra, dec, phot_g_mean_mag, ruwe, non_single_star, phot_variable_flag, "  # noqa: S608 - numbers only, no outside text
        f"DISTANCE(POINT('ICRS', ra, dec), POINT('ICRS', {ra:.7f}, {dec:.7f})) * 3600 AS separation_arcsec "
        "FROM gaiadr3.gaia_source WHERE 1 = CONTAINS(POINT('ICRS', ra, dec), "
        f"CIRCLE('ICRS', {ra:.7f}, {dec:.7f}, {r:.7f}))"
    )
    frame = run_query(gaia_from_config().tap_url, adql).to_pandas()
    frame["source_id"] = frame["source_id"].astype("int64")
    ordered: pd.DataFrame = frame.sort_values("separation_arcsec").reset_index(drop=True)
    return ordered


def gaia_variability(source_ids: Sequence[int]) -> pd.DataFrame:
    """Return the ``gaiadr3.vari_summary`` rows of the given sources."""
    if not source_ids:
        return pd.DataFrame(columns=["source_id", "in_vari_eclipsing_binary"])
    ids = ", ".join(str(int(s)) for s in source_ids)
    adql = (
        "SELECT source_id, in_vari_classification_result, in_vari_eclipsing_binary, "  # noqa: S608 - numbers only, no outside text
        "in_vari_planetary_transit, in_vari_rotation_modulation, in_vari_ms_oscillator, "
        "in_vari_short_timescale, in_vari_long_period_variable "
        f"FROM gaiadr3.vari_summary WHERE source_id IN ({ids})"
    )
    found: pd.DataFrame = run_query(gaia_from_config().tap_url, adql).to_pandas()
    return found


def simbad_cone(
    ra: float, dec: float, radius_arcsec: float, keys: Sequence[str] = ("tap_cfa", "tap_idia")
) -> tuple[pd.DataFrame, dict[str, str], str]:
    """Return the SIMBAD objects within a radius, the object-type paths and the mirror used.

    The mirrors in the order of ``keys`` (``configs/endpoints.toml [simbad]``);
    an EndpointError when none answers.
    """
    r = radius_arcsec / 3600.0
    cone = (
        "SELECT main_id, otype, ra, dec FROM basic WHERE 1 = CONTAINS(POINT('ICRS', ra, dec), "  # noqa: S608 - numbers only, no outside text
        f"CIRCLE('ICRS', {ra:.7f}, {dec:.7f}, {r:.7f}))"
    )
    errors = []
    for key in keys:
        url = endpoint("simbad", key)
        try:
            objects = run_query(url, cone).to_pandas()
            types = run_query(url, "SELECT otype, path FROM otypedef").to_pandas()
        except EndpointError as error:
            errors.append(f"{url}: {error}")
            continue
        paths = {str(t).strip(): str(p) for t, p in zip(types["otype"], types["path"], strict=True)}
        return objects, paths, url
    reasons = "; ".join(errors)
    raise EndpointError(endpoint("simbad", keys[0]), None, reasons)


def vsx_cone(
    ra: float, dec: float, radius_arcsec: float, cfg: Mapping[str, Any]
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Return the VSX stars within a radius from VizieR at CfA, with the request's provenance."""
    url = endpoint("vizier", "asu_tsv")
    params = {
        "-source": str(cfg["vsx_table"]),
        "-c": f"{ra:.6f} {dec:+.6f}",
        "-c.rs": f"{radius_arcsec:.1f}",
        "-out": eb_script.VSX_COLUMNS,
        "-out.max": "unlimited",
    }
    body = get(url, params=params, timeout_s=300.0, backoff=network_backoff())
    record = {"source_url": url, "params": params, "retrieved_utc": now()}
    lines = [
        line
        for line in body.decode("utf-8", errors="replace").splitlines()
        if line.strip() and not line.startswith("#")
    ]
    if len(lines) < 3:  # noqa: PLR2004 - header, units and dashes: no rows
        return pd.DataFrame(columns=eb_script.VSX_COLUMNS.split(",")), record
    frame = pd.read_csv(StringIO("\n".join([lines[0], *lines[3:]])), sep="\t", dtype=str)
    frame.columns = [c.strip() for c in frame.columns]
    return frame.apply(lambda col: col.str.strip()), record


def now() -> str:
    """Return the time in UTC, to the second."""
    return datetime.now(UTC).isoformat(timespec="seconds")


def catalogue_entries(  # noqa: C901, PLR0915 - six catalogues, one rule
    star: Star,
    gaia: pd.DataFrame,
    target_source: int,
    tic_stars: Sequence[tuple[int, float, float]],
    cfg: Mapping[str, Any],
) -> tuple[list[catalogues.Entry], list[str], dict[str, Any]]:
    """Return the T6 entries within ``catalogue_arcsec``, the services not reached and the provenance."""
    radius = float(cfg["catalogue_arcsec"])
    ra, dec = float(star.row["ra"]), float(star.row["dec"])
    here = SkyCoord(ra * u.deg, dec * u.deg)
    entries: list[catalogues.Entry] = []
    unreached: list[str] = []
    provenance: dict[str, Any] = {}

    def apart(e_ra: float, e_dec: float) -> float:
        return float(here.separation(SkyCoord(e_ra * u.deg, e_dec * u.deg)).arcsec)

    stars = pd.DataFrame({"tic_id": [star.tic], "ra_deg": [ra], "dec_deg": [dec]})
    matched, used = eb_script.known_matches(stars, radius)
    provenance["known_tables"] = used
    for item in matched[0]:
        table = item.split(" ", 1)[0]
        kind = catalogues.ECLIPSING if table == "tess_ebs" else catalogues.LISTED
        entries.append(catalogues.Entry(table, item, kind, "(TIC)" in item, float("nan")))

    eb_cfg = eb_config()
    try:
        vsx, record = vsx_cone(ra, dec, radius, eb_cfg)
        provenance["vsx"] = {**record, "rows": len(vsx)}
        for r in vsx.itertuples(index=False):
            e_ra, e_dec = number(r.RAJ2000), number(r.DEJ2000)
            if not (np.isfinite(e_ra) and np.isfinite(e_dec)):
                continue
            kind = catalogues.vsx_kind(str(r.Type), eb_cfg["vsx_eclipsing_types"])
            on = catalogues.nearest_is_target((e_ra, e_dec), tic_stars, star.tic)
            entries.append(
                catalogues.Entry(
                    "VSX",
                    str(r.Name),
                    kind,
                    on,
                    apart(e_ra, e_dec),
                    f"type {r.Type}, period {r.Period}",
                )
            )
    except (EndpointError, OSError, ValueError) as error:
        unreached.append("VSX")
        provenance["vsx"] = {"error": str(error)}

    near = gaia[gaia["separation_arcsec"] <= radius]
    try:
        vari = gaia_variability([int(s) for s in near["source_id"]])
        provenance["gaia_vari_summary"] = {
            "source_url": gaia_from_config().tap_url,
            "rows": len(vari),
            "retrieved_utc": now(),
        }
        sep = dict(zip(near["source_id"].astype("int64"), near["separation_arcsec"], strict=True))
        for r in vari.itertuples(index=False):
            source = int(str(r.source_id))
            flags = [
                name
                for name in vari.columns
                if name.startswith("in_vari_") and str(getattr(r, name)).lower() == "true"
            ]
            entries.append(
                catalogues.Entry(
                    "Gaia DR3 vari_summary",
                    f"Gaia DR3 {source}",
                    catalogues.gaia_kind(r.in_vari_eclipsing_binary),
                    source == target_source,
                    float(sep.get(source, np.nan)),
                    ", ".join(flags),
                )
            )
    except EndpointError as error:
        unreached.append("Gaia DR3 variability")
        provenance["gaia_vari_summary"] = {"error": str(error)}

    try:
        objects, paths, url = simbad_cone(ra, dec, radius)
        provenance["simbad"] = {"source_url": url, "rows": len(objects), "retrieved_utc": now()}
        variable = [str(v) for v in cfg["simbad_variable_types"]]
        for r in objects.itertuples(index=False):
            e_ra, e_dec = number(r.ra), number(r.dec)
            if not (np.isfinite(e_ra) and np.isfinite(e_dec)):
                continue
            kind = catalogues.simbad_kind(str(r.otype), paths, variable)
            on = catalogues.nearest_is_target((e_ra, e_dec), tic_stars, star.tic)
            entries.append(
                catalogues.Entry(
                    "SIMBAD", str(r.main_id), kind, on, apart(e_ra, e_dec), f"otype {r.otype}"
                )
            )
    except EndpointError as error:
        unreached.append("SIMBAD")
        provenance["simbad"] = {"error": str(error)}
    return entries, unreached, provenance


def dr3_source(row: Mapping[str, Any], gaia: pd.DataFrame) -> tuple[int, str]:
    """Return the target's Gaia DR3 source and how it was found.

    The TIC v8.2 ``GAIA`` column holds a Gaia DR2 identifier: its DR3
    counterpart is the nearest in ``gaiadr3.dr2_neighbourhood``
    (``golge.catalog.gaia.match_dr2_to_dr3``), when it lies in the cone.
    Otherwise the DR3 source nearest the TIC position.
    """
    dr2 = number(row.get("GAIA"))
    if np.isfinite(dr2):
        found = match_dr2_to_dr3(gaia_from_config(), [int(dr2)])
        if len(found) and int(found["dr3_source_id"][0]) in set(gaia["source_id"]):
            return int(found["dr3_source_id"][0]), f"Gaia DR2 {int(dr2)} via dr2_neighbourhood"
    return int(gaia.iloc[0]["source_id"]), "nearest Gaia DR3 source to the TIC position"


# --- pixels ------------------------------------------------------------------


@dataclass
class Cutout:
    """A TESScut cube of one sector, background removed, and where the stars fall on it."""

    sector: int
    time: np.ndarray
    good: np.ndarray
    cube: np.ndarray
    wcs: WCS
    origin: tuple[int, int]
    arcsec_per_px: float
    path: str


BACKGROUND_SHARE = 1.0 / 3.0  # the faintest third of the pixels (time median) gives the background


def remove_background(cube: np.ndarray) -> np.ndarray:
    """Return the cube less, per cadence, the median of its faintest pixels.

    Harmless when the flux is already background-subtracted: that median is
    then near zero.
    """
    level = np.nanmedian(cube, axis=0)
    faint = level <= np.nanquantile(level, BACKGROUND_SHARE)
    background = np.nanmedian(cube[:, faint], axis=1)
    return np.asarray(cube - background[:, None, None])


def tesscut(ra: float, dec: float, sector: int, size: int, tic: int) -> Cutout:
    """Return the TESScut cube of one sector, kept under ``<data>/cache/tesscut/``."""
    from astroquery.mast import Tesscut  # noqa: PLC0415 - only this step needs it

    path = data_dir() / "cache" / "tesscut" / f"tic{tic}_s{sector:04d}_{size}px.fits"
    if not path.is_file():
        coord = SkyCoord(ra * u.deg, dec * u.deg)
        for attempt in range(1, TESSCUT_ATTEMPTS + 1):
            try:
                found = Tesscut.get_cutouts(coordinates=coord, size=size, sector=sector)
                break
            except Exception as error:  # astroquery raises many kinds; retried, then raised
                if attempt == TESSCUT_ATTEMPTS:
                    raise
                _LOG.warning("TESScut S%d attempt %d failed (%s); retrying", sector, attempt, error)
                time.sleep(TESSCUT_PAUSE_S * attempt)
        if not found:
            msg = f"TESScut: no cutout of sector {sector}"
            raise SystemExit(msg)
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_name(path.name + ".partial")
        found[0].writeto(partial, overwrite=True)
        partial.replace(path)
    with fits.open(path) as hdul:
        table = hdul[1].data
        header = hdul[1].header
        flux = np.asarray(table["FLUX"], dtype=float)
        times = np.asarray(table["TIME"], dtype=float)
        quality = np.asarray(table["QUALITY"])
        wcs = WCS(hdul[2].header)
        origin = (int(header.get("1CRV4P", 0)), int(header.get("2CRV4P", 0)))
    good = (quality == 0) & np.isfinite(times) & np.isfinite(flux).any(axis=(1, 2))
    scale = float(np.mean(proj_plane_pixel_scales(wcs)) * 3600.0)
    return Cutout(sector, times, good, remove_background(flux), wcs, origin, scale, str(path))


def stars_on(
    cut: Cutout,
    gaia: pd.DataFrame,
    target_source: int,
    tic_stars: Sequence[tuple[int, float, float]],
) -> pd.DataFrame:
    """Return the Gaia stars with their (column, row) on the cutout; the TIC stars' in ``attrs``."""
    col, row = cut.wcs.world_to_pixel(
        SkyCoord(gaia["ra"].to_numpy() * u.deg, gaia["dec"].to_numpy() * u.deg)
    )
    out = gaia.copy()
    out["col"], out["row"] = np.asarray(col, dtype=float), np.asarray(row, dtype=float)
    out["is_target"] = out["source_id"] == target_source
    if tic_stars:
        t_col, t_row = cut.wcs.world_to_pixel(
            SkyCoord([s[1] for s in tic_stars] * u.deg, [s[2] for s in tic_stars] * u.deg)
        )
        out.attrs["tic"] = (np.asarray(t_col, dtype=float), np.asarray(t_row, dtype=float))
    return out


def pixel_test(  # noqa: PLR0913, PLR0917 - one event and what T1 reads
    cut: Cutout,
    event: Event,
    t14: float,
    placed: pd.DataFrame,
    table: pd.DataFrame,
    cfg: Mapping[str, Any],
) -> tuple[str, str, dict[str, Any], pixels.Difference, tuple[np.ndarray, np.ndarray]]:
    """Run T1 on one event."""
    inside, outside = pixels.event_masks(cut.time, cut.good, event.t0, t14, cfg)
    if inside.sum() < 2 or outside.sum() < 2:  # noqa: PLR2004 - a mean and a scatter need two cadences
        msg = f"event {event.index}: {int(inside.sum())} in-event and {int(outside.sum())} out-of-event cadences on the cutout"
        raise SystemExit(msg)
    found = pixels.difference(cut.cube, inside, outside, int(cfg["fit_seed"]))
    target = placed[placed["is_target"]].iloc[0]
    target_px = (float(target["col"]), float(target["row"]))
    off_arcsec, off_sigma = pixels.offset(found, target_px, cut.arcsec_per_px)
    causers = []
    if np.all(np.isfinite(found.centroid)):
        able = set(table.loc[~table["ruled_out"].astype(bool), "source_id"].astype("int64"))
        cols, rows = placed["col"].to_numpy(dtype=float), placed["row"].to_numpy(dtype=float)
        dist = np.hypot(cols - found.centroid[0], rows - found.centroid[1]) * cut.arcsec_per_px
        for source, apart in zip(placed["source_id"].astype("int64"), dist, strict=True):
            if int(source) in able and apart <= float(cfg["centroid_min_arcsec"]):
                causers.append(f"Gaia DR3 {int(source)}")
    result, reason = pixels.verdict(found, off_arcsec, off_sigma, causers, cfg)
    numbers = {
        "sector": cut.sector,
        "snr": found.snr,
        "centroid_px": found.centroid,
        "centroid_error_px": found.centroid_error,
        "target_px": target_px,
        "offset_arcsec": off_arcsec,
        "offset_sigma": off_sigma,
        "n_in": found.n_in,
        "n_out": found.n_out,
        "cutout": cut.path,
    }
    return result, reason, numbers, found, (inside, outside)


# --- figures -----------------------------------------------------------------


def draw_stars(ax: Any, placed: pd.DataFrame, shape_: tuple[int, int]) -> None:  # noqa: ANN401 - a matplotlib axis
    """Mark the target, the Gaia stars (circles) and the TIC stars (plus signs) on an image axis."""
    if "tic" in placed.attrs:
        t_col, t_row = placed.attrs["tic"]
        seen = (
            (t_col >= EDGE)
            & (t_col <= shape_[1] + EDGE)
            & (t_row >= EDGE)
            & (t_row <= shape_[0] + EDGE)
        )
        ax.scatter(t_col[seen], t_row[seen], s=12, marker="+", color="cyan", linewidths=0.6)
    inside = placed[
        (placed["col"].between(-0.5, shape_[1] - 0.5))
        & (placed["row"].between(-0.5, shape_[0] - 0.5))
    ]
    others = inside[~inside["is_target"]]
    sizes = np.clip(40.0 - 3.0 * (others["phot_g_mean_mag"].fillna(20.0) - 8.0), 4.0, 40.0)
    ax.scatter(
        others["col"], others["row"], s=sizes, facecolors="none", edgecolors="white", linewidths=0.7
    )
    target = inside[inside["is_target"]]
    ax.scatter(target["col"], target["row"], s=90, marker="x", color="red", linewidths=1.5)


def figure_pixels(  # noqa: PLR0913, PLR0917 - one figure and what it shows
    path: Path, tic: int, event: Event, cut: Cutout, found: pixels.Difference, placed: pd.DataFrame
) -> None:
    """Write T1's figure: mean image, difference image and its signal-to-noise, with the stars."""
    fig, axes = plt.subplots(1, 3, figsize=(15, 5))
    mean_image = np.nanmedian(cut.cube[cut.good], axis=0)
    snr = np.divide(
        found.image, found.error, out=np.full_like(found.image, np.nan), where=found.error > 0
    )
    for ax, image, title in zip(
        axes,
        (mean_image, found.image, snr),
        (
            "median image (background removed)",
            "difference: out of event minus in event",
            "difference / error",
        ),
        strict=True,
    ):
        shown = ax.imshow(image, origin="lower", cmap="viridis")
        fig.colorbar(shown, ax=ax, fraction=0.046)
        draw_stars(ax, placed, image.shape)
        ax.set_title(title, fontsize=9)
    axes[1].scatter(
        [found.centroid[0]], [found.centroid[1]], marker="+", s=160, color="orange", linewidths=2
    )
    fig.suptitle(
        f"TIC {tic} event {event.index} (BTJD {event.t0:.2f}, S{cut.sector}): T1 pixels; red x target, white circles Gaia DR3, cyan + TIC, orange + centroid; {LABEL}",
        fontsize=10,
    )
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


def figure_pixel_curves(  # noqa: PLR0913, PLR0917 - one figure and what it shows
    path: Path, tic: int, event: Event, cut: Cutout, target_px: tuple[float, float], t14: float
) -> None:
    """Write the per-pixel light curves of the central 7 x 7 around one event."""
    half = PIXEL_GRID // 2
    c0, r0 = round(target_px[0]), round(target_px[1])
    near = cut.good & (np.abs(cut.time - event.t0) <= 3.0 * t14)
    fig, axes = plt.subplots(PIXEL_GRID, PIXEL_GRID, figsize=(14, 14), sharex=True)
    for i in range(PIXEL_GRID):
        for j in range(PIXEL_GRID):
            ax = axes[PIXEL_GRID - 1 - i, j]
            r, c = r0 - half + i, c0 - half + j
            ax.set_xticks([])
            ax.set_yticks([])
            if not (0 <= r < cut.cube.shape[1] and 0 <= c < cut.cube.shape[2]):
                continue
            flux = cut.cube[near, r, c]
            ax.plot(cut.time[near] - event.t0, flux, ".", ms=1.5, color="k")
            ax.axvspan(-0.5 * t14, 0.5 * t14, color="tab:red", alpha=0.15)
            ax.set_title(f"col {c} row {r}", fontsize=6)
            if (r, c) == (r0, c0):
                for side in ax.spines.values():
                    side.set_color("red")
    fig.suptitle(
        f"TIC {tic} event {event.index}: per-pixel flux, days from BTJD {event.t0:.2f} (S{cut.sector}); {LABEL}",
        fontsize=10,
    )
    fig.tight_layout()
    fig.savefig(path, dpi=100)
    plt.close(fig)


def figure_fit(  # noqa: PLR0913, PLR0917 - one figure and what it shows
    path: Path, tic: int, event: Event, data: shape.Data, result: shape.ShapeResult, reason: str
) -> None:
    """Write the fit of one event."""
    fig, ax = plt.subplots(figsize=(10, 4.5))
    ax.errorbar(
        data.time - event.t0,
        data.flux,
        yerr=data.sigma,
        fmt=".",
        ms=2,
        color="k",
        alpha=0.5,
        elinewidth=0.5,
    )
    ax.plot(result.model_time - event.t0, result.model_flux, color="tab:red")
    ax.set_xlabel(f"days from BTJD {event.t0:.3f}")
    ax.set_ylabel(f"normalised flux ({event.product})")
    ax.set_title(
        f"TIC {tic} event {event.index} (S{event.sector}): T3 shape; {reason}; {LABEL}", fontsize=8
    )
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


def figure_periods(path: Path, tic: int, periods: pd.DataFrame) -> None:
    """Write the period list of a duo: windows observed, excluded or allowed, and the secondary."""
    fig, (top, bottom) = plt.subplots(2, 1, figsize=(11, 7), sharex=True)
    allowed = periods[~periods["excluded"]]
    gone = periods[periods["excluded"]]
    top.scatter(gone["period_days"], gone["observed_windows"], s=8, color="grey", label="excluded")
    top.scatter(
        allowed["period_days"], allowed["observed_windows"], s=14, color="tab:blue", label="allowed"
    )
    top.set_ylabel("observed windows")
    top.legend(fontsize=8)
    snr = periods["secondary_depth"] / periods["secondary_error"]
    bottom.scatter(
        periods["period_days"], snr, s=8, c=np.where(periods["excluded"], "grey", "tab:blue")
    )
    bottom.axhline(0.0, color="k", lw=0.5)
    bottom.set_ylabel("secondary depth / error")
    bottom.set_xscale("log")
    bottom.set_xlabel("period (days)")
    fig.suptitle(
        f"TIC {tic}: T4 periods {periods['period_days'].max():.2f} / n and the secondary at phase 0.5; {LABEL}",
        fontsize=10,
    )
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


def figure_apertures(  # noqa: PLR0913, PLR0917 - one figure and what it shows
    path: Path,
    tic: int,
    circles: Mapping[float, tuple[float, float]],
    spoc: tuple[float, float],
    qlp: tuple[float, float],
    mask_depth: tuple[float, float],
    depth_map: np.ndarray,
    placed: pd.DataFrame,
) -> None:
    """Write T5's figure: depth against aperture radius, and the per-pixel depth map."""
    fig, (left, right) = plt.subplots(1, 2, figsize=(13, 5))
    radii = list(circles)
    left.errorbar(
        radii,
        [1e3 * circles[r][0] for r in radii],
        yerr=[1e3 * circles[r][1] for r in radii],
        fmt="o-",
        label="circular aperture on the cutout",
    )
    for value, name, colour in (
        (spoc, "TESS-SPOC light curve", "tab:green"),
        (qlp, "QLP light curve", "tab:orange"),
        (mask_depth, "SPOC mask on the cutout", "tab:purple"),
    ):
        left.axhspan(
            1e3 * (value[0] - value[1]),
            1e3 * (value[0] + value[1]),
            color=colour,
            alpha=0.25,
            label=name,
        )
    left.set_xlabel("aperture radius (pixels)")
    left.set_ylabel("depth (ppt)")
    left.legend(fontsize=8)
    shown = right.imshow(depth_map, origin="lower", cmap="magma")
    fig.colorbar(shown, ax=right, fraction=0.046)
    draw_stars(right, placed, depth_map.shape)
    right.set_title("per-pixel flux drop", fontsize=9)
    fig.suptitle(f"TIC {tic}: T5 two apertures; {LABEL}", fontsize=10)
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


# --- tests -------------------------------------------------------------------


def fit_star(star: Star) -> shape.Star:
    """Return the density, radius and limb darkening the fits use, from the TIC."""
    row = star.row
    rho, rho_err = number(row.get("rho")), number(row.get("e_rho"))
    if not (np.isfinite(rho) and np.isfinite(rho_err) and rho_err > 0):
        mass, e_mass = number(row.get("mass")), number(row.get("e_mass"))
        rad, e_rad = number(row.get("rad")), number(row.get("e_rad"))
        rho = mass / rad**3
        rho_err = (
            rho * float(np.hypot(e_mass / mass, 3.0 * e_rad / rad))
            if np.isfinite(rho)
            else float("nan")
        )
    ld_cfg = load_config("validation")["limb_darkening"]
    try:
        model = ClaretModel(
            GridModel(claret.load(ld_cfg)), GridModel(claret.load_phoenix(ld_cfg)), ld_cfg
        )
        found = model.coefficients(star_parameters({**row, "ID": star.tic}, ld_cfg))
        u1, u2, ld_sigma = found.u1, found.u2, float(ld_cfg["prior_sigma"])
    except LimbDarkeningError:
        u1, u2, ld_sigma = LD_FALLBACK
    return shape.Star(
        rho_solar=rho,
        rho_error_solar=rho_err,
        radius_rsun=number(row.get("rad")),
        radius_error_rsun=number(row.get("e_rad"))
        if np.isfinite(number(row.get("e_rad")))
        else 0.0,
        u1=u1,
        u2=u2,
        ld_sigma=ld_sigma,
    )


def fit_data(star: Star, event: Event, t14: float, cfg: Mapping[str, Any]) -> shape.Data:
    """Return the searched product's flux within ``fit_window_t14`` x T14 of one event."""
    p = product_points(star, event.sector, event.product)
    near = (p["time_btjd"] - event.t0).abs() <= float(cfg["fit_window_t14"]) * t14
    p = p[near & (p["quality"] == 0) & np.isfinite(p["flux_norm"])].sort_values("time_btjd")
    time_ = p["time_btjd"].to_numpy(dtype=float)
    flux = p["flux_norm"].to_numpy(dtype=float)
    beside = np.abs(time_ - event.t0) > t14
    spread = flux[beside] if beside.sum() > 2 else flux  # noqa: PLR2004 - a scatter needs points
    sigma = float(1.4826 * np.median(np.abs(spread - np.median(spread))))
    cadence = float(np.median(p["cadence_s"].to_numpy(dtype=float))) / 86400.0
    return shape.Data(time_, flux, sigma, cadence)


def combine(results: Sequence[str]) -> str:
    """Return one result from several events: any FAIL fails, all PASS passes."""
    if catalogues.FAIL in results:
        return catalogues.FAIL
    return (
        catalogues.PASS
        if results and all(r == catalogues.PASS for r in results)
        else catalogues.INCONCLUSIVE
    )


def qlp_keywords(tic: int, sector: int) -> dict[str, str]:
    """Return the QLP file's aperture keywords (``BESTAP``, ``SMALLAP``, ``LARGEAP``) as read."""
    for product, uri, name in mast_files(tic):
        if product == "QLP" and f"s{sector:04d}" in name:
            cached = fetch_mast_file(product, uri, name)
            with fits.open(cached.path) as hdul:
                found = {}
                for hdu in hdul:
                    for key in ("BESTAP", "SMALLAP", "LARGEAP"):
                        if key in hdu.header and key not in found:
                            found[key] = str(hdu.header[key])
                return found
    return {}


def spoc_mask(tic: int, sector: int) -> tuple[np.ndarray, tuple[int, int], float, float, str]:
    """Return the TESS-SPOC optimal aperture of a sector, its CCD origin, CROWDSAP, FLFRCSAP and the file."""
    for product, uri, name in mast_files(tic):
        if product == "TESS-SPOC" and f"s{sector:04d}" in name:
            cached = fetch_mast_file(product, uri, name)
            with fits.open(cached.path) as hdul:
                aperture = hdul["APERTURE"]
                mask = (
                    np.asarray(aperture.data, dtype=np.int64) & 2
                ) > 0  # bit 2: in the optimal aperture
                origin = (int(aperture.header["CRVAL1P"]), int(aperture.header["CRVAL2P"]))
                light = hdul["LIGHTCURVE"].header
                return (
                    mask,
                    origin,
                    number(light.get("CROWDSAP")),
                    number(light.get("FLFRCSAP")),
                    name,
                )
    msg = f"TIC {tic}: no TESS-SPOC light curve of sector {sector}"
    raise SystemExit(msg)


def aperture_test(  # noqa: PLR0913, PLR0917 - one event, its cutout and both products
    star: Star,
    event: Event,
    cut: Cutout,
    placed: pd.DataFrame,
    t14: float,
    cfg: Mapping[str, Any],
    figures: Path,
) -> tuple[str, str, dict[str, Any]]:
    """Run T5 on one event."""
    inside, outside = pixels.event_masks(cut.time, cut.good, event.t0, t14, cfg)
    target = placed[placed["is_target"]].iloc[0]
    centre = (float(target["col"]), float(target["row"]))
    shape_ = (cut.cube.shape[1], cut.cube.shape[2])
    circles = {
        float(r): neighbours.aperture_depth(
            cut.cube, neighbours.circle_mask(shape_, centre, float(r)), inside, outside
        )
        for r in cfg["aperture_radii_px"]
    }
    mask, origin, crowdsap, flfrcsap, spoc_file = spoc_mask(star.tic, event.sector)
    placed_mask = neighbours.place_mask(mask, origin, shape_, cut.origin)
    raw = neighbours.aperture_depth(cut.cube, placed_mask, inside, outside)
    # TESS-SPOC removes the flux of other stars from its aperture (CROWDSAP,
    # the target's share): its depth is the mask's depth over CROWDSAP.
    share = crowdsap if np.isfinite(crowdsap) and crowdsap > 0 else 1.0
    mask_depth = (raw[0] / share, raw[1] / share)
    spoc = event_depth(product_points(star, event.sector, "TESS-SPOC"), event.t0, t14)
    qlp = event_depth(product_points(star, event.sector, "QLP"), event.t0, t14)
    depth_map = neighbours.depth_map(cut.cube, inside, outside)
    peak = np.unravel_index(int(np.nanargmax(depth_map)), depth_map.shape)
    named = [
        ("target" if bool(is_target) else f"Gaia DR3 {int(source)}", float(col), float(row))
        for source, col, row, is_target in zip(
            placed["source_id"].astype("int64"),
            placed["col"],
            placed["row"],
            placed["is_target"],
            strict=True,
        )
    ]
    peak_on = neighbours.nearest_star(named, (float(peak[1]), float(peak[0])), 1.0)
    result, reason = neighbours.aperture_verdict(mask_depth, spoc, circles, qlp, peak_on, cfg)
    figure_apertures(
        figures / f"t5_apertures_event{event.index}.png",
        star.tic,
        circles,
        spoc,
        qlp,
        mask_depth,
        depth_map,
        placed,
    )
    numbers = {
        "sector": event.sector,
        "spoc_file": spoc_file,
        "spoc_mask_pixels": int(placed_mask.sum()),
        "spoc_mask_depth_raw": raw,
        "crowdsap": crowdsap,
        "flfrcsap": flfrcsap,
        "spoc_mask_depth": mask_depth,
        "tess_spoc_depth": spoc,
        "qlp_depth": qlp,
        "circle_depths": {f"{r:.1f}": v for r, v in circles.items()},
        "map_peak_px": (int(peak[1]), int(peak[0])),
        "map_peak_on": peak_on,
        "qlp_aperture_keywords": qlp_keywords(star.tic, event.sector),
    }
    return result, reason, numbers


def duo_test(
    star: Star, fits_: Sequence[shape.ShapeResult], cfg: Mapping[str, Any], out: Path
) -> tuple[str, str, dict[str, Any]]:
    """Run T4: agreement of the two events, the periods allowed and the secondary eclipse."""
    first, second = fits_

    def value(result: shape.ShapeResult, name: str) -> tuple[float, float]:
        low, mid, high = result.percentiles[name]
        return mid, 0.5 * (high - low)

    sigma = float(cfg["agree_sigma"])
    depth_ok, depth_apart = aliases.agreement(
        value(first, "k_squared"), value(second, "k_squared"), sigma
    )
    t14_ok, t14_apart = aliases.agreement(
        value(first, "t14_days"), value(second, "t14_days"), sigma
    )
    t14 = 0.5 * (value(first, "t14_days")[0] + value(second, "t14_days")[0])
    k = 0.5 * (value(first, "k")[0] + value(second, "k")[0])
    measured = [
        event_depth(product_points(star, e.sector, e.product), e.t0, t14) for e in star.events
    ]
    weights = np.array(
        [1.0 / m[1] ** 2 if np.isfinite(m[1]) and m[1] > 0 else 0.0 for m in measured]
    )
    depth = (
        float(np.sum(weights * np.array([m[0] for m in measured])) / weights.sum())
        if weights.sum() > 0
        else float("nan")
    )
    rho = number(star.row.get("rho"))
    if not np.isfinite(rho):
        rho = 0.5 * (value(first, "rho")[0] + value(second, "rho")[0])
    table = aliases.periods(
        searched_points(star), star.events[0].t0, star.events[1].t0, t14, depth, rho, k, cfg
    )
    table.to_csv(out / "periods.csv", index=False)
    figure_periods(out / "figures" / "t4_periods.png", star.tic, table)
    result, reason = aliases.verdict(depth_ok and t14_ok, table)
    allowed = table[~table["excluded"]]
    numbers = {
        "depth_k2": [value(first, "k_squared"), value(second, "k_squared")],
        "depth_apart_sigma": depth_apart,
        "t14_days": [value(first, "t14_days"), value(second, "t14_days")],
        "t14_apart_sigma": t14_apart,
        "window_depths": measured,
        "depth_for_exclusion": depth,
        "density_solar": rho,
        "periods_tested": len(table),
        "periods_allowed": [float(p) for p in allowed["period_days"]],
        "periods_with_secondary": [
            float(p) for p in allowed.loc[allowed["secondary_detected"], "period_days"]
        ],
    }
    return result, reason, numbers


# --- one star ----------------------------------------------------------------


def vet(tic: int, cfg: Mapping[str, Any]) -> dict[str, Any]:  # noqa: PLR0915 - the tests in their pre-registered order
    """Run T1 to T6 on one star and write its outputs; return the summary."""
    out = preview_dir("vetting") / str(tic)
    if (out / "vetting.json").is_file():
        done: dict[str, Any] = json.loads((out / "vetting.json").read_text(encoding="utf-8"))
        return done
    figures = out / "figures"
    figures.mkdir(parents=True, exist_ok=True)
    began = time.time()
    tce, table_path = find_tce(tic)
    campaign = campaign_of(table_path)
    points, segments, source = load_lightcurves(tic, campaign, out)
    priority = list(load_config("search")["stitch"]["priority"])
    products = {int(k): str(v) for k, v in choose_products(segments, priority).items()}
    star = Star(tic, tic_row(tic), tce, str(table_path), campaign, points, products, source)
    star.events = events_of(star)
    t14 = float(tce["duration_days"])
    depth = float(tce["depth"])
    ra, dec = float(star.row["ra"]), float(star.row["dec"])
    rows: list[dict[str, Any]] = []

    def record(test: str, event: str, result: str, reason: str) -> None:
        rows.append(
            {
                "tic_id": tic,
                "test": test,
                "event": event,
                "result": result,
                "reason": reason,
                "label": LABEL,
            }
        )

    gaia = gaia_cone(ra, dec, float(cfg["neighbour_arcsec"]))
    target_source, matched_by = dr3_source(star.row, gaia)
    table = neighbours.neighbour_table(gaia, target_source, depth, float(cfg["max_needed_depth"]))
    table.to_csv(out / "neighbours.csv", index=False)
    t2, t2_reason = neighbours.verdict(table)
    own = gaia[gaia["source_id"] == target_source].iloc[0]
    ruwe = number(own["ruwe"])
    flags = {
        "gaia_dr3_source_id": target_source,
        "gaia_dr3_matched_by": matched_by,
        "ruwe": ruwe,
        "ruwe_flagged": bool(np.isfinite(ruwe) and ruwe > float(cfg["ruwe_flag"])),
        "non_single_star": number(own["non_single_star"]),
        "phot_variable_flag": str(own["phot_variable_flag"]),
    }
    record(
        "T2",
        "all",
        t2,
        f"{t2_reason}; RUWE {ruwe:.2f}, non_single_star {flags['non_single_star']:.0f}, phot_variable_flag {flags['phot_variable_flag']}",
    )

    tic_cone = tic_from_config().region(ra, dec, float(cfg["neighbour_arcsec"]) / 3600.0)
    tic_stars = [
        (int(i), float(a), float(d))
        for i, a, d in zip(tic_cone["ID"], tic_cone["ra"], tic_cone["dec"], strict=True)
    ]

    t1_results, t1_numbers = [], []
    cutouts: dict[int, Cutout] = {}
    for event in star.events:
        cut = cutouts.get(event.sector) or tesscut(
            ra, dec, event.sector, int(cfg["cutout_px"]), tic
        )
        cutouts[event.sector] = cut
        placed = stars_on(cut, gaia, target_source, tic_stars)
        result, reason, numbers, found, _ = pixel_test(cut, event, t14, placed, table, cfg)
        figure_pixels(
            figures / f"t1_difference_event{event.index}.png", tic, event, cut, found, placed
        )
        figure_pixel_curves(
            figures / f"t1_pixels_event{event.index}.png",
            tic,
            event,
            cut,
            numbers["target_px"],
            t14,
        )
        record("T1", str(event.index), result, reason)
        t1_results.append(result)
        t1_numbers.append(numbers)

    fit_input = fit_star(star)
    fits_, t3_results, t3_numbers = [], [], []
    for event in star.events:
        data = fit_data(star, event, t14, cfg)
        fitted = shape.fit(data, fit_input, {"t0_btjd": event.t0, "duration_days": t14}, cfg)
        result, reason = shape.verdict(fitted, cfg)
        figure_fit(figures / f"t3_fit_event{event.index}.png", tic, event, data, fitted, reason)
        record("T3", str(event.index), result, reason)
        fits_.append(fitted)
        t3_results.append(result)
        t3_numbers.append(
            {
                "sector": event.sector,
                "product": event.product,
                "points": len(data.time),
                "sigma": data.sigma,
                "percentiles": fitted.percentiles,
                "grazing_probability": fitted.grazing_probability,
                "radius_rjup_p2_5": fitted.radius_rjup_p2_5,
                "log_evidence": fitted.log_evidence,
                "ncall": fitted.ncall,
            }
        )

    results = {"T1": combine(t1_results), "T2": t2, "T3": combine(t3_results)}
    extra: dict[str, Any] = {}
    if len(star.events) == 2:  # noqa: PLR2004 - a duo
        t4, t4_reason, extra["T4"] = duo_test(star, fits_, cfg, out)
        record("T4", "both", t4, t4_reason)
        results["T4"] = t4
    if tic in {int(t) for t in cfg["aperture_test_tics"]}:
        event = star.events[0]
        placed = stars_on(cutouts[event.sector], gaia, target_source, tic_stars)
        t5, t5_reason, extra["T5"] = aperture_test(
            star, event, cutouts[event.sector], placed, t14, cfg, figures
        )
        record("T5", str(event.index), t5, t5_reason)
        results["T5"] = t5

    entries, unreached, provenance = catalogue_entries(star, gaia, target_source, tic_stars, cfg)
    pd.DataFrame(
        [asdict(e) for e in entries],
        columns=[f.name for f in catalogues.Entry.__dataclass_fields__.values()],
    ).to_csv(out / "catalogues.csv", index=False)
    t6, t6_reason = catalogues.verdict(entries, unreached)
    record("T6", "all", t6, t6_reason)
    results["T6"] = t6
    ordered = {k: results[k] for k in sorted(results)}
    verdict, deciding = catalogues.overall(ordered)

    pd.DataFrame(rows).to_csv(out / "table.csv", index=False)
    summary = {
        "label": LABEL,
        "tic_id": tic,
        "verdict": verdict,
        "deciding_tests": deciding,
        "results": ordered,
        "tests": rows,
        "tce": tce,
        "triage_table": star.triage_table,
        "campaign": campaign,
        "light_curves": source,
        "products_by_sector": products,
        "events": [asdict(e) for e in star.events],
        "tic": {
            k: star.row.get(k)
            for k in (
                "ra",
                "dec",
                "Tmag",
                "Teff",
                "logg",
                "rad",
                "e_rad",
                "mass",
                "rho",
                "e_rho",
                "contratio",
                "GAIA",
            )
        },
        "fit_star": asdict(fit_input),
        "gaia_target": flags,
        "neighbours_within_arcsec": float(cfg["neighbour_arcsec"]),
        "neighbours": len(table),
        "T1": t1_numbers,
        "T3": t3_numbers,
        **extra,
        "catalogues": {
            "entries": [asdict(e) for e in entries],
            "not_reached": unreached,
            "provenance": provenance,
        },
        "code": preview_dir("vetting").name,
        "written_utc": now(),
        "run_s": round(time.time() - began, 1),
    }
    write_text(out / "vetting.md", page(summary))
    write_text(out / "vetting.json", json.dumps(plain(summary), indent=2, default=str))
    return summary


def page(s: Mapping[str, Any]) -> str:
    """Return the one-page summary of one star."""
    tce = s["tce"]
    events = ", ".join(f"BTJD {e['t0']:.2f} (S{e['sector']}, {e['product']})" for e in s["events"])
    lines = [
        f"# TIC {s['tic_id']}: vetting ({s['label']})",
        "",
        f"Pre-registered tests: docs/reports/p3-vetting.md, Part A. Code {s['code']}. Written {s['written_utc']}.",
        "",
        f"**Verdict: {s['verdict']}**"
        + (f" (decided by {', '.join(s['deciding_tests'])})" if s["deciding_tests"] else ""),
        "",
        f"- TCE: {tce.get('kind')} from {s['campaign']}, events {events}; triage depth {1e3 * float(tce['depth']):.1f} ppt, duration {24 * float(tce['duration_days']):.1f} h; survives the triage: {tce.get('survives_triage')}.",
        f"- Star: Teff {s['tic'].get('Teff')}, radius {s['tic'].get('rad')} Rsun, TIC density {s['tic'].get('rho')} solar, contamination ratio {s['tic'].get('contratio')}; Gaia DR3 {s['gaia_target']['gaia_dr3_source_id']}, RUWE {s['gaia_target']['ruwe']}, non_single_star {s['gaia_target']['non_single_star']}.",
        f"- Light curves: {s['light_curves']}.",
        "",
        "| Test | Event | Result | Reason |",
        "|---|---|---|---|",
    ]
    lines += [f"| {r['test']} | {r['event']} | {r['result']} | {r['reason']} |" for r in s["tests"]]
    lines += [
        "",
        "Figures in figures/; neighbours.csv (T2), periods.csv (T4), catalogues.csv (T6); every number in vetting.json.",
        "",
        "Nothing here is a confirmation. A candidate after this vetting is still exploratory: validation incomplete.",
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    """Vet each star given; one that fails is reported and the next one runs."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    tics = [int(a) for a in sys.argv[1:]]
    if not tics:
        msg = "usage: python scripts/p3_vetting.py <TIC> [<TIC>...]"
        raise SystemExit(msg)
    cfg = cfg_vetting()
    for tic in tics:
        summary = vet(tic, cfg)
        print(
            f"TIC {tic}: {summary['verdict']}; "
            + ", ".join(f"{k} {v}" for k, v in summary["results"].items())
            + f" -> {preview_dir('vetting') / str(tic)}"
        )


if __name__ == "__main__":
    main()
