"""MAST queries: short-cadence history, sector observability and HLSP light curves."""

import logging
from collections.abc import Callable, Sequence

import numpy as np
from astropy.coordinates import SkyCoord
from astropy.table import Table
from astroquery.mast import Observations, Tesscut

from golge.endpoints import endpoint
from golge.mast_limit import limited
from golge.net import EndpointError, network_backoff, retry_transient

_LOG = logging.getLogger(__name__)

# MAST provenance names of the HLSP light-curve products read by golge.
PRODUCTS = ("QLP", "TESS-SPOC", "TGLC")

# File-name prefixes from each product's MAST readme.
_PREFIXES = {"hlsp_qlp_": "QLP", "hlsp_tess-spoc_": "TESS-SPOC", "hlsp_tglc_": "TGLC"}


def _call[T](description: str, func: Callable[[], T]) -> T:
    # astroquery raises several unrelated exception types; report them uniformly.
    # Transient server and network failures are retried first (golge.net).
    try:
        # One attempt per shared MAST slot (golge.mast_limit); none held while backing off.
        return retry_transient(limited(func), network_backoff(), description)
    except Exception as exc:
        status = getattr(getattr(exc, "response", None), "status_code", None)
        url = endpoint("mast", "doc")
        raise EndpointError(
            url, status, f"{description} failed: {type(exc).__name__}: {exc}"
        ) from exc


def short_cadence_sectors(tic_id: int, exptimes_s: Sequence[float]) -> list[int]:
    """Return sectors with TESS mission time series at the given exposure times.

    Not the FFI-only test since 2026-12-02: that reads the official target
    lists (``golge.data.target_lists``; ADR 0001). Kept to compare the two.

    Parameters
    ----------
    tic_id
        TIC identifier.
    exptimes_s
        Exposure times that count as short cadence (2-min and 20-s data).

    Returns
    -------
    list of int
        Sorted sectors; empty for an FFI-only star.
    """
    observations = _call(
        f"short-cadence query for TIC {tic_id}",
        lambda: Observations.query_criteria(
            obs_collection="TESS", target_name=str(tic_id), dataproduct_type="timeseries"
        ),
    )
    if len(observations) == 0:
        return []
    exptimes = np.asarray(observations["t_exptime"], dtype=float)
    short = np.isin(np.round(exptimes), np.round(np.asarray(exptimes_s, dtype=float)))
    return sorted({int(s) for s in np.asarray(observations["sequence_number"])[short]})


def observed_ccds(ra_deg: float, dec_deg: float) -> list[tuple[int, int, int]]:
    """Return (sector, camera, ccd) for every FFI that covers a position, according to TESScut."""
    table = _call(
        f"TESScut sector query at ({ra_deg:.5f}, {dec_deg:.5f})",
        lambda: Tesscut.get_sectors(coordinates=SkyCoord(ra_deg, dec_deg, unit="deg")),
    )
    if len(table) == 0:
        return []
    rows = zip(table["sector"], table["camera"], table["ccd"], strict=True)
    return sorted({(int(s), int(cam), int(ccd)) for s, cam, ccd in rows})


def product_observations(tic_id: int) -> Table:
    """Return the HLSP time-series observations (QLP, TESS-SPOC, TGLC) for a TIC."""
    return _call(
        f"HLSP query for TIC {tic_id}",
        lambda: Observations.query_criteria(
            target_name=str(tic_id),
            provenance_name=list(PRODUCTS),
            dataproduct_type="timeseries",
        ),
    )


def product_sectors(observations: Table) -> dict[str, list[int]]:
    """Group HLSP observations into sorted sector lists per product."""
    sectors: dict[str, set[int]] = {product: set() for product in PRODUCTS}
    for provenance, sector in zip(
        observations["provenance_name"], observations["sequence_number"], strict=True
    ):
        if str(provenance) in sectors:
            sectors[str(provenance)].add(int(sector))
    return {product: sorted(values) for product, values in sectors.items()}


def light_curve_products(observations: Table) -> Table:
    """Return the light-curve file entries (not target pixel files) for observations."""
    products = _call("product list query", lambda: Observations.get_product_list(observations))
    names = [str(name) for name in products["productFilename"]]
    keep = [name.endswith(("_llc.fits", "_lc.fits")) for name in names]
    return Table(products[keep])


def product_from_filename(file_name: str) -> str:
    """Return the product a HLSP file belongs to, from its documented name prefix.

    Raises
    ------
    ValueError
        If the name has none of the known prefixes.
    """
    for prefix, product in _PREFIXES.items():
        if file_name.startswith(prefix):
            return product
    msg = f"unrecognised HLSP file name: {file_name}"
    raise ValueError(msg)
