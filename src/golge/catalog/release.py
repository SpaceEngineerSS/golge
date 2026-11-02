"""The interface every catalog release implements."""

from collections.abc import Sequence
from typing import Protocol

from astropy.table import Table


class CatalogRelease(Protocol):
    """A versioned catalog that can be queried by identifier.

    Implementations record which release they serve and where it comes from,
    so that a change of release is a configuration change only.
    """

    @property
    def name(self) -> str:
        """Catalog name, for example ``"Gaia"``."""
        ...

    @property
    def release(self) -> str:
        """Release label, for example ``"DR3"``."""
        ...

    @property
    def provenance_url(self) -> str:
        """URL of the service that answers the queries."""
        ...

    def fetch_by_ids(self, ids: Sequence[int]) -> Table:
        """Return the catalog rows for the given identifiers."""
        ...
