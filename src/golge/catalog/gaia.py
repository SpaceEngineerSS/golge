"""Gaia DR3 access through a configurable TAP service."""

from collections.abc import Iterator, Sequence
from dataclasses import dataclass

import numpy as np
from astropy.table import Table, unique, vstack

from golge.catalog.tap import run_query
from golge.config import load_config
from golge.endpoints import endpoint

NEIGHBOUR_COLUMNS = (
    "dr2_source_id",
    "dr3_source_id",
    "angular_distance",
    "magnitude_difference",
    "proper_motion_propagation",
)


def _chunks(ids: Sequence[int], size: int) -> Iterator[list[int]]:
    for start in range(0, len(ids), size):
        yield [int(i) for i in ids[start : start + size]]


@dataclass(frozen=True, slots=True)
class GaiaDR3:
    """Gaia DR3 served by one TAP endpoint.

    Parameters
    ----------
    tap_url
        TAP service base URL.
    source_columns
        Columns read from ``gaiadr3.gaia_source``.
    ids_per_query
        Identifiers per ADQL ``IN`` clause.
    """

    tap_url: str
    source_columns: tuple[str, ...]
    ids_per_query: int

    @property
    def name(self) -> str:
        """Catalog name."""
        return "Gaia"

    @property
    def release(self) -> str:
        """Release label."""
        return "DR3"

    @property
    def provenance_url(self) -> str:
        """TAP service URL."""
        return self.tap_url

    def query_in(self, select: Sequence[str], table: str, column: str, ids: Sequence[int]) -> Table:
        """Run ``SELECT ... WHERE column IN (...)`` in chunks and stack the results."""
        parts = []
        for chunk in _chunks(list(ids), self.ids_per_query):
            # Table and column names are module constants; identifiers are cast to int.
            id_list = ",".join(str(i) for i in chunk)
            adql = f"SELECT {', '.join(select)} FROM {table} WHERE {column} IN ({id_list})"  # noqa: S608
            parts.append(run_query(self.tap_url, adql))
        return vstack(parts) if parts else Table()

    def fetch_by_ids(self, ids: Sequence[int]) -> Table:
        """Return ``gaia_source`` rows for DR3 source identifiers."""
        return self.query_in(self.source_columns, "gaiadr3.gaia_source", "source_id", ids)

    def dr2_neighbours(self, dr2_ids: Sequence[int]) -> Table:
        """Return all ``dr2_neighbourhood`` rows for DR2 source identifiers."""
        rows = self.query_in(
            NEIGHBOUR_COLUMNS, "gaiadr3.dr2_neighbourhood", "dr2_source_id", dr2_ids
        )
        return normalise_neighbours(rows)


def normalise_neighbours(rows: Table) -> Table:
    """Give ``proper_motion_propagation`` one type whichever archive answered.

    The ESA archive serves it as a boolean, ARI Heidelberg as a 0/1 smallint
    (compared in Phase 1b, docs/reports/p1b-gaia-archives.md).
    """
    if "proper_motion_propagation" in rows.colnames:
        rows["proper_motion_propagation"] = np.asarray(rows["proper_motion_propagation"]).astype(
            bool
        )
    return rows


def best_dr3_match(neighbours: Table) -> Table:
    """Pick one DR3 counterpart per DR2 source: the smallest angular distance.

    Parameters
    ----------
    neighbours
        Rows of ``gaiadr3.dr2_neighbourhood``.

    Returns
    -------
    astropy.table.Table
        One row per ``dr2_source_id`` with the chosen ``dr3_source_id``, its
        ``angular_distance`` and ``magnitude_difference``, and
        ``n_candidates``, the number of DR3 neighbours that were available.
    """
    names = ("dr2_source_id", "dr3_source_id", "angular_distance", "magnitude_difference")
    if len(neighbours) == 0:
        return Table(names=(*names, "n_candidates"), dtype=("i8", "i8", "f8", "f8", "i8"))
    ordered = neighbours.copy()
    ordered.sort(["dr2_source_id", "angular_distance"])
    keys, counts = np.unique(np.asarray(ordered["dr2_source_id"]), return_counts=True)
    count_by_id = {int(k): int(c) for k, c in zip(keys, counts, strict=True)}
    best = unique(ordered, keys="dr2_source_id", keep="first")
    out = Table(best[list(names)])
    out["n_candidates"] = [count_by_id[int(k)] for k in out["dr2_source_id"]]
    return out


def gaia_from_config(endpoint_key: str | None = None) -> GaiaDR3:
    """Build the configured Gaia release.

    Parameters
    ----------
    endpoint_key
        Overrides ``[gaia].endpoint`` from ``configs/catalogs.toml``.

    Returns
    -------
    GaiaDR3
        The configured catalog.

    Raises
    ------
    ValueError
        If the configured release is not one this module implements.
    """
    cfg = load_config("catalogs")["gaia"]
    if cfg["release"] != "DR3":
        msg = f"Gaia release {cfg['release']!r} is configured but only DR3 is implemented"
        raise ValueError(msg)
    return GaiaDR3(
        tap_url=endpoint(endpoint_key or cfg["endpoint"], "tap"),
        source_columns=tuple(cfg["source_columns"]),
        ids_per_query=int(cfg["ids_per_query"]),
    )


def match_dr2_to_dr3(catalog: GaiaDR3, dr2_ids: Sequence[int]) -> Table:
    """Return the best DR3 counterpart for each DR2 identifier (see :func:`best_dr3_match`)."""
    return best_dr3_match(catalog.dr2_neighbours(dr2_ids))
