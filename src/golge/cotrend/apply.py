"""Applying ensemble cotrending bases to a star's QLP light curve (ADR 0004).

Bases are stored per (sector, camera, ccd) as ``s<sector>_c<camera>_<ccd>.npz``
with the cadence times and the basis vectors, and a JSON sidecar with the
method, number of components, number of stars and the sha256 of the sorted
star list. A star's QLP sector is corrected by fitting the basis (matched to
the star's cadences by time) to its residuals on its good cadences and
dividing the flux by (1 + model). Cadences where the basis is undefined are
set to NaN (dropped); times are matched to the nearest basis cadence within
half a cadence (``_matched``). A window can be excluded from the fit (the
masked pass); the model is still evaluated there.
"""

import hashlib
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np

from golge.cotrend.basis import fit
from golge.data.atomic import replacing, write_text
from golge.search.stitch import StarLightCurve

Key = tuple[int, int, int]


def basis_file(directory: Path, key: Key) -> Path:
    """Return the path of the basis of one (sector, camera, ccd)."""
    sector, camera, ccd = key
    return directory / f"s{sector:04d}_c{camera}_{ccd}.npz"


def save_basis(
    directory: Path, key: Key, time: np.ndarray, vectors: np.ndarray, meta: Mapping[str, Any]
) -> Path:
    """Write one basis and its sidecar; return the basis path."""
    directory.mkdir(parents=True, exist_ok=True)
    path = basis_file(directory, key)
    # The basis file marks the CCD-sector as having a basis
    # (golge.cotrend.stream_bases.status): the sidecar first, the basis last,
    # each whole or not at all.
    write_text(path.with_suffix(".json"), json.dumps(dict(meta), indent=2))
    with replacing(path) as partial, partial.open("wb") as handle:
        np.savez_compressed(handle, time=time, vectors=vectors)
    return path


def load_bases(directory: Path) -> dict[Key, tuple[np.ndarray, np.ndarray]]:
    """Return every stored basis of a directory by (sector, camera, ccd)."""
    out: dict[Key, tuple[np.ndarray, np.ndarray]] = {}
    if not directory.is_dir():
        return out
    for path in sorted(directory.glob("s*_c*_*.npz")):
        sector, camera_ccd = path.stem[1:].split("_c")
        camera, ccd = camera_ccd.split("_")
        with np.load(path) as data:
            out[(int(sector), int(camera), int(ccd))] = (data["time"], data["vectors"])
    return out


def bases_digest(directory: Path) -> str:
    """Return one sha256 over every basis file of a directory, or "" if none."""
    files = sorted(directory.glob("s*_c*_*.npz")) if directory.is_dir() else []
    if not files:
        return ""
    digest = hashlib.sha256()
    for path in files:
        digest.update(path.name.encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


def _matched(basis: tuple[np.ndarray, np.ndarray], time: np.ndarray) -> np.ndarray:
    """Return the basis vectors at the given times (NaN where the basis has no cadence).

    A time takes the nearest basis cadence within half the basis cadence
    spacing: barycentric times of one cadence differ between stars of a CCD
    by seconds, much less than half a cadence (100 s at 200 s cadence).
    """
    grid, vectors = basis
    out = np.full((vectors.shape[0], time.size), np.nan)
    if grid.size == 0 or time.size == 0:
        return out
    tolerance = 0.5 * float(np.median(np.diff(grid))) if grid.size > 1 else np.inf
    right = np.clip(np.searchsorted(grid, time), 0, grid.size - 1)
    left = np.clip(right - 1, 0, grid.size - 1)
    nearest = np.where(np.abs(grid[left] - time) <= np.abs(grid[right] - time), left, right)
    hit = np.abs(grid[nearest] - time) < tolerance
    out[:, hit] = vectors[:, nearest[hit]]
    return out


def cotrend_sector(
    flux: np.ndarray,
    time: np.ndarray,
    good: np.ndarray,
    basis: tuple[np.ndarray, np.ndarray],
    exclude: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """Return (corrected flux, model) for one sector of one star."""
    use = good & np.isfinite(flux)
    median = float(np.median(flux[use])) if use.any() else np.nan
    residual = np.where(use, flux / median - 1.0, np.nan)
    model = fit(_matched(basis, time), residual, exclude)
    corrected = np.where(np.isfinite(model), flux / (1.0 + model), np.nan)
    return corrected, model


def cotrend(
    lc: StarLightCurve,
    good: np.ndarray,
    bases: Mapping[Key, tuple[np.ndarray, np.ndarray]],
    placements: Mapping[int, tuple[int, int]],
    products: Sequence[str],
) -> tuple[np.ndarray, list[int]]:
    """Return the star's flux with every covered sector cotrended, and those sectors.

    A sector is cotrended when its product is in ``products`` and a basis exists
    for its (sector, camera, ccd); other sectors keep their flux.
    """
    flux = lc.flux.copy()
    done = []
    for sector in np.unique(lc.sector):
        members = lc.sector == sector
        if str(lc.product[members][0]) not in products or int(sector) not in placements:
            continue
        key = (int(sector), *placements[int(sector)])
        if key not in bases:
            continue
        flux[members], _ = cotrend_sector(
            lc.flux[members], lc.time[members], good[members], bases[key]
        )
        done.append(int(sector))
    return flux, done
