"""Readers for the QLP, TESS-SPOC and TGLC light-curve files.

Each reader returns a :class:`~golge.data.schema.Segment`. Column and keyword
choices come from ``configs/products.toml`` and ``configs/quality_bitmasks.toml``.
Cadences without a finite timestamp are dropped; every other cadence is kept,
with its quality bits, for the masking stage of Phase 2.
"""

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
from astropy.io import fits

from golge.config import load_config
from golge.data.schema import MISSING_ORBIT, Segment

SECONDS_PER_DAY = 86400.0
_VERSION = re.compile(r"_(v\d+)_[a-z]+\.fits$")


@dataclass(frozen=True, slots=True)
class FileProvenance:
    """Where a light-curve file came from."""

    path: Path
    source_url: str
    sha256: str
    retrieved_utc: datetime


def _file_version(name: str) -> str:
    match = _VERSION.search(name)
    return match.group(1) if match else "unknown"


def _normalise(
    flux: np.ndarray, flux_err: np.ndarray, quality: np.ndarray
) -> tuple[np.ndarray, np.ndarray, float]:
    good = np.isfinite(flux) & (quality == 0)
    if not np.any(good):
        good = np.isfinite(flux)
    if not np.any(good):
        return flux * np.nan, flux_err * np.nan, float("nan")
    reference = float(np.median(flux[good]))
    return flux / reference, flux_err / reference, reference


# astropy ships no type information, so FITS table data is typed as Any.
def p2p_scatter(flux: np.ndarray, usable: np.ndarray, mad_to_sigma: float) -> float:
    """Return the point-to-point scatter of a light curve (Han & Brandt 2023, Eq. 5).

    Parameters
    ----------
    flux
        Fluxes in time order.
    usable
        Cadences to use; differences are taken between consecutive usable ones.
    mad_to_sigma
        Gaussian ratio of standard deviation to median absolute deviation.

    Returns
    -------
    float
        ``mad_to_sigma / sqrt(2) * median(|D|)``, or NaN with fewer than two
        usable cadences.
    """
    values = flux[usable]
    if values.size < 2:  # noqa: PLR2004
        return float("nan")
    return float(mad_to_sigma / np.sqrt(2.0) * np.median(np.abs(np.diff(values))))


def fill_missing_errors(
    flux: np.ndarray, flux_err: np.ndarray, quality: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """Replace non-finite uncertainties with the segment's point-to-point scatter.

    Returns the filled uncertainties and, per cadence, how each was obtained:
    ``"product"``, ``"p2p_mad"`` or ``"unavailable"``.
    """
    cfg = load_config("products")["uncertainty"]
    if cfg["missing_method"] != "p2p_mad":
        msg = f"unknown uncertainty method {cfg['missing_method']!r}"
        raise ValueError(msg)
    method = np.full(flux.shape, "product", dtype=object)
    missing = ~np.isfinite(flux_err)
    if not np.any(missing):
        return flux_err, method
    sigma = p2p_scatter(flux, np.isfinite(flux) & (quality == 0), float(cfg["mad_to_sigma"]))
    filled = flux_err.copy()
    if np.isfinite(sigma):
        filled[missing] = sigma
        method[missing] = "p2p_mad"
    else:
        method[missing] = "unavailable"
    return filled, method


def _first_column(data: Any, names: list[str]) -> tuple[np.ndarray, str]:  # noqa: ANN401
    for name in names:
        if name in data.columns.names:
            return np.asarray(data[name], dtype=float), name
    msg = f"none of the columns {names} is present"
    raise KeyError(msg)


@dataclass(frozen=True, slots=True)
class _Parsed:
    time: np.ndarray
    flux: np.ndarray
    flux_err: np.ndarray
    quality: np.ndarray
    cadence_s: float
    version: str
    photometry_method: str
    flux_err_source: str
    orbit_id: np.ndarray
    background: np.ndarray
    notes: tuple[str, ...] = ()


def _build(
    product: str, provenance: FileProvenance, header: Mapping[str, Any], parsed: _Parsed
) -> Segment:
    keep = np.isfinite(parsed.time)
    flux_norm, err_norm, reference = _normalise(
        parsed.flux[keep], parsed.flux_err[keep], parsed.quality[keep]
    )
    err_filled, err_method = fill_missing_errors(flux_norm, err_norm, parsed.quality[keep])
    return Segment(
        tic_id=int(header["TICID"]),
        time_btjd=parsed.time[keep],
        flux_norm=flux_norm,
        flux_err=err_filled,
        flux_err_method=err_method,
        quality=parsed.quality[keep].astype(np.uint32),
        sector=int(header["SECTOR"]),
        camera=int(header["CAMERA"]),
        ccd=int(header["CCD"]),
        cadence_s=parsed.cadence_s,
        source_product=product,
        product_version=parsed.version,
        photometry_method=parsed.photometry_method,
        file_name=provenance.path.name,
        source_url=provenance.source_url,
        sha256=provenance.sha256,
        retrieved_utc=provenance.retrieved_utc,
        rows_in_file=len(parsed.time),
        normalisation_flux=reference,
        flux_err_source=parsed.flux_err_source,
        orbit_id=parsed.orbit_id[keep],
        background=parsed.background[keep],
        notes=parsed.notes,
    )


def _orbit_and_background(
    data: fits.FITS_rec, cfg: Mapping[str, Any], n: int
) -> tuple[np.ndarray, np.ndarray]:
    """Return the per-cadence orbit identifier and background named in ``cfg``.

    A product without an orbit column gets ``MISSING_ORBIT``, one without a
    background column NaN (``configs/products.toml``).
    """
    names = {name.lower(): name for name in data.columns.names}
    orbit_name, background_name = cfg.get("orbit_column"), cfg.get("background_column")
    orbit = (
        np.asarray(data[names[orbit_name.lower()]], dtype=np.int64)
        if orbit_name
        else np.full(n, MISSING_ORBIT, dtype=np.int64)
    )
    background = (
        np.asarray(data[names[background_name.lower()]], dtype=float)
        if background_name
        else np.full(n, np.nan)
    )
    return orbit, background


def qlp_segment(
    provenance: FileProvenance,
    header: Mapping[str, Any],
    data: Any,  # noqa: ANN401 - a FITS table or golge.data.compact.Columns
    table_header: Mapping[str, Any],
) -> Segment:
    """Build a QLP segment from its primary header, table and table header.

    ``read_qlp`` passes the FITS objects; ``golge.data.compact`` passes the
    same columns kept in their file dtypes, so both give the same segment.
    """
    cfg = load_config("products")["qlp"]
    sector = int(header["SECTOR"])
    flux = np.asarray(data[cfg["flux_column"]], dtype=float)
    flux_err, err_name = _first_column(data, list(cfg["flux_err_columns"]))
    quality = np.asarray(data["QUALITY"], dtype=np.int64)
    cadence_s = float(table_header[cfg["cadence_key"]]) * SECONDS_PER_DAY
    time = np.asarray(data["TIME"], dtype=float)
    orbit, background = _orbit_and_background(data, cfg, time.size)
    method = "TGLC" if sector >= int(cfg["tglc_photometry_from_sector"]) else "FIPHOT"
    notes = (
        ("QLP timing notice for this sector (configs/products.toml)",)
        if sector in cfg["timing_notice_sectors"]
        else ()
    )
    parsed = _Parsed(
        time=time,
        flux=flux,
        flux_err=flux_err,
        quality=quality,
        cadence_s=cadence_s,
        version=_file_version(provenance.path.name),
        photometry_method=method,
        flux_err_source=err_name,
        orbit_id=orbit,
        background=background,
        notes=notes,
    )
    return _build("QLP", provenance, header, parsed)


def read_qlp(provenance: FileProvenance) -> Segment:
    """Read a QLP ``_llc.fits`` file."""
    with fits.open(provenance.path) as hdul:
        return qlp_segment(provenance, hdul[0].header, hdul[1].data, hdul[1].header)


def read_tess_spoc(provenance: FileProvenance) -> Segment:
    """Read a TESS-SPOC ``_lc.fits`` file."""
    cfg = load_config("products")["tess_spoc"]
    with fits.open(provenance.path) as hdul:
        header = hdul[0].header
        data = hdul[1].data
        flux = np.asarray(data[cfg["flux_column"]], dtype=float)
        flux_err, err_name = _first_column(data, list(cfg["flux_err_columns"]))
        version = (
            f"{_file_version(provenance.path.name)};{header.get('PROCVER', 'unknown')};"
            f"DR{header.get('DATA_REL', 'unknown')}"
        )
        orbit, background = _orbit_and_background(data, cfg, flux.size)
        parsed = _Parsed(
            time=np.asarray(data["TIME"], dtype=float),
            flux=flux,
            flux_err=flux_err,
            quality=np.asarray(data["QUALITY"], dtype=np.int64),
            cadence_s=float(hdul[1].header[cfg["cadence_key"]]) * SECONDS_PER_DAY,
            version=version,
            photometry_method="SPOC PDCSAP",
            flux_err_source=err_name,
            orbit_id=orbit,
            background=background,
        )
        return _build("TESS-SPOC", provenance, header, parsed)


def read_tglc(provenance: FileProvenance) -> Segment:
    """Read a TGLC ``_llc.fits`` file."""
    cfg = load_config("products")["tglc"]
    bits = load_config("quality_bitmasks")["tglc"]
    with fits.open(provenance.path) as hdul:
        header = hdul[0].header
        table_header = hdul[1].header
        data = hdul[1].data
        flux = np.asarray(data[cfg["flux_column"]], dtype=float)
        error_value = float(table_header.get(cfg["flux_err_header"], np.nan))
        flux_err = np.full(flux.shape, error_value)
        tess_flags = np.asarray(data[bits["column"]], dtype=np.int64) & 0xFFFF
        tglc_flags = np.asarray(data[bits["tglc_column"]], dtype=np.int64) & 0x1
        quality = tess_flags | (tglc_flags << int(bits["tglc_shift"]))
        notes = () if np.isfinite(error_value) else (f"{cfg['flux_err_header']} is not finite",)
        orbit, background = _orbit_and_background(data, cfg, flux.size)
        parsed = _Parsed(
            time=np.asarray(data["time"], dtype=float),
            flux=flux,
            flux_err=flux_err,
            quality=quality,
            cadence_s=float(table_header[cfg["cadence_key"]]),
            version=_file_version(provenance.path.name),
            photometry_method="TGLC aperture",
            flux_err_source=f"header {cfg['flux_err_header']}",
            orbit_id=orbit,
            background=background,
            notes=notes,
        )
        return _build("TGLC", provenance, header, parsed)


READERS: dict[str, Callable[[FileProvenance], Segment]] = {
    "QLP": read_qlp,
    "TESS-SPOC": read_tess_spoc,
    "TGLC": read_tglc,
}
