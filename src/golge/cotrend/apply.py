"""Applying ensemble cotrending bases to a star's QLP light curve (ADR 0004).

Bases are stored per (sector, camera, ccd) as ``s<sector>_c<camera>_<ccd>.npz``
with the cadence times and the basis vectors, and a JSON sidecar with the
method, number of components, number of stars and the sha256 of the sorted
star list. A star's QLP sector is corrected by fitting the basis (matched to
the star's cadences by time) to its residuals on its good cadences and
dividing the flux by (1 + model). Cadences where the basis is undefined are
set to NaN (dropped). A window can be excluded from the fit (the masked pass);
the model is still evaluated there.
"""

import hashlib
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np

from golge.cotrend.basis import fit
from golge.search.stitch import StarLightCurve

Key = tuple[int, int, int]
TIME_DECIMALS = 4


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
    np.savez_compressed(path, time=time, vectors=vectors)
    path.with_suffix(".json").write_text(json.dumps(dict(meta), indent=2), encoding="utf-8")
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
    """Return the basis vectors at the given times (NaN where the basis has no cadence)."""
    grid, vectors = basis
    index = {round(float(t), TIME_DECIMALS): i for i, t in enumerate(grid)}
    columns = np.array([index.get(round(float(t), TIME_DECIMALS), -1) for t in time])
    out = np.full((vectors.shape[0], time.size), np.nan)
    hit = columns >= 0
    out[:, hit] = vectors[:, columns[hit]]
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
