"""TESS Input Catalog v8.2 through the MAST catalog service."""

import functools
from collections.abc import Sequence
from dataclasses import dataclass

from astropy import units as u
from astropy.coordinates import SkyCoord
from astropy.table import Table, vstack
from astroquery.mast import Catalogs

from golge.config import load_config
from golge.endpoints import endpoint
from golge.mast_limit import limited
from golge.net import network_backoff, retry_transient


@dataclass(frozen=True, slots=True)
class TICv82:
    """TIC v8.2 (Stassun et al. 2019; Paegert et al. 2021) served by MAST.

    Parameters
    ----------
    columns
        Columns kept from the service response.
    ids_per_query
        Identifiers per request.
    """

    columns: tuple[str, ...]
    ids_per_query: int

    @property
    def name(self) -> str:
        """Catalog name."""
        return "TIC"

    @property
    def release(self) -> str:
        """Release label."""
        return "8.2"

    @property
    def provenance_url(self) -> str:
        """MAST service documentation URL."""
        return endpoint("mast", "doc")

    def _keep(self, table: Table) -> Table:
        return Table(table[[c for c in self.columns if c in table.colnames]])

    def fetch_by_ids(self, ids: Sequence[int]) -> Table:
        """Return TIC rows for TIC identifiers."""
        parts = []
        for start in range(0, len(ids), self.ids_per_query):
            chunk = [int(i) for i in ids[start : start + self.ids_per_query]]
            parts.append(
                self._keep(
                    retry_transient(
                        limited(
                            functools.partial(Catalogs.query_criteria, catalog="Tic", ID=chunk)
                        ),
                        network_backoff(),
                        "TIC query",
                    )
                )
            )
        return vstack(parts) if parts else Table()

    def region(self, ra_deg: float, dec_deg: float, radius_deg: float) -> Table:
        """Return TIC rows within a radius of a position."""
        centre = SkyCoord(ra_deg, dec_deg, unit="deg")
        return self._keep(
            retry_transient(
                limited(
                    lambda: Catalogs.query_region(centre, radius=radius_deg * u.deg, catalog="TIC")
                ),
                network_backoff(),
                "TIC cone query",
            )
        )


def tic_from_config() -> TICv82:
    """Build the configured TIC release.

    Raises
    ------
    ValueError
        If the configured release is not v8.2.
    """
    cfg = load_config("catalogs")["tic"]
    if cfg["release"] != "8.2":
        msg = f"TIC release {cfg['release']!r} is configured but only 8.2 is implemented"
        raise ValueError(msg)
    return TICv82(columns=tuple(cfg["columns"]), ids_per_query=int(cfg["ids_per_query"]))
