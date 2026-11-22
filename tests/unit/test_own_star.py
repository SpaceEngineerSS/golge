"""A file whose header names another TIC is the requested star's light curve (2026-11-22).

The light curve is a copy of the recorded TGLC fixture with its header TIC
changed here (synthetic).
"""

from datetime import UTC, datetime
from pathlib import Path

import pyarrow.parquet as pq
from astropy.io import fits

from golge.campaign.fetch import write_tables
from golge.data.readers import FileProvenance

FIXTURE = (
    Path(__file__).parents[1]
    / "fixtures"
    / "hlsp_tglc_tess_ffi_gaiaid-4680248784693077504-s0004-cam3-ccd3_tess_v1_llc.fits"
)


def test_a_file_with_another_header_tic_is_relabelled_and_noted(tmp_path: Path) -> None:
    copy = tmp_path / FIXTURE.name
    with fits.open(FIXTURE) as hdul:
        original = int(hdul[0].header["TICID"])
        hdul[0].header["TICID"] = original + 1
        hdul.writeto(copy)
    provenance = FileProvenance(copy, "https://example.invalid/x", "sha", datetime.now(UTC))
    segments, points, failures = write_tables(original, [("TGLC", provenance)], tmp_path / "lc")
    assert failures == []
    assert set(points.column("tic_id").to_pylist()) == {original}
    assert segments.column("tic_id").to_pylist() == [original]
    assert f"file header TIC {original + 1}" in segments.column("notes").to_pylist()[0]
    written = pq.read_table(tmp_path / "lc" / f"tic{original}_points.parquet")
    assert set(written.column("tic_id").to_pylist()) == {original}
