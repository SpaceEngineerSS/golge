"""Neighbour blends (test T2) and the depth through two apertures (test T5).

Pre-registered in ``docs/reports/p3-vetting.md`` (A2, T2 and T5); levels in
``configs/exploratory.toml [vetting]``.
"""

from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
import pandas as pd


def needed_depth(depth: float, g_target: float, g_neighbour: np.ndarray) -> np.ndarray:
    """Return the eclipse depth each neighbour would need to cause the observed depth.

    With all of the neighbour's flux in the aperture, the least it could need:
    depth x (1 + F_target / F_neighbour) = depth x (1 + 10^(0.4 (G_n - G_t))).
    """
    return depth * (1.0 + 10.0 ** (0.4 * (np.asarray(g_neighbour, dtype=float) - g_target)))


def neighbour_table(
    gaia: pd.DataFrame, target_source_id: int, depth: float, max_needed: float
) -> pd.DataFrame:
    """Return the Gaia neighbours but the target, the depth each needs, and whether it is ruled out.

    ``gaia`` holds ``source_id``, ``phot_g_mean_mag`` and ``separation_arcsec``.
    A neighbour without a G magnitude cannot be ruled out.
    """
    own = gaia["source_id"].astype("int64") == int(target_source_id)
    if not own.any():
        msg = f"Gaia DR3 {target_source_id} is not among the sources of the cone"
        raise ValueError(msg)
    g_target = float(gaia.loc[own, "phot_g_mean_mag"].iloc[0])
    others = gaia[~own].copy()
    others["delta_g"] = pd.to_numeric(others["phot_g_mean_mag"], errors="coerce") - g_target
    others["needed_depth"] = needed_depth(depth, g_target, others["phot_g_mean_mag"].to_numpy())
    others["ruled_out"] = others["needed_depth"] > max_needed
    return others.sort_values("separation_arcsec").reset_index(drop=True)


def verdict(table: pd.DataFrame) -> tuple[str, str]:
    """Return T2's result: PASS when every neighbour is ruled out, else INCONCLUSIVE."""
    left = table[~table["ruled_out"].astype(bool)]
    if left.empty:
        return "PASS", f"{len(table)} Gaia neighbours within the radius, none bright enough"
    names = ", ".join(
        f"Gaia DR3 {int(source)} ({float(sep):.0f} arcsec, dG {float(dg):+.2f}, "
        f"needs {100 * float(need):.0f} %)"
        for source, sep, dg, need in zip(
            left["source_id"],
            left["separation_arcsec"],
            left["delta_g"],
            left["needed_depth"],
            strict=True,
        )
    )
    return "INCONCLUSIVE", f"not ruled out: {names}"


def circle_mask(shape: tuple[int, int], centre: tuple[float, float], radius: float) -> np.ndarray:
    """Return the pixels whose centres lie within ``radius`` of ``centre`` (column, row)."""
    rows, cols = np.indices(shape)
    return np.asarray(np.hypot(cols - centre[0], rows - centre[1]) <= radius, dtype=bool)


def place_mask(
    mask: np.ndarray,
    mask_origin: tuple[int, int],
    cutout_shape: tuple[int, int],
    cutout_origin: tuple[int, int],
) -> np.ndarray:
    """Return an aperture mask moved onto a cutout by the CCD (column, row) of both origins."""
    out = np.zeros(cutout_shape, dtype=bool)
    dc = int(mask_origin[0]) - int(cutout_origin[0])
    dr = int(mask_origin[1]) - int(cutout_origin[1])
    for r, c in zip(*np.nonzero(mask), strict=True):
        rr, cc = r + dr, c + dc
        if 0 <= rr < cutout_shape[0] and 0 <= cc < cutout_shape[1]:
            out[rr, cc] = True
    return out


def aperture_depth(
    cube: np.ndarray, mask: np.ndarray, inside: np.ndarray, outside: np.ndarray
) -> tuple[float, float]:
    """Return the fractional depth of the summed flux through ``mask`` and its error."""
    flux = np.nansum(cube[:, mask], axis=1)
    base = float(np.mean(flux[outside]))
    drop = base - float(np.mean(flux[inside]))
    error = float(
        np.sqrt(
            np.var(flux[inside], ddof=1) / max(int(inside.sum()), 1)
            + np.var(flux[outside], ddof=1) / max(int(outside.sum()), 1)
        )
    )
    return drop / base, error / base


def depth_map(cube: np.ndarray, inside: np.ndarray, outside: np.ndarray) -> np.ndarray:
    """Return the per-pixel flux drop (out minus in), in the cube's flux units."""
    return np.asarray(np.nanmean(cube[outside], axis=0) - np.nanmean(cube[inside], axis=0))


def aperture_verdict(  # noqa: PLR0913, PLR0917 - the measured depths and both products'
    spoc_mask_depth: tuple[float, float],
    spoc_depth: tuple[float, float],
    circle_depths: Mapping[float, tuple[float, float]],
    qlp_depth: tuple[float, float],
    peak_on: str,
    cfg: Mapping[str, Any],
) -> tuple[str, str]:
    """Return T5's result.

    ``peak_on`` is "target" when the per-pixel map peaks within one pixel of
    the target, otherwise the name of the star it peaks on (or "none").
    """
    sigma = float(cfg["aperture_sigma"])

    def agree(a: tuple[float, float], b: tuple[float, float]) -> bool:
        return abs(a[0] - b[0]) <= sigma * float(np.hypot(a[1], b[1]))

    spoc_ok = agree(spoc_mask_depth, spoc_depth)
    radii = [r for r, d in circle_depths.items() if agree(d, qlp_depth)]
    text = (
        f"SPOC mask {1e3 * spoc_mask_depth[0]:.1f} ppt vs TESS-SPOC {1e3 * spoc_depth[0]:.1f} ppt; "
        f"QLP {1e3 * qlp_depth[0]:.1f} ppt matched at radii {radii or 'none'}; "
        f"map peaks on {peak_on}"
    )
    if spoc_ok and radii:
        if peak_on == "target":
            return "PASS", text
        return "FAIL", text
    return "INCONCLUSIVE", text


def nearest_star(
    stars: Sequence[tuple[str, float, float]], point: tuple[float, float], within_px: float
) -> str:
    """Return the name of the star nearest a pixel position, or "none" beyond ``within_px``."""
    best, name = within_px, "none"
    for label, col, row in stars:
        distance = float(np.hypot(col - point[0], row - point[1]))
        if distance <= best:
            best, name = distance, label
    return name
