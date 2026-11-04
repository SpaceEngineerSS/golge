"""The internal light-curve schema shared by every product reader."""

from dataclasses import dataclass, field
from datetime import datetime

import numpy as np
import pyarrow as pa

# Orbit identifier of a cadence whose product has no orbit column.
MISSING_ORBIT = -1

# Cadence-level table. ``tic_id`` is added to the brief's column list so that
# segments from many stars can live in one table.
POINT_SCHEMA = pa.schema(
    [
        ("tic_id", pa.int64()),
        ("time_btjd", pa.float64()),
        ("flux_norm", pa.float64()),
        ("flux_err", pa.float64()),
        ("flux_err_method", pa.string()),
        ("quality", pa.uint32()),
        # Product orbit identifier (MISSING_ORBIT when the product has none) and
        # per-cadence background (NaN when it has none); configs/products.toml.
        ("orbit_id", pa.int32()),
        ("background", pa.float64()),
        ("sector", pa.int16()),
        ("camera", pa.int8()),
        ("ccd", pa.int8()),
        ("cadence_s", pa.float32()),
        ("source_product", pa.string()),
        ("product_version", pa.string()),
        ("photometry_method", pa.string()),
        ("retrieved_utc", pa.timestamp("s", tz="UTC")),
    ]
)

# One row per light-curve file.
SEGMENT_SCHEMA = pa.schema(
    [
        ("tic_id", pa.int64()),
        ("source_product", pa.string()),
        ("sector", pa.int16()),
        ("camera", pa.int8()),
        ("ccd", pa.int8()),
        ("cadence_s", pa.float32()),
        ("product_version", pa.string()),
        ("photometry_method", pa.string()),
        ("file_name", pa.string()),
        ("source_url", pa.string()),
        ("sha256", pa.string()),
        ("retrieved_utc", pa.timestamp("s", tz="UTC")),
        ("rows_in_file", pa.int32()),
        ("rows_kept", pa.int32()),
        ("rows_unflagged", pa.int32()),
        ("normalisation_flux", pa.float64()),
        ("flux_err_source", pa.string()),
        ("rows_err_product", pa.int32()),
        ("rows_err_p2p_mad", pa.int32()),
        ("rows_err_unavailable", pa.int32()),
        ("notes", pa.string()),
    ]
)


@dataclass(frozen=True, slots=True)
class Segment:
    """One normalised light-curve file in the internal schema.

    Parameters
    ----------
    tic_id
        TIC identifier.
    time_btjd, flux_norm, flux_err, quality
        Cadence arrays: BTJD time, flux divided by the segment normalisation,
        its uncertainty on the same scale, and the product quality bits.
    flux_err_method
        Per cadence: ``"product"``, ``"p2p_mad"`` or ``"unavailable"``
        (``configs/products.toml``, ``[uncertainty]``).
    sector, camera, ccd, cadence_s
        Observation context.
    source_product, product_version, photometry_method
        Product provenance.
    file_name, source_url, sha256, retrieved_utc
        File provenance.
    rows_in_file
        Rows before cadences without a valid timestamp were dropped.
    normalisation_flux
        Value the raw flux was divided by.
    flux_err_source
        Where the uncertainty came from (a column or header keyword name).
    orbit_id, background
        Per cadence: the product's orbit identifier (``MISSING_ORBIT`` when it
        has none) and its background (NaN when it has none).
    notes
        Product-specific remarks, for example timing notices.
    """

    tic_id: int
    time_btjd: np.ndarray
    flux_norm: np.ndarray
    flux_err: np.ndarray
    flux_err_method: np.ndarray
    quality: np.ndarray
    sector: int
    camera: int
    ccd: int
    cadence_s: float
    source_product: str
    product_version: str
    photometry_method: str
    file_name: str
    source_url: str
    sha256: str
    retrieved_utc: datetime
    rows_in_file: int
    normalisation_flux: float
    flux_err_source: str
    orbit_id: np.ndarray
    background: np.ndarray
    notes: tuple[str, ...] = field(default=())

    def points(self) -> pa.Table:
        """Return the cadence-level table."""
        n = len(self.time_btjd)
        constant = {
            "tic_id": [self.tic_id] * n,
            "sector": [self.sector] * n,
            "camera": [self.camera] * n,
            "ccd": [self.ccd] * n,
            "cadence_s": [self.cadence_s] * n,
            "source_product": [self.source_product] * n,
            "product_version": [self.product_version] * n,
            "photometry_method": [self.photometry_method] * n,
            "retrieved_utc": [self.retrieved_utc] * n,
        }
        arrays = {
            "time_btjd": self.time_btjd,
            "flux_norm": self.flux_norm,
            "flux_err": self.flux_err,
            "flux_err_method": self.flux_err_method.astype(str).tolist(),
            "quality": self.quality.astype(np.uint32),
            "orbit_id": self.orbit_id.astype(np.int32),
            "background": self.background.astype(np.float64),
        }
        return pa.Table.from_pydict({**constant, **arrays}, schema=POINT_SCHEMA)

    def summary(self) -> pa.Table:
        """Return the one-row segment table."""
        row = {
            "tic_id": [self.tic_id],
            "source_product": [self.source_product],
            "sector": [self.sector],
            "camera": [self.camera],
            "ccd": [self.ccd],
            "cadence_s": [self.cadence_s],
            "product_version": [self.product_version],
            "photometry_method": [self.photometry_method],
            "file_name": [self.file_name],
            "source_url": [self.source_url],
            "sha256": [self.sha256],
            "retrieved_utc": [self.retrieved_utc],
            "rows_in_file": [self.rows_in_file],
            "rows_kept": [len(self.time_btjd)],
            "rows_unflagged": [int(np.sum(self.quality == 0))],
            "normalisation_flux": [self.normalisation_flux],
            "flux_err_source": [self.flux_err_source],
            "rows_err_product": [int(np.sum(self.flux_err_method == "product"))],
            "rows_err_p2p_mad": [int(np.sum(self.flux_err_method == "p2p_mad"))],
            "rows_err_unavailable": [int(np.sum(self.flux_err_method == "unavailable"))],
            "notes": ["; ".join(self.notes)],
        }
        return pa.Table.from_pydict(row, schema=SEGMENT_SCHEMA)
