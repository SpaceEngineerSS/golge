"""Data retention (ADR 0006) on a data directory made up here; every file is synthetic."""

import hashlib
import json
from pathlib import Path

import pandas as pd
import pytest

from golge.data import retention

QLP = "hlsp_qlp_tess_ffi_s0005-{tic:016d}_tess_v01_llc.fits"


def _raw(data: Path, name: str, body: bytes, *, sidecar: bool = True, sha: str = "") -> Path:
    path = data / "cache" / "mast" / "qlp" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    if sidecar:
        record = {
            "source_url": f"https://example.invalid/{name}",
            "sha256": sha or hashlib.sha256(body).hexdigest(),
            "retrieved_utc": "2026-11-14T18:12:20+00:00",
            "size_bytes": len(body),
        }
        path.with_name(name + ".provenance.json").write_text(json.dumps(record), encoding="utf-8")
    return path


def _segments(data: Path, tic: int, names: list[str], shas: list[str], *, points: bool) -> None:
    lc = data / "campaigns" / "pilot" / "lightcurves"
    lc.mkdir(parents=True, exist_ok=True)
    pd.DataFrame({"file_name": names, "sha256": shas, "synthetic": True}).to_parquet(
        lc / f"tic{tic}_segments.parquet"
    )
    if points:
        pd.DataFrame({"time_btjd": [1.0], "synthetic": True}).to_parquet(
            lc / f"tic{tic}_points.parquet"
        )


@pytest.fixture
def data(tmp_path: Path) -> Path:
    d = tmp_path / "Cache"
    body = {t: f"synthetic flux {t}".encode() for t in (1, 2, 3, 4, 5, 6)}
    sha = {t: hashlib.sha256(b).hexdigest() for t, b in body.items()}
    _raw(d, QLP.format(tic=1), body[1])  # table with points: deletable
    _raw(d, QLP.format(tic=2), body[2], sha="0" * 64)  # file differs from its manifest
    _raw(d, QLP.format(tic=3), body[3], sidecar=False)  # no manifest entry
    _raw(d, QLP.format(tic=4), body[4])  # named by no source
    _raw(d, QLP.format(tic=5), body[5])  # its output is missing
    _raw(d, QLP.format(tic=6), body[6])  # CCD header check only
    _segments(d, 1, [QLP.format(tic=1)], [sha[1]], points=True)
    _segments(d, 2, [QLP.format(tic=2)], [sha[2]], points=True)
    _segments(d, 3, [QLP.format(tic=3)], [sha[3]], points=True)
    _segments(d, 5, [QLP.format(tic=5)], [sha[5]], points=False)
    lookup = d / "campaigns" / "cotrend" / "confirm"
    lookup.mkdir(parents=True)
    pd.DataFrame({"tic_id": [6], "sector": [5], "camera": [1], "ccd": [1]}).to_parquet(
        lookup / "ccd_header_lookup.parquet"
    )
    return d


def test_both_conditions_are_required_per_file(data: Path) -> None:
    manifest, listing = retention.plan(data)
    chosen = pd.read_parquet(listing)
    assert sorted(chosen["file_name"]) == [QLP.format(tic=1), QLP.format(tic=6)]
    row = manifest.set_index("file_name")
    assert not row.loc[QLP.format(tic=2), "matches_manifest"]
    assert not row.loc[QLP.format(tic=3), "complete"]
    assert row.loc[QLP.format(tic=4), "n_sources"] == 0
    assert row.loc[QLP.format(tic=5), "n_missing_outputs"] == 1
    assert row.loc[QLP.format(tic=1), "product"] == "QLP"
    assert row.loc[QLP.format(tic=1), "version"] == "v01"
    assert (data / "manifests" / "raw_files.parquet").is_file()
    assert all(Path(p).is_file() for p in manifest["path"])  # plan deletes nothing


def test_prune_deletes_exactly_the_list(data: Path) -> None:
    _, listing = retention.plan(data)
    result = retention.prune(listing, data)
    assert result == {"listed": 2, "deleted": 2, "kept": 0, "bytes_freed": result["bytes_freed"]}
    left = sorted(p.name for p in (data / "cache" / "mast" / "qlp").glob("*.fits"))
    assert left == [QLP.format(tic=t) for t in (2, 3, 4, 5)]
    sidecars = list((data / "cache" / "mast" / "qlp").glob("*.provenance.json"))
    assert len(sidecars) == 5  # manifests stay


def test_one_path_outside_the_data_dir_stops_everything(data: Path, tmp_path: Path) -> None:
    outside = tmp_path / "elsewhere.fits"
    outside.write_bytes(b"not ours")
    _, listing = retention.plan(data)
    table = pd.read_parquet(listing)
    bad = pd.concat(
        [table, pd.DataFrame([{"path": str(outside), "sha256": "x", "size_on_disk": 8}])]
    )
    bad.to_parquet(listing, index=False)
    with pytest.raises(retention.UnsafePathError):
        retention.prune(listing, data)
    assert outside.is_file()
    assert all(Path(p).is_file() for p in table["path"])


def test_paths_must_be_raw_fits_under_the_cache(data: Path) -> None:
    sidecar = data / "cache" / "mast" / "qlp" / (QLP.format(tic=1) + ".provenance.json")
    with pytest.raises(retention.UnsafePathError):
        retention.check_paths([str(sidecar)], data)
    escape = data / "cache" / "mast" / ".." / ".." / "campaigns" / "x.fits"
    with pytest.raises(retention.UnsafePathError):
        retention.check_paths([str(escape)], data)
    with pytest.raises(retention.UnsafePathError):
        retention.check_paths([str(data / "manifests" / "y.fits")], data)


def test_a_file_changed_after_planning_is_kept(data: Path) -> None:
    _, listing = retention.plan(data)
    path = Path(pd.read_parquet(listing)["path"].iloc[0])
    path.write_bytes(b"changed since the plan")
    result = retention.prune(listing, data)
    assert result["kept"] == 1
    assert path.is_file()
