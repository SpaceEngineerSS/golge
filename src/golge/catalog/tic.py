"""TESS Input Catalog v8.2 through the MAST catalog service."""

import functools
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from astropy import units as u
from astropy.coordinates import SkyCoord
from astropy.table import Table, unique, vstack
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

    def bright_cone(
        self, ra_deg: float, dec_deg: float, radius_deg: float, tmag: tuple[float, float]
    ) -> Table:
        """Return TIC rows within a radius and a Tmag range; sorted by TIC ID.

        One filtered query on the box around the cone (``query_criteria`` with
        ranges on ra, dec and Tmag), then the rows beyond ``radius_deg`` are
        removed. The magnitude range keeps the answer to thousands of rows
        where a plain cone of the same size exceeds the service's job limit
        (see ``region_tiled``). Not for fields on the RA 0/360 boundary or
        within ``radius_deg`` of a pole.
        """
        half = radius_deg / float(np.cos(np.deg2rad(dec_deg)))
        if ra_deg - half < 0.0 or ra_deg + half > 360.0 or abs(dec_deg) + radius_deg >= 90.0:  # noqa: PLR2004
            msg = "bright_cone does not handle the RA boundary or the poles"
            raise ValueError(msg)
        table = self._keep(
            retry_transient(
                limited(
                    functools.partial(
                        Catalogs.query_criteria,
                        catalog="Tic",
                        ra=[ra_deg - half, ra_deg + half],
                        dec=[dec_deg - radius_deg, dec_deg + radius_deg],
                        Tmag=[float(tmag[0]), float(tmag[1])],
                    )
                ),
                network_backoff(),
                "TIC box query",
            )
        )
        if not len(table):
            return table
        centre = SkyCoord(ra_deg, dec_deg, unit="deg")
        found = SkyCoord(table["ra"], table["dec"], unit="deg")
        table = table[found.separation(centre).deg <= radius_deg]
        table.sort("ID")
        return Table(table)

    def region_tiled(
        self, ra_deg: float, dec_deg: float, radius_deg: float, tile_deg: float
    ) -> Table:
        """Return TIC rows within a radius, from small cones; sorted by TIC ID.

        A large cone exceeds the MAST catalog service's job limit (600 s; a
        1.0 deg cone failed so, 2026-11-22). Cones of ``tile_deg`` on a grid of
        spacing tile_deg * sqrt(2) cover the circle; their rows are joined,
        duplicates dropped, those beyond ``radius_deg`` removed and the rest
        sorted by ID, so the result does not depend on query order.
        """
        centre = SkyCoord(ra_deg, dec_deg, unit="deg")
        step = tile_deg * float(np.sqrt(2.0))
        n = int(np.ceil(radius_deg / step))
        parts = []
        for i in range(-n, n + 1):
            for j in range(-n, n + 1):
                if np.hypot(i * step, j * step) > radius_deg + step:
                    continue
                spot = centre.spherical_offsets_by(i * step * u.deg, j * step * u.deg)
                rows = self._tile(float(spot.ra.deg), float(spot.dec.deg), tile_deg)
                if len(rows):
                    parts.append(rows)
        if not parts:
            return Table()
        table = unique(vstack(parts), keys="ID")
        found = SkyCoord(table["ra"], table["dec"], unit="deg")
        table = table[found.separation(centre).deg <= radius_deg]
        table.sort("ID")
        return Table(table)

    def _tile(self, ra_deg: float, dec_deg: float, radius_deg: float) -> Table:
        """Return one tile's rows, kept on disk so a resumed selection repeats no query.

        ``<data>/cache/tic_tiles/<ra>_<dec>_<radius>.ecsv``, written under a
        temporary name and renamed.
        """
        from golge.paths import data_dir  # noqa: PLC0415

        path = (
            data_dir()
            / "cache"
            / "tic_tiles"
            / f"{ra_deg:.6f}_{dec_deg:+.6f}_{radius_deg:.3f}.ecsv"
        )
        if path.is_file():
            return Table.read(path, format="ascii.ecsv")
        rows = self.region(ra_deg, dec_deg, radius_deg)
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_name(path.name + ".partial")
        rows.write(partial, format="ascii.ecsv", overwrite=True)
        partial.replace(path)
        return rows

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
