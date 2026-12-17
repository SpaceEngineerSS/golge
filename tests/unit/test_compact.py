"""Compact arrays and streaming (ADR 0006): results from compact arrays equal those from FITS.

Uses the recorded QLP fixture (tests/fixtures/MANIFEST.toml) and copies of it
altered here; the altered copies and every data directory are made up here.
"""

import hashlib
import json
import os
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from astropy.io import fits

from golge.cotrend.basis import residual_matrix, sysrem
from golge.cotrend.study import load_ccd_sector, load_compact_ccd_sector
from golge.data import budget, compact, stream
from golge.data.readers import FileProvenance, read_qlp

FIXTURE = (
    Path(__file__).parents[1]
    / "fixtures"
    / "hlsp_qlp_tess_ffi_s0013-0000000261136679_tess_v01_llc.fits"
)
KEY = (13, 1, 1)


def _cache_file(data: Path, name: str, body: bytes) -> FileProvenance:
    path = data / "cache" / "mast" / "qlp" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    sha = hashlib.sha256(body).hexdigest()
    record = {
        "source_url": f"https://example.invalid/{name}",
        "sha256": sha,
        "retrieved_utc": "2026-11-15T10:00:00+00:00",
        "size_bytes": len(body),
    }
    path.with_name(name + ".provenance.json").write_text(json.dumps(record), encoding="utf-8")
    return FileProvenance(
        path, record["source_url"], sha, datetime.fromisoformat(record["retrieved_utc"])
    )


def _variant(tmp: Path, shift_s: float, scale: float) -> bytes:
    """Return the fixture with shifted times and scaled flux (a second synthetic star)."""
    out = tmp / f"variant_{shift_s}_{scale}.fits"
    with fits.open(FIXTURE) as hdul:
        hdul[1].data["TIME"] = hdul[1].data["TIME"] + shift_s / 86400
        hdul[1].data["SAP_FLUX"] = hdul[1].data["SAP_FLUX"] * np.float32(scale)
        hdul[0].header["TICID"] = 999_000_000 + int(shift_s)
        hdul.writeto(out)
    return out.read_bytes()


@pytest.fixture
def ccd(tmp_path: Path) -> tuple[Path, list[FileProvenance]]:
    data = tmp_path / "Cache"
    files = [_cache_file(data, FIXTURE.name, FIXTURE.read_bytes())]
    for i, (shift, scale) in enumerate([(7.0, 1.01), (11.0, 0.98)]):
        name = FIXTURE.name.replace("0000000261136679", f"{999000000 + i:016d}")
        files.append(_cache_file(data, name, _variant(tmp_path, shift, scale)))
    return data, files


def _same(a: object, b: object) -> bool:
    if isinstance(a, np.ndarray):
        return a.dtype == np.asarray(b).dtype and np.array_equal(
            a, np.asarray(b), equal_nan=a.dtype.kind == "f"
        )
    if isinstance(a, float) and np.isnan(a):
        return isinstance(b, float) and np.isnan(b)
    return a == b


def test_compact_segments_equal_the_fits_segments(ccd: tuple[Path, list[FileProvenance]]) -> None:
    data, files = ccd
    cadences, table = compact.write_ccd_sector(KEY, files, data / "compact" / "qlp")
    got = list(compact.read_ccd_sector(cadences, table))
    assert [g.provenance.path.name for g in got] == [f.path.name for f in files]
    for item, provenance in zip(got, files, strict=True):
        a = read_qlp(provenance)
        b = item.segment()
        for field in a.__dataclass_fields__:
            if field == "file_name":
                assert getattr(a, field) == getattr(b, field)
                continue
            assert _same(getattr(a, field), getattr(b, field)), field
        # NaN-aware and exact (check_exact): pyarrow's equals counts NaN != NaN.
        pd.testing.assert_frame_equal(
            a.points().to_pandas(), b.points().to_pandas(), check_exact=True
        )
        pd.testing.assert_frame_equal(
            a.summary().to_pandas(), b.summary().to_pandas(), check_exact=True
        )


def test_compact_keeps_file_dtypes() -> None:
    table, _ = compact.extract(FileProvenance(FIXTURE, "", "", datetime.now(UTC)))
    with fits.open(FIXTURE) as hdul:
        for name in table.column_names[1:]:
            column = table.column(name).to_numpy()
            original = np.asarray(hdul[1].data[name])
            assert column.dtype == original.dtype.newbyteorder("=")
            assert np.array_equal(column, original, equal_nan=column.dtype.kind == "f")


def test_ccd_sector_and_basis_equal_from_compact_and_fits(
    ccd: tuple[Path, list[FileProvenance]],
) -> None:
    data, files = ccd
    cadences, table = compact.write_ccd_sector(KEY, files, data / "compact" / "qlp")
    time_a, flux_a = load_ccd_sector([str(f.path) for f in files])
    time_b, flux_b = load_compact_ccd_sector(cadences, table)
    assert np.array_equal(time_a, time_b)
    assert np.array_equal(flux_a, flux_b, equal_nan=True)
    basis_a = sysrem(residual_matrix(list(flux_a)), 2)
    basis_b = sysrem(residual_matrix(list(flux_b)), 2)
    assert np.array_equal(basis_a, basis_b, equal_nan=True)


def test_streaming_releases_only_files_the_compact_copy_holds(
    ccd: tuple[Path, list[FileProvenance]],
) -> None:
    data, files = ccd
    calls: list[int] = []
    seen: list[tuple[Path, Path]] = []

    def fetch() -> list[FileProvenance]:
        calls.append(1)
        return files

    def work(cadences: Path, table: Path) -> dict[str, int]:
        seen.append((cadences, table))
        time, _ = load_compact_ccd_sector(cadences, table)
        return {"n_cadences": int(time.size)}

    other = _cache_file(data, "hlsp_qlp_tess_ffi_s0014-0000000000000001_tess_v01_llc.fits", b"x")
    summary = stream.stream_ccd_sector(KEY, fetch, work, data, budget=10**12)
    assert summary["downloaded"] == 3
    assert summary["released"] == 3
    assert summary["n_cadences"] > 0
    assert not any(f.path.exists() for f in files)
    assert all(f.path.with_name(f.path.name + ".provenance.json").exists() for f in files)
    assert other.path.exists()  # not part of this CCD-sector
    again = stream.stream_ccd_sector(KEY, fetch, work, data, budget=10**12)
    assert calls == [1]  # compact tables exist: nothing downloaded again
    assert again["n_cadences"] == summary["n_cadences"]


def test_eviction_keeps_files_in_use_and_files_without_a_manifest(tmp_path: Path) -> None:
    data = tmp_path / "Cache"
    old = _cache_file(
        data, "hlsp_qlp_tess_ffi_s0001-0000000000000001_tess_v01_llc.fits", b"a" * 100
    )
    used = _cache_file(
        data, "hlsp_qlp_tess_ffi_s0001-0000000000000002_tess_v01_llc.fits", b"b" * 100
    )
    new = _cache_file(
        data, "hlsp_qlp_tess_ffi_s0001-0000000000000003_tess_v01_llc.fits", b"c" * 100
    )
    bare = (
        data
        / "cache"
        / "mast"
        / "qlp"
        / "hlsp_qlp_tess_ffi_s0001-0000000000000004_tess_v01_llc.fits"
    )
    bare.write_bytes(b"d" * 100)
    for i, p in enumerate([bare, old.path, used.path, new.path]):
        os.utime(p, (1_000_000 + i, 1_000_000 + i))
    deleted = budget.evict(data, 150, keep=[used.path])
    assert deleted == [old.path.resolve(), new.path.resolve()]
    assert bare.exists()
    assert used.path.exists()
    assert budget.cache_bytes(data) == 200  # over budget: the rest is not evictable


def _evicted_before(data: Path, budget_bytes: int, keep: list[Path]) -> list[Path]:
    """Return what evict chose before 2026-12-17: every manifest entry read, then the choice."""
    files = budget.raw_files(data)
    total = sum(p.stat().st_size for p in files)
    if total <= budget_bytes:
        return []
    kept = {p.resolve() for p in keep}
    candidates = [p for p in files if p.resolve() not in kept and budget.refetchable(p)]
    chosen: list[Path] = []
    for path in candidates:
        if total <= budget_bytes:
            break
        chosen.append(path.resolve())
        total -= path.stat().st_size
    return chosen


@pytest.mark.parametrize("budget_bytes", [0, 900, 2500, 4000, 10**6])
def test_eviction_deletes_the_same_files_as_before_and_reads_entries_only_as_needed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, budget_bytes: int
) -> None:
    data = tmp_path / "Cache"
    rng = np.random.default_rng(20261217)
    paths, keep = [], []
    for i in range(40):
        name = f"hlsp_qlp_tess_ffi_s0001-{i:016d}_tess_v01_llc.fits"
        body = bytes([65 + i % 26]) * int(rng.integers(50, 200))
        if i % 9 == 4:  # no manifest entry: never evicted
            path = data / "cache" / "mast" / "qlp" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(body)
        else:
            path = _cache_file(data, name, body).path
        paths.append(path)
        if i % 11 == 3:
            keep.append(path)
    for i, path in enumerate(paths):
        stamp = 1_000_000 + int(rng.integers(0, 12))  # many files share a modification time
        os.utime(path, (stamp, stamp))
        if i % 13 == 0:  # an entry whose size is not the file's: not re-fetchable
            path.write_bytes(path.read_bytes() + b"x")
            os.utime(path, (stamp, stamp))
    expected = _evicted_before(data, budget_bytes, keep)
    asked: list[Path] = []
    real = budget.refetchable

    def counted(path: Path) -> bool:
        asked.append(path)
        return real(path)

    monkeypatch.setattr(budget, "refetchable", counted)
    deleted = budget.evict(data, budget_bytes, keep=keep)
    assert deleted == expected
    assert all(not p.exists() for p in deleted)
    assert all(p.exists() for p in keep)
    if 0 < budget_bytes < 10**6:
        assert len(asked) < len(paths)  # the entries of the newest files are not read


def test_release_skips_a_file_whose_copy_differs(ccd: tuple[Path, list[FileProvenance]]) -> None:
    data, files = ccd
    _, table = compact.write_ccd_sector(KEY, files, data / "compact" / "qlp")
    rows = pd.read_parquet(table)
    rows.loc[0, "sha256"] = "0" * 64
    rows.to_parquet(table, index=False)
    deleted = stream.release(files, table, data)
    assert files[0].path.exists()
    assert len(deleted) == 2
