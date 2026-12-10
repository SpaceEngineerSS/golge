"""TESS Input Catalog v8.2 through the MAST catalog service."""

import functools
import logging
from collections.abc import Sequence
from dataclasses import dataclass, replace

import numpy as np
from astropy import units as u
from astropy.coordinates import SkyCoord
from astropy.table import Table, unique, vstack
from astroquery.mast import Catalogs

from golge.config import load_config
from golge.endpoints import endpoint
from golge.mast_limit import limited
from golge.net import is_transient, network_backoff, retry_transient

_LOG = logging.getLogger(__name__)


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

        When the filtered query gives no answer (timeouts, 5xx) for
        ``configs/runtime.toml [mast] tic_box_budget_s``, the same rows are
        read through the cone service instead (``_bright_cone_from_cones``),
        with a warning in the log. On 2026-12-10 the filtered query did not
        answer even for a box of 0.05 deg while cones and queries by
        identifier answered in seconds (docs/reports/p3-tic-query-stall.md).
        """
        half = radius_deg / float(np.cos(np.deg2rad(dec_deg)))
        if ra_deg - half < 0.0 or ra_deg + half > 360.0 or abs(dec_deg) + radius_deg >= 90.0:  # noqa: PLR2004
            msg = "bright_cone does not handle the RA boundary or the poles"
            raise ValueError(msg)
        mast = load_config("runtime")["mast"]
        try:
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
                    replace(network_backoff(), budget_s=float(mast["tic_box_budget_s"])),
                    "TIC box query",
                )
            )
        except Exception as error:
            if not is_transient(error):
                raise
            tile = float(mast["tic_cone_tile_deg"])
            _LOG.warning(
                "TIC box query gave no answer (%s: %s); reading the field from cones of %.2f deg",
                type(error).__name__,
                error,
                tile,
            )
            return self._bright_cone_from_cones((ra_deg, dec_deg, radius_deg), tmag, tile)
        if not len(table):
            return table
        centre = SkyCoord(ra_deg, dec_deg, unit="deg")
        found = SkyCoord(table["ra"], table["dec"], unit="deg")
        table = table[found.separation(centre).deg <= radius_deg]
        table.sort("ID")
        return Table(table)

    def _bright_cone_from_cones(
        self, cone: tuple[float, float, float], tmag: tuple[float, float], tile_deg: float
    ) -> Table:
        """Return the rows of ``bright_cone`` from the cone service; sorted by TIC ID.

        ``cone`` is (ra, dec, radius) in degrees. Every TIC row of the cone
        is read in small cones (``region_tiled``; each kept on disk, so a
        resumed selection repeats no query) and the magnitude range is
        applied here, with both ends included as the filtered query does.
        Far more rows travel than the range keeps (about fifty times at
        galactic latitude +23 deg), which is why this is the second choice.
        """
        table = self.region_tiled(cone[0], cone[1], cone[2], tile_deg)
        if not len(table):
            return table
        values = np.ma.filled(np.ma.asarray(table["Tmag"], dtype=float), np.nan)
        return Table(table[(values >= float(tmag[0])) & (values <= float(tmag[1]))])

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
