"""The arrays behind the follow-up's figures, saved beside followup.json.

docs/reports/p3-vetting.md, Part D: the follow-up's figures are drawn from
these files, so that they can be drawn again without running it.

- ``posterior_samples.parquet``: the equal-weight posterior samples of the
  event's fit, one column per parameter.
- ``period_grid.parquet``: the period grid of F2 and F3, with the periods TESS
  excludes and, per archive, the periods it tested, excluded and found an
  event at, and the folded depth and its error.
- ``prf_images.fits``: F4's images: out of and in the event, their
  difference, the fitted model and residual of each, the fit mask and the
  weights; the shift and the shares in the primary header.
- ``prf_bootstrap.parquet``: the target's share and the summed drop of every
  bootstrap draw of F4.
"""

import logging
from collections.abc import Mapping, Sequence
from pathlib import Path

import numpy as np
import pandas as pd
from astropy.io import fits

from golge.followup.prf import Fit

log = logging.getLogger(__name__)

SAMPLES = "posterior_samples.parquet"
GRID = "period_grid.parquet"
PRF = "prf_images.fits"
BOOTSTRAP = "prf_bootstrap.parquet"
PRF_IMAGES = (
    "out",
    "in",
    "difference",
    "model_out",
    "model_in",
    "residual_out",
    "residual_in",
    "mask",
    "weight",
)


def column(name: str) -> str:
    """Return a data set's name as a column suffix ("Gaia DR4" -> "Gaia_DR4")."""
    return name.replace(" ", "_").replace("-", "_")


def write_samples(out: Path, samples: Mapping[str, np.ndarray]) -> Path:
    """Write the posterior samples, one column per parameter, and return the file."""
    lengths = {len(np.asarray(v)) for v in samples.values()}
    if len(lengths) != 1:
        msg = f"posterior samples of unequal length: {sorted(lengths)}"
        raise ValueError(msg)
    path = out / SAMPLES
    pd.DataFrame({k: np.asarray(v, dtype=float) for k, v in samples.items()}).to_parquet(
        path, index=False
    )
    log.info("posterior samples written: %s", path)
    return path


def grid_table(  # noqa: PLR0913 - the grid and the five per-data-set arrays
    grid_p: np.ndarray,
    excluded: Mapping[str, np.ndarray],
    *,
    tested: Mapping[str, np.ndarray],
    found: Mapping[str, np.ndarray],
    depth: Mapping[str, np.ndarray],
    error: Mapping[str, np.ndarray],
) -> pd.DataFrame:
    """Return the period grid with one column per data set and quantity.

    ``excluded`` holds every data set (TESS included); the others hold the
    archives that were judged.
    """
    table: dict[str, np.ndarray] = {"period_days": np.asarray(grid_p, dtype=float)}
    for prefix, arrays, kind in (
        ("excluded", excluded, bool),
        ("tested", tested, bool),
        ("found", found, bool),
        ("depth", depth, float),
        ("error", error, float),
    ):
        for name, raw in arrays.items():
            values = np.asarray(raw, dtype=kind)
            if values.shape != table["period_days"].shape:
                msg = f"{prefix} of {name} does not match the grid"
                raise ValueError(msg)
            table[f"{prefix}_{column(name)}"] = values
    return pd.DataFrame(table)


def write_grid(out: Path, table: pd.DataFrame) -> Path:
    """Write the period grid table and return the file."""
    path = out / GRID
    table.to_parquet(path, index=False)
    log.info("period grid written: %s (%d periods)", path, len(table))
    return path


def model_image(stars: Sequence[np.ndarray], fit: Fit) -> np.ndarray:
    """Return the image a flux fit predicts: each star's PRF times its flux, plus the background."""
    image = np.full(stars[0].shape, fit.background, dtype=float)
    for flux, star in zip(fit.fluxes, stars, strict=True):
        image += float(flux) * star
    return image


def prf_images(  # noqa: PLR0913 - the two images, the fit inputs and the two fits
    out_image: np.ndarray,
    in_image: np.ndarray,
    stars: Sequence[np.ndarray],
    fits_out_in: tuple[Fit, Fit],
    *,
    mask: np.ndarray,
    weight: np.ndarray,
) -> dict[str, np.ndarray]:
    """Return F4's images by name (``PRF_IMAGES``)."""
    fit_out, fit_in = fits_out_in
    model_out, model_in = model_image(stars, fit_out), model_image(stars, fit_in)
    return {
        "out": out_image,
        "in": in_image,
        "difference": out_image - in_image,
        "model_out": model_out,
        "model_in": model_in,
        "residual_out": out_image - model_out,
        "residual_in": in_image - model_in,
        "mask": mask.astype(np.int16),
        "weight": weight,
    }


def write_prf(
    out: Path, images: Mapping[str, np.ndarray], header: Mapping[str, float | int | str]
) -> Path:
    """Write F4's images as one FITS file, an extension per image, and return the file."""
    missing = [name for name in PRF_IMAGES if name not in images]
    if missing:
        msg = f"PRF images missing: {missing}"
        raise ValueError(msg)
    long_keys = [key for key in header if len(key) > 8]  # noqa: PLR2004 - FITS keyword length
    if long_keys:
        msg = f"FITS keywords longer than 8 characters: {long_keys}"
        raise ValueError(msg)
    primary = fits.PrimaryHDU()
    for key, value in header.items():
        primary.header[key.upper()] = value
    hdus = [primary] + [
        fits.ImageHDU(np.asarray(images[name]), name=name.upper()) for name in PRF_IMAGES
    ]
    path = out / PRF
    fits.HDUList(hdus).writeto(path, overwrite=True)
    log.info("PRF images written: %s", path)
    return path


def read_prf(out: Path) -> tuple[dict[str, np.ndarray], dict[str, object]]:
    """Return F4's images by name and the primary header's values."""
    with fits.open(out / PRF) as hdul:
        images = {name: np.asarray(hdul[name.upper()].data) for name in PRF_IMAGES}
        header = {k: hdul[0].header[k] for k in hdul[0].header if k not in fits.PrimaryHDU().header}
    return images, header


def write_bootstrap(out: Path, target_share: Sequence[float], total: Sequence[float]) -> Path:
    """Write the target's share and the summed drop of each bootstrap draw."""
    path = out / BOOTSTRAP
    pd.DataFrame(
        {"share_target": np.asarray(target_share, float), "drop_total": np.asarray(total, float)}
    ).to_parquet(path, index=False)
    log.info("PRF bootstrap written: %s (%d draws)", path, len(target_share))
    return path
