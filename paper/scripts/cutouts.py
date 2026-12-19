"""Read a cached TESScut cube the way the vetting and follow-up runs read it.

The same steps as ``scripts/p3_vetting.py`` (``tesscut`` and
``remove_background``), without its download: the paper reads only the
cutouts in the TIKE archive (``tike:cache/tesscut``) and stops when one is
missing.
"""

from dataclasses import dataclass

import numpy as np
from astropy.io import fits
from astropy.wcs import WCS
from astropy.wcs.utils import proj_plane_pixel_scales

import paperlib
from golge.config import load_config

BACKGROUND_SHARE = 1.0 / 3.0  # as scripts/p3_vetting.py: the faintest third gives the background


@dataclass(frozen=True)
class Cutout:
    """One sector's cube with its times, good cadences and WCS."""

    sector: int
    time: np.ndarray
    good: np.ndarray
    cube: np.ndarray
    wcs: WCS
    arcsec_per_px: float
    source: paperlib.Source


def remove_background(cube: np.ndarray) -> np.ndarray:
    """Return the cube less, per cadence, the median of its faintest pixels."""
    level = np.nanmedian(cube, axis=0)
    faint = level <= np.nanquantile(level, BACKGROUND_SHARE)
    background = np.nanmedian(cube[:, faint], axis=1)
    return np.asarray(cube - background[:, None, None])


def read(tic: int, sector: int) -> Cutout:
    """Return the cached cutout of ``tic`` in ``sector``; stop if it is not in the archive."""
    size = int(load_config("exploratory")["vetting"]["cutout_px"])
    source = paperlib.Source("tike", f"cache/tesscut/tic{tic}_s{sector:04d}_{size}px.fits")
    if not source.exists():
        msg = f"{source} is missing; the paper does not download cutouts"
        raise SystemExit(msg)
    with fits.open(source.path) as hdul:
        table = hdul[1].data
        flux = np.asarray(table["FLUX"], dtype=float)
        times = np.asarray(table["TIME"], dtype=float)
        quality = np.asarray(table["QUALITY"])
        wcs = WCS(hdul[2].header)
    good = (quality == 0) & np.isfinite(times) & np.isfinite(flux).any(axis=(1, 2))
    scale = float(np.mean(proj_plane_pixel_scales(wcs)) * 3600.0)
    return Cutout(sector, times, good, remove_background(flux), wcs, scale, source)
