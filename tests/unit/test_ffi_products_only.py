"""The pipeline reads only FFI products (QLP, TESS-SPOC FFI, TGLC), never 2-min data."""

from typing import Any

import pytest
from astropy.table import Table

from golge.data import mast
from golge.data.readers import READERS


def test_the_product_query_asks_for_the_ffi_hlsps_only(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    def fake_query(**kwargs: object) -> Table:
        seen.update(kwargs)
        return Table()

    monkeypatch.setattr(mast.Observations, "query_criteria", fake_query)
    mast.product_observations(123)
    assert sorted(seen["provenance_name"]) == ["QLP", "TESS-SPOC", "TGLC"]
    assert "SPOC" not in seen["provenance_name"]
    assert "TESS" not in seen["provenance_name"]


def test_two_minute_spoc_files_are_refused_by_name() -> None:
    with pytest.raises(ValueError, match="unrecognised"):
        mast.product_from_filename("tess2019006130736-s0007-0000000123456789-0131-s_lc.fits")
    name = "hlsp_tess-spoc_tess_phot_0000000123456789-s0007_tess_v1_lc.fits"
    assert mast.product_from_filename(name) == "TESS-SPOC"


def test_only_ffi_products_have_readers() -> None:
    assert set(READERS) == {"QLP", "TESS-SPOC", "TGLC"}
