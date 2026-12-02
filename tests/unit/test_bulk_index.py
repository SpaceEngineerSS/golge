"""Bulk-script indexes and target lists: parsing only, on synthetic text (no network)."""

from pathlib import Path

import pandas as pd
import pytest

from golge.campaign import fetch
from golge.config import load_config
from golge.data import bulk_index, target_lists

QLP = load_config("endpoints")["qlp_bulk"]
SPOC = load_config("endpoints")["tess_spoc_bulk"]
LISTS = load_config("endpoints")["tess_target_lists"]

# Synthetic lines in the form of the official scripts (read 2026-12-02).
QLP_LINE = (
    "curl -f --create-dirs --output 's0061/0000/0000/0068/4096/"
    "hlsp_qlp_tess_ffi_s0061-0000000000684096_tess_v01_llc.fits' "
    "'https://mast.stsci.edu/api/v0.1/Download/file/?uri=mast:HLSP/qlp/s0061/0000/0000/0068/4096/"
    "hlsp_qlp_tess_ffi_s0061-0000000000684096_tess_v01_llc.fits'"
)
SPOC_LINE = (
    "curl -f --create-dirs -C - --output 's0061/target/0000/0001/5044/0948/"
    "hlsp_tess-spoc_tess_phot_0000000150440948-s0061_tess_v1_lc.fits' "
    "'https://mast.stsci.edu/api/v0.1/Download/file/?uri=mast:HLSP/tess-spoc/s0061/target/0000/0001/"
    "5044/0948/hlsp_tess-spoc_tess_phot_0000000150440948-s0061_tess_v1_lc.fits'"
)


def test_script_links_are_taken_from_the_page_as_written() -> None:
    html = (
        '<a href="https://archive.stsci.edu/hlsps/qlp/download_scripts/'
        'hlsp_qlp_tess_ffi_s0001_tess_v01_llc-fits.sh">fits</a>'
        '<a href="https://archive.stsci.edu/hlsps/qlp/download_scripts/'
        'hlsp_qlp_tess_ffi_s0001_tess_v01_llc-txt.sh">txt</a>'
        '<a href="https://archive.stsci.edu/hlsps/qlp/download_scripts/'
        'hlsp_qlp_tess_ffi_s0099_tess_v02_llc-fits.sh">fits</a>'
    )
    links = bulk_index.script_links(html, QLP["script_name"])
    assert sorted(links) == [1, 99]
    assert links[99].endswith("hlsp_qlp_tess_ffi_s0099_tess_v02_llc-fits.sh")


def test_two_scripts_for_one_sector_are_refused() -> None:
    html = (
        '<a href="https://x/hlsp_qlp_tess_ffi_s0005_tess_v01_llc-fits.sh"></a>'
        '<a href="https://x/hlsp_qlp_tess_ffi_s0005_tess_v02_llc-fits.sh"></a>'
    )
    with pytest.raises(bulk_index.BulkScriptError):
        bulk_index.script_links(html, QLP["script_name"])


def test_script_lines_give_the_tic_the_name_and_the_url_verbatim() -> None:
    rows = list(bulk_index.parse_script(["#!/bin/sh", QLP_LINE, ""], QLP["file_tic"]))
    assert rows == [
        (
            684096,
            "hlsp_qlp_tess_ffi_s0061-0000000000684096_tess_v01_llc.fits",
            QLP_LINE.rsplit("'", 2)[1],
        )
    ]
    tic, name, url = next(bulk_index.parse_script([SPOC_LINE], SPOC["file_tic"]))
    assert tic == 150440948
    assert url.endswith(name)
    assert bulk_index.data_uri(url) == (
        "mast:HLSP/tess-spoc/s0061/target/0000/0001/5044/0948/" + name
    )


def test_a_curl_line_of_another_form_stops_the_index() -> None:
    with pytest.raises(bulk_index.BulkScriptError):
        list(bulk_index.parse_script(["curl -O https://example.org/a.fits"], QLP["file_tic"]))
    wrong_name = QLP_LINE.replace("llc.fits' 'https", "llc.txt' 'https")
    with pytest.raises(bulk_index.BulkScriptError):
        list(bulk_index.parse_script([wrong_name], QLP["file_tic"]))


def test_lookup_reads_only_the_asked_stars_and_refuses_a_missing_sector(
    tmp_path: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(bulk_index, "data_dir", lambda: tmp_path)
    path = bulk_index.index_path("QLP", 61)
    path.parent.mkdir(parents=True)
    pd.DataFrame(
        {"tic_id": [5, 7, 9], "file_name": ["a", "b", "c"], "url": ["u5", "u7", "u9"]}
    ).to_parquet(path, index=False)
    found = bulk_index.lookup("QLP", [61], [7, 8])
    assert found.to_dict("records") == [
        {"tic_id": 7, "sector": 61, "product": "QLP", "file_name": "b", "url": "u7"}
    ]
    assert bulk_index.files_of(found) == {7: [("QLP", "u7")]}
    with pytest.raises(FileNotFoundError):
        bulk_index.lookup("QLP", [61, 62], [7])


def test_target_list_links_resolve_against_the_page_and_lists_parse() -> None:
    html = '<a href="2m/all_targets_S061_v1.csv">csv</a><a href="2m/GI_targets_S061_v1.csv">GI</a>'
    links = target_lists.list_links(html, LISTS["page"], LISTS["two_min_name"])
    assert links == {61: "https://tess.mit.edu/public/target_lists/2m/all_targets_S061_v1.csv"}
    text = "#\n# Full target list\n#\nTICID,Camera,CCD,Tmag,RA,Dec\n686654,2,4,13.27,119.6,-16.5\n"
    assert target_lists.parse_list(text) == [686654]
    with pytest.raises(target_lists.TargetListError):
        target_lists.parse_list("Name,Camera\nx,1\n")


def test_short_cadence_sectors_by_exposure_time(
    tmp_path: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(target_lists, "data_dir", lambda: tmp_path)
    path = target_lists.table_path()
    path.parent.mkdir(parents=True)
    pd.DataFrame(
        {"tic_id": [1, 1, 2], "sector": [5, 30, 30], "exptime_s": [120.0, 20.0, 20.0]}
    ).astype({"tic_id": "int64", "sector": "int16", "exptime_s": "float32"}).to_parquet(
        path, index=False
    )
    both = target_lists.short_cadence_sectors([1, 2, 3], [20.0, 120.0])
    assert both == {1: [5, 30], 2: [30], 3: []}
    assert target_lists.short_cadence_sectors([1, 2], [120.0]) == {1: [5], 2: []}


def test_batched_fetch_skips_fetched_stars_and_reports_each_batch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "tic2_segments.parquet").write_bytes(b"")
    seen: list[list[int]] = []

    def fake(files: dict[int, object], *_: object) -> list[int]:
        return sorted(files)

    monkeypatch.setattr(fetch, "fetch_indexed", fake)
    files = {t: [("QLP", f"u{t}")] for t in (1, 2, 3, 4)}
    done = fetch.fetch_indexed_in_batches(
        files, tmp_path, connections=2, batch=2, after_batch=seen.append
    )
    assert seen == [[1, 3], [4]]
    assert done == [1, 3, 4]
