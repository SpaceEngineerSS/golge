"""Provenance carried by every reported value."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta


@dataclass(frozen=True, slots=True)
class Provenance:
    """Where a value came from.

    Parameters
    ----------
    product
        Data product name, for example ``"QLP"`` or ``"TESS-SPOC"``.
    sectors
        TESS sectors the value depends on.
    product_version
        Version or data release of the product.
    photometry_method
        Photometry method used to produce the product, for example ``"TGLC"``.
    retrieved_utc
        Time of retrieval; must be timezone-aware UTC.
    source_url
        URL the data was retrieved from.

    Raises
    ------
    ValueError
        If a text field is empty, no sectors are given, a sector is not a
        positive integer, or the retrieval time is not UTC.
    """

    product: str
    sectors: tuple[int, ...]
    product_version: str
    photometry_method: str
    retrieved_utc: datetime
    source_url: str

    def __post_init__(self) -> None:
        """Validate the fields; see the class docstring for the rules."""
        for name in ("product", "product_version", "photometry_method", "source_url"):
            if not getattr(self, name).strip():
                msg = f"provenance field {name} is empty"
                raise ValueError(msg)
        if not self.sectors:
            msg = "provenance needs at least one sector"
            raise ValueError(msg)
        if any(isinstance(s, bool) or not isinstance(s, int) or s < 1 for s in self.sectors):
            msg = f"sectors must be positive integers: {self.sectors}"
            raise ValueError(msg)
        if self.retrieved_utc.utcoffset() != timedelta(0):
            msg = f"retrieved_utc must be timezone-aware UTC: {self.retrieved_utc!r}"
            raise ValueError(msg)

    def to_dict(self) -> dict[str, object]:
        """Return a JSON-compatible representation with an ISO 8601 UTC timestamp."""
        return {
            "product": self.product,
            "sectors": list(self.sectors),
            "product_version": self.product_version,
            "photometry_method": self.photometry_method,
            "retrieved_utc": self.retrieved_utc.astimezone(UTC).isoformat(),
            "source_url": self.source_url,
        }
