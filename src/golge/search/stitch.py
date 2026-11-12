"""One search light curve per star from the normalised segments.

For every sector the first available product in ``[stitch].priority``
(``configs/search.toml``) is used, and only that product: two products are
never combined within a sector. That rule also keeps QLP from Sector 94 on and
TGLC, which share TGLC photometry, from ever being counted as independent.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd


@dataclass(frozen=True, slots=True)
class StarLightCurve:
    """Cadence arrays of one star, time ordered, one product per sector.

    Parameters
    ----------
    tic_id
        TIC identifier.
    time, flux, flux_err, quality
        BTJD time, normalised flux, its uncertainty and the product quality bits.
    flux_err_method
        Per cadence, how the uncertainty was obtained.
    sector, product
        Per cadence, the sector and the product used.
    cadence_s
        Per cadence, the exposure cadence in seconds.
    photometry
        Product to photometry method, for provenance.
    synthetic
        True when synthetic signals were injected.
    orbit_id, background
        Per cadence, the product's orbit identifier (``MISSING_ORBIT`` when it
        has none) and background (NaN when it has none); None when unknown
        (light curves built in tests), which the masks treat as missing.
    """

    tic_id: int
    time: np.ndarray
    flux: np.ndarray
    flux_err: np.ndarray
    quality: np.ndarray
    flux_err_method: np.ndarray
    sector: np.ndarray
    product: np.ndarray
    cadence_s: np.ndarray
    photometry: dict[str, str]
    synthetic: bool = False
    orbit_id: np.ndarray | None = None
    background: np.ndarray | None = None

    def sectors(self) -> list[int]:
        """Return the sectors present, sorted."""
        return [int(s) for s in np.unique(self.sector)]

    def product_by_sector(self) -> dict[int, str]:
        """Return the product used in each sector (that of its first cadence).

        Keys are in order of first appearance, as a loop over the cadences
        would give.
        """
        values, first = np.unique(self.sector, return_index=True)
        order = np.argsort(first, kind="stable")
        return {int(values[i]): str(self.product[first[i]]) for i in order}

    def with_flux(self, flux: np.ndarray, *, synthetic: bool) -> "StarLightCurve":
        """Return a copy with a different flux array."""
        return StarLightCurve(
            tic_id=self.tic_id,
            time=self.time,
            flux=flux,
            flux_err=self.flux_err,
            quality=self.quality,
            flux_err_method=self.flux_err_method,
            sector=self.sector,
            product=self.product,
            cadence_s=self.cadence_s,
            photometry=self.photometry,
            synthetic=self.synthetic or synthetic,
            orbit_id=self.orbit_id,
            background=self.background,
        )

    def subset(self, keep: np.ndarray) -> "StarLightCurve":
        """Return the cadences selected by the boolean array ``keep``."""
        return StarLightCurve(
            tic_id=self.tic_id,
            time=self.time[keep],
            flux=self.flux[keep],
            flux_err=self.flux_err[keep],
            quality=self.quality[keep],
            flux_err_method=self.flux_err_method[keep],
            sector=self.sector[keep],
            product=self.product[keep],
            cadence_s=self.cadence_s[keep],
            photometry=self.photometry,
            synthetic=self.synthetic,
            orbit_id=None if self.orbit_id is None else self.orbit_id[keep],
            background=None if self.background is None else self.background[keep],
        )


def choose_products(segments: pd.DataFrame, priority: Sequence[str]) -> dict[int, str]:
    """Return, per sector, the first product in priority order that has a segment."""
    rank = {product: index for index, product in enumerate(priority)}
    chosen: dict[int, str] = {}
    for sector, group in segments.groupby("sector"):
        available = [p for p in group["source_product"] if p in rank]
        if available:
            chosen[int(str(sector))] = min(available, key=rank.__getitem__)
    return chosen


def stitch(points: pd.DataFrame, segments: pd.DataFrame, priority: Sequence[str]) -> StarLightCurve:
    """Build the search light curve of one star.

    Parameters
    ----------
    points
        Cadence table of the star (``tic<id>_points.parquet``).
    segments
        Segment table of the star (``tic<id>_segments.parquet``).
    priority
        Product order from ``configs/search.toml``.

    Raises
    ------
    ValueError
        If the tables hold more than one star or no usable sector.
    """
    tics = set(points["tic_id"].unique())
    if len(tics) != 1:
        msg = f"points table holds {len(tics)} stars"
        raise ValueError(msg)
    missing = [c for c in ("orbit_id", "background") if c not in points.columns]
    if missing:
        msg = (
            f"points table lacks {missing}: it predates P3.0d; rebuild it from the cache "
            "with golge reingest"
        )
        raise ValueError(msg)
    chosen = choose_products(segments, priority)
    if not chosen:
        msg = "no sector has a product from the priority list"
        raise ValueError(msg)
    keep = np.array(
        [
            chosen.get(int(s)) == p
            for s, p in zip(points["sector"], points["source_product"], strict=True)
        ]
    )
    table = points[keep].sort_values("time_btjd")
    photometry = {
        str(p): str(m)
        for p, m in table[["source_product", "photometry_method"]]
        .drop_duplicates()
        .itertuples(index=False)
    }
    return StarLightCurve(
        tic_id=int(next(iter(tics))),
        time=table["time_btjd"].to_numpy(dtype=float),
        flux=table["flux_norm"].to_numpy(dtype=float),
        flux_err=table["flux_err"].to_numpy(dtype=float),
        quality=table["quality"].to_numpy(dtype=np.int64),
        flux_err_method=table["flux_err_method"].to_numpy(dtype=object),
        sector=table["sector"].to_numpy(dtype=int),
        product=table["source_product"].to_numpy(dtype=object),
        cadence_s=table["cadence_s"].to_numpy(dtype=float),
        photometry=photometry,
        orbit_id=table["orbit_id"].to_numpy(dtype=np.int64),
        background=table["background"].to_numpy(dtype=float),
    )


def load_star(lightcurve_dir: Path, tic_id: int, priority: Sequence[str]) -> StarLightCurve:
    """Read a star's fetched tables and stitch them."""
    points = pd.read_parquet(lightcurve_dir / f"tic{tic_id}_points.parquet")
    segments = pd.read_parquet(lightcurve_dir / f"tic{tic_id}_segments.parquet")
    return stitch(points, segments, priority)
