"""Ground and space archive light curves of one star: reading, times, errors (F3).

Pre-registered in ``docs/reports/p3-vetting.md`` (Part D, D4). Each reader
returns a table with ``time_btjd`` (BJD_TDB - 2457000), ``flux`` (relative),
``group`` (camera or field, filter, aperture), ``cut`` (the first documented
cut a point fails, empty when kept; D9) and ``good``. ``clean`` adds the
outlier rule of D9. ``prepare`` normalises each group by its median and
gives every point the robust scatter of its group times the group's red-noise
factor beta.
"""

import re
from collections.abc import Sequence
from io import BytesIO, StringIO
from typing import Any

import numpy as np
import pandas as pd
from astropy import units as u
from astropy.coordinates import EarthLocation, SkyCoord
from astropy.io import fits
from astropy.time import Time

BTJD_ZERO = 2457000.0  # TESS BJD offset (TESS Science Data Products Description)
GAIA_ZERO = (
    2455197.5  # Gaia epoch times: BJD(TCB) - 2455197.5 (Gaia DR3 data model, epoch photometry)
)
MAD_TO_SIGMA = (
    1.4826  # standard deviation of a normal distribution over its median absolute deviation
)
WASP_NAME = re.compile(r"1SWASP\s*J(\d{2})(\d{2})(\d{2}\.\d+)([+-])(\d{2})(\d{2})(\d{2}\.\d+)")
COLUMNS = ["time_btjd", "flux", "group", "good", "cut"]
KEPT = ""
NO_FLUX = "no finite positive flux"
OUTLIER = "outlier"
WASP_ZERO = 2453005.5  # SuperWASP DR1 TMID: seconds after this HJD (Butters et al. 2010, eq. 1)
WASP_CAMERA_DIGITS = 3  # an image ID begins with its camera number (Butters et al. 2010, 4.2.1)


def hjd_utc_to_btjd(hjd: np.ndarray, where: SkyCoord) -> np.ndarray:
    """Return BTJD (TDB, barycentric) for heliocentric Julian dates in UTC."""
    geocentre = EarthLocation.from_geocentric(0.0, 0.0, 0.0, unit=u.m)
    helio = Time(np.asarray(hjd, dtype=float), format="jd", scale="utc", location=geocentre)
    arrival = helio - helio.light_travel_time(where, "heliocentric")
    arrival = helio - arrival.light_travel_time(where, "heliocentric")
    bary = arrival.tdb + arrival.light_travel_time(where, "barycentric")
    return np.asarray(bary.jd - BTJD_ZERO, dtype=float)


def gaia_to_btjd(gaia_time: np.ndarray) -> np.ndarray:
    """Return BTJD (TDB) for Gaia epoch times (BJD in TCB minus 2455197.5)."""
    tcb = Time(np.asarray(gaia_time, dtype=float) + GAIA_ZERO, format="jd", scale="tcb")
    return np.asarray(tcb.tdb.jd - BTJD_ZERO, dtype=float)


def magnitude_flux(mag: np.ndarray) -> np.ndarray:
    """Return relative flux 10^(-0.4 mag)."""
    return np.asarray(10.0 ** (-0.4 * np.asarray(mag, dtype=float)))


def wasp_position(name: str) -> tuple[float, float] | None:
    """Return the J2000 position (degrees) encoded in a SuperWASP object name."""
    found = WASP_NAME.search(name)
    if not found:
        return None
    h, m, s, sign, d, dm, ds = found.groups()
    ra = 15.0 * (int(h) + int(m) / 60.0 + float(s) / 3600.0)
    dec = int(d) + int(dm) / 60.0 + float(ds) / 3600.0
    return ra, -dec if sign == "-" else dec


def wasp_objects(page: str) -> list[str]:
    """Return the SuperWASP object names a search page links to (``/csv?object=...``)."""
    names = re.findall(r"/csv\?object=([^\"'&<>]+)", page)
    out: list[str] = []
    for raw in names:
        name = re.sub(r"%([0-9A-Fa-f]{2})", lambda g: chr(int(g.group(1), 16)), raw)
        if name not in out:
            out.append(name)
    return out


def points(
    time: np.ndarray,
    flux: np.ndarray,
    group: str | Sequence[str] | pd.Series,
    cuts: Sequence[tuple[str, np.ndarray]],
) -> pd.DataFrame:
    """Return a points table; ``cut`` holds the first cut a point fails, in the order given."""
    time = np.asarray(time, dtype=float)
    flux = np.asarray(flux, dtype=float)
    cut = np.full(len(time), KEPT, dtype=object)
    no_flux = ~(np.isfinite(time) & np.isfinite(flux) & (flux > 0))
    for reason, fails in ((NO_FLUX, no_flux), *cuts):
        cut[(cut == KEPT) & np.asarray(fails, dtype=bool)] = reason
    return pd.DataFrame(
        {"time_btjd": time, "flux": flux, "group": group, "good": cut == KEPT, "cut": cut}
    )


def read_wasp(data: bytes, where: SkyCoord, tamuz_flag: int) -> pd.DataFrame:
    """Return a SuperWASP DR1 FITS light curve: TAMUZ-corrected flux, FLAG kept as a cut."""
    with fits.open(BytesIO(data)) as hdul:
        table = hdul["PHOTOMETRY"].data
        tmid = np.asarray(table["TMID"], dtype=float)
        flux = np.asarray(table["TAMFLUX2"], dtype=float)
        flag = np.asarray(table["FLAG"], dtype=int)
        camera = [str(i).strip()[:WASP_CAMERA_DIGITS] for i in table["IMAGEID"]]
    if not len(tmid):
        return pd.DataFrame(columns=COLUMNS)
    return points(
        hjd_utc_to_btjd(tmid / 86400.0 + WASP_ZERO, where),
        flux,
        ["camera " + c for c in camera],
        [(f"FLAG not {tamuz_flag} (no TAMUZ correction)", flag != tamuz_flag)],
    )


def read_ztf(text: str, where: SkyCoord, chi_max: float, saturation_mag: float) -> pd.DataFrame:
    """Return ZTF light curves (IRSA CSV), one group per object (field, CCD quadrant, filter).

    Cuts in order: ``catflags`` not 0, ``chi`` above ``chi_max``, the whole
    light curve when its median magnitude is brighter than ``saturation_mag``,
    and a magnitude fainter than the epoch's ``limitmag``.
    """
    table = pd.read_csv(StringIO(text))
    if table.empty:
        return pd.DataFrame(columns=COLUMNS)
    group = table["oid"].astype(str) + " " + table["filtercode"].astype(str)
    mag = table["mag"].to_numpy(dtype=float)
    median = pd.Series(mag).groupby(group.to_numpy()).transform("median").to_numpy()
    return points(
        hjd_utc_to_btjd(table["hjd"].to_numpy(dtype=float), where),
        magnitude_flux(mag),
        group,
        [
            ("catflags not 0", table["catflags"].to_numpy() != 0),
            (f"chi above {chi_max:g}", ~(table["chi"].to_numpy(dtype=float) <= chi_max)),
            (
                f"light curve brighter than {saturation_mag:g} mag (saturation)",
                median < saturation_mag,
            ),
            ("fainter than limitmag", ~(mag <= table["limitmag"].to_numpy(dtype=float))),
        ],
    )


def read_asassn(text: str) -> pd.DataFrame:
    """Return an ASAS-SN Sky Patrol V3 stellar CSV light curve (``bjd`` is BJD_TDB)."""
    table = pd.read_csv(StringIO(text), comment="#", float_precision="round_trip")
    if table.empty:
        return pd.DataFrame(columns=COLUMNS)
    return points(
        table["bjd"].to_numpy(dtype=float) - BTJD_ZERO,
        table["flux"].to_numpy(dtype=float),
        table["camera"].astype(str)
        + " "
        + table["band"].astype(str)
        + " "
        + table["aperture"].astype(str),
        [
            ("quality not 0", table["quality"].to_numpy() != 0),
            ("not detected", table["detected"].to_numpy() != 1),
            ("no limit", ~np.isfinite(table["limit"].to_numpy(dtype=float))),
        ],
    )


def read_gaia(table: pd.DataFrame) -> pd.DataFrame:
    """Return the G-band transits of a Gaia DR3 epoch-photometry table."""
    if table.empty:
        return pd.DataFrame(columns=COLUMNS)
    rejected = np.zeros(len(table), dtype=bool)
    for name in ("rejected_by_photometry", "variability_flag_g_reject"):
        if name in table:
            rejected |= table[name].astype(str).str.lower().eq("true").to_numpy()
    return points(
        gaia_to_btjd(table["g_transit_time"].to_numpy(dtype=float)),
        table["g_transit_flux"].to_numpy(dtype=float),
        "G",
        [("rejected by Gaia", rejected)],
    )


def clean(table: pd.DataFrame, depth: float, n_sigma: float) -> pd.DataFrame:
    """Return the table with outliers cut: per group, beyond ``depth`` + ``n_sigma`` scatters."""
    out = table.copy()
    if out.empty:
        return out
    flux = pd.to_numeric(out["flux"], errors="coerce").to_numpy(dtype=float)
    cut = out["cut"].to_numpy(dtype=object).copy()
    for _, rows in out.groupby("group", sort=False):
        index = out.index.get_indexer(rows.index)
        kept = index[cut[index] == KEPT]
        if len(kept) < 2:  # noqa: PLR2004 - a scatter needs two points
            continue
        norm = flux[kept] / np.median(flux[kept])
        scatter = MAD_TO_SIGMA * float(np.median(np.abs(norm - np.median(norm))))
        far = np.abs(norm - 1.0) > depth + n_sigma * scatter
        cut[kept[far]] = OUTLIER
    out["cut"] = cut
    out["good"] = cut == KEPT
    return out


def cut_counts(table: pd.DataFrame) -> dict[str, int]:
    """Return how many points each cut removed, and how many were kept."""
    if table.empty:
        return {"kept": 0}
    counts = table["cut"].value_counts()
    return {"kept" if k == KEPT else str(k): int(v) for k, v in counts.items()}


def red_noise(time: np.ndarray, residual: np.ndarray, sigma: float, t14: float) -> float:
    """Return beta: the scatter of T14 bin means over its white-noise value, at least 1.

    Pont, Zucker & Queloz (2006): beta is the ratio of the measured scatter
    of binned residuals to the scatter that white noise of the same point
    scatter would give. Bins of fewer than two points are left out.
    """
    if not np.isfinite(sigma) or sigma <= 0 or len(time) < 2:  # noqa: PLR2004 - a scatter needs two points
        return 1.0
    bins = np.floor((time - time.min()) / t14).astype(np.int64)
    _, inverse, counts = np.unique(bins, return_inverse=True, return_counts=True)
    sums = np.bincount(inverse, weights=residual)
    use = counts >= 2  # noqa: PLR2004 - a bin mean with a scatter needs two points
    if not use.any():
        return 1.0
    z = sums[use] / counts[use] * np.sqrt(counts[use]) / sigma
    return max(1.0, float(np.sqrt(np.mean(z**2))))


def prepare(table: pd.DataFrame, t14: float, *, removed_too: bool = False) -> pd.DataFrame:
    """Return the good points normalised per group, with ``sigma`` (robust scatter x beta).

    With ``removed_too``, every point with a finite positive flux is used,
    whatever cut removed it: the fold that checks the cuts (D9).
    """
    flux = pd.to_numeric(table["flux"], errors="coerce").to_numpy(dtype=float)
    time = pd.to_numeric(table["time_btjd"], errors="coerce").to_numpy(dtype=float)
    keep = table["good"].astype("boolean").fillna(value=False).to_numpy(dtype=bool)
    if removed_too:
        keep = flux > 0
    good = table.assign(flux=flux, time_btjd=time)[keep & np.isfinite(flux) & np.isfinite(time)]
    parts = []
    for group, rows in good.groupby("group", sort=True):
        flux = rows["flux"].to_numpy(dtype=float)
        median = float(np.median(flux))
        if not np.isfinite(median) or median <= 0:
            continue
        norm = flux / median
        scatter = MAD_TO_SIGMA * float(np.median(np.abs(norm - np.median(norm))))
        beta = red_noise(rows["time_btjd"].to_numpy(dtype=float), norm - 1.0, scatter, t14)
        parts.append(
            pd.DataFrame(
                {
                    "time_btjd": rows["time_btjd"].to_numpy(dtype=float),
                    "flux": norm,
                    "sigma": np.full(len(rows), scatter * beta),
                    "group": str(group),
                    "scatter": scatter,
                    "beta": beta,
                }
            )
        )
    if not parts:
        return pd.DataFrame(columns=["time_btjd", "flux", "sigma", "group", "scatter", "beta"])
    return pd.concat(parts, ignore_index=True).sort_values("time_btjd", ignore_index=True)


def summary(prepared: pd.DataFrame) -> dict[str, Any]:
    """Return an archive's span, points and per-group scatter and beta."""
    if prepared.empty:
        return {"points": 0}
    table = prepared.groupby("group").agg(
        points=("flux", "size"), scatter=("scatter", "first"), beta=("beta", "first")
    )
    groups = {str(k): dict(v) for k, v in table.to_dict("index").items()}
    return {
        "points": len(prepared),
        "first_btjd": float(prepared["time_btjd"].min()),
        "last_btjd": float(prepared["time_btjd"].max()),
        "groups": groups,
    }
