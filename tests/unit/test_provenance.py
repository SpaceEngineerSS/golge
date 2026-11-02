from datetime import UTC, datetime, timedelta, timezone

import pytest

from golge.provenance import Provenance

_RETRIEVED = datetime(2026, 11, 2, 12, 0, tzinfo=UTC)


def _make(**overrides: object) -> Provenance:
    fields: dict[str, object] = {
        "product": "QLP",
        "sectors": (1, 28),
        "product_version": "v01",
        "photometry_method": "FIPHOT",
        "retrieved_utc": _RETRIEVED,
        "source_url": "https://archive.stsci.edu/hlsp/qlp",
    }
    fields.update(overrides)
    return Provenance(**fields)  # type: ignore[arg-type]


def test_to_dict_values() -> None:
    record = _make().to_dict()
    assert record["sectors"] == [1, 28]
    assert record["retrieved_utc"] == "2026-11-02T12:00:00+00:00"


def test_naive_datetime_is_rejected() -> None:
    with pytest.raises(ValueError, match="UTC"):
        _make(retrieved_utc=datetime(2026, 11, 2, 12, 0))  # noqa: DTZ001


def test_non_utc_offset_is_rejected() -> None:
    with pytest.raises(ValueError, match="UTC"):
        _make(retrieved_utc=datetime(2026, 11, 2, 15, 0, tzinfo=timezone(timedelta(hours=3))))


@pytest.mark.parametrize("sectors", [(), (0,), (-3,), (True,)])
def test_invalid_sectors_are_rejected(sectors: tuple[int, ...]) -> None:
    with pytest.raises(ValueError, match="sector"):
        _make(sectors=sectors)


@pytest.mark.parametrize("field", ["product", "product_version", "photometry_method", "source_url"])
def test_empty_text_fields_are_rejected(field: str) -> None:
    with pytest.raises(ValueError, match=field):
        _make(**{field: " "})


def test_is_immutable() -> None:
    record = _make()
    with pytest.raises(AttributeError):
        record.product = "TGLC"  # type: ignore[misc]
