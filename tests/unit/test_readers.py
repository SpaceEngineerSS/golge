import hashlib
import tomllib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from astropy.io import fits

from golge.data.mast import product_from_filename
from golge.data.readers import READERS, FileProvenance, fill_missing_errors, p2p_scatter
from golge.data.schema import POINT_SCHEMA, SEGMENT_SCHEMA, Segment

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
MANIFEST = tomllib.loads((FIXTURES / "MANIFEST.toml").read_text(encoding="utf-8"))


def _segment(key: str) -> tuple[dict[str, Any], Segment]:
    entry = MANIFEST[key]
    path = FIXTURES / entry["file"]
    provenance = FileProvenance(
        path=path,
        source_url=entry["source_url"],
        sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        retrieved_utc=datetime.fromisoformat(entry["retrieved_utc"]).astimezone(UTC),
    )
    return entry, READERS[product_from_filename(path.name)](provenance)


@pytest.mark.parametrize("key", ["qlp_lc", "tess_spoc_lc", "tglc_lc"])
def test_reader_produces_schema_and_provenance(key: str) -> None:
    entry, segment = _segment(key)
    assert segment.sha256 == entry["sha256"]
    assert segment.tic_id == entry["tic_id"]
    assert segment.sector == entry["sector"]
    assert segment.rows_in_file == entry["rows"]
    assert segment.points().schema.equals(POINT_SCHEMA)
    assert segment.summary().schema.equals(SEGMENT_SCHEMA)
    assert np.all(np.isfinite(segment.time_btjd))
    unflagged = segment.flux_norm[(segment.quality == 0) & np.isfinite(segment.flux_norm)]
    assert np.median(unflagged) == pytest.approx(1.0)


def test_qlp_details() -> None:
    _, segment = _segment("qlp_lc")
    assert segment.photometry_method == "FIPHOT"
    assert segment.product_version == "v01"
    assert segment.cadence_s == pytest.approx(1800.0)
    assert segment.flux_err_source in {"KSPSAP_FLUX_ERR", "DET_FLUX_ERR"}


def test_tess_spoc_drops_cadences_without_time() -> None:
    entry, segment = _segment("tess_spoc_lc")
    assert len(segment.time_btjd) < entry["rows"]
    assert segment.product_version.startswith("v1;spoc-")


def test_tglc_quality_carries_both_flag_columns() -> None:
    _, segment = _segment("tglc_lc")
    assert segment.photometry_method == "TGLC aperture"
    assert segment.cadence_s == pytest.approx(1800.0)
    assert np.any(segment.quality & (1 << 16))
    assert np.unique(segment.flux_err[np.isfinite(segment.flux_err)]).size == 1


def test_unknown_file_name_is_rejected() -> None:
    with pytest.raises(ValueError, match="unrecognised"):
        product_from_filename("tess2018206045859-s0001-0000000261136679-0120-s_lc.fits")


def test_p2p_scatter_recovers_gaussian_sigma() -> None:
    # Synthetic white noise for this test only.
    rng = np.random.default_rng(7)
    flux = 1.0 + rng.normal(0.0, 0.002, 20000)
    sigma = p2p_scatter(flux, np.ones(flux.size, dtype=bool), 1.4826)
    assert sigma == pytest.approx(0.002, rel=0.03)


def test_fill_missing_errors_labels_each_cadence() -> None:
    flux = np.array([1.0, 1.01, 0.99, 1.0, 1.02])
    err = np.array([0.01, np.nan, 0.01, np.nan, 0.01])
    filled, method = fill_missing_errors(flux, err, np.zeros(5, dtype=np.int64))
    assert method.tolist() == ["product", "p2p_mad", "product", "p2p_mad", "product"]
    assert np.all(np.isfinite(filled))
    assert filled[0] == 0.01


def test_fill_missing_errors_without_usable_cadences() -> None:
    _, method = fill_missing_errors(
        np.array([1.0]), np.array([np.nan]), np.zeros(1, dtype=np.int64)
    )
    assert method.tolist() == ["unavailable"]


def test_tglc_with_missing_header_error_uses_p2p(tmp_path: Path) -> None:
    entry = MANIFEST["tglc_lc"]
    copy = tmp_path / entry["file"]
    with fits.open(FIXTURES / entry["file"]) as hdul:
        # Real TGLC files store a missing error as the string "NaN".
        hdul[1].header["APER_ERR"] = "NaN"
        hdul.writeto(copy)
    provenance = FileProvenance(copy, "test", "unused", datetime.now(UTC))
    segment = READERS["TGLC"](provenance)
    assert set(segment.flux_err_method.tolist()) == {"p2p_mad"}
    assert np.all(np.isfinite(segment.flux_err))
    assert segment.summary().to_pylist()[0]["rows_err_p2p_mad"] == len(segment.time_btjd)


def test_fixture_with_header_error_keeps_product() -> None:
    _, segment = _segment("tglc_lc")
    assert set(segment.flux_err_method.tolist()) == {"product"}
