"""Data retention (ADR 0006): file manifests and verified deletion of raw FITS.

A raw FITS file under ``<data>/cache/mast/`` may be deleted only when (1) its
manifest entry is complete and the file on disk matches it, and (2) every
output it was read for exists. ``plan`` writes the manifest and the exact
deletion list and deletes nothing; ``prune`` deletes exactly that list after
checking every path lies inside the data directory, and stops before any
deletion if one does not.
"""

import hashlib
import json
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

MANIFEST_FIELDS = ("source_url", "product", "version", "size_bytes", "sha256", "retrieved_utc")
_VERSION = re.compile(r"_(v\d+)_[a-z]*\.fits$")
_QLP = re.compile(r"hlsp_qlp_tess_ffi_s(\d{4})-(\d{16})_")
_PRODUCTS = {
    "hlsp_qlp_": "QLP",
    "hlsp_tess-spoc_": "TESS-SPOC",
    "hlsp_tglc_": "TGLC",
}


Exists = Callable[[int, int, int], bool]


class UnsafePathError(ValueError):
    """A path in a deletion list lies outside what may be deleted."""


def sha256_of(path: Path, chunk: int = 1 << 20) -> str:
    """Return the sha256 of a file, read in chunks."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while block := handle.read(chunk):
            digest.update(block)
    return digest.hexdigest()


def product_of(name: str) -> tuple[str | None, str | None]:
    """Return (product, version) read from an HLSP file name, or None for each unknown."""
    product = next((p for prefix, p in _PRODUCTS.items() if name.startswith(prefix)), None)
    version = _VERSION.search(name)
    return product, version.group(1) if version else None


def manifest_entry(path: Path) -> dict[str, object]:
    """Return the manifest row of one raw file, from its provenance sidecar."""
    sidecar = path.with_name(path.name + ".provenance.json")
    record = json.loads(sidecar.read_text(encoding="utf-8")) if sidecar.is_file() else {}
    product, version = product_of(path.name)
    row: dict[str, object] = {
        "file_name": path.name,
        "directory": path.parent.name,
        "source_url": record.get("source_url"),
        "mirror_of": record.get("mirror_of"),
        "product": product,
        "version": version,
        "size_bytes": record.get("size_bytes"),
        "sha256": record.get("sha256"),
        "retrieved_utc": record.get("retrieved_utc"),
    }
    row["complete"] = all(row[f] not in (None, "") for f in MANIFEST_FIELDS)
    return row


def qlp_key(name: str) -> tuple[int, int] | None:
    """Return (TIC, sector) of a QLP file name, or None."""
    match = _QLP.search(name)
    return (int(match.group(2)), int(match.group(1))) if match else None


@dataclass(frozen=True)
class Uses:
    """What each raw file was read for, and whether those outputs exist.

    ``found[name]`` counts the sources naming the file; ``missing[name]``
    counts those whose output is absent. ``segment_sha[name]`` holds the
    sha256 values light-curve tables recorded for it.
    """

    found: dict[str, int]
    missing: dict[str, int]
    segment_sha: dict[str, set[str]]
    header_keys: set[tuple[int, int]]


def _key_name(sector: int, camera: int, ccd: int) -> str:
    return f"s{sector:04d}_c{camera}_{ccd}"


def _study_outputs(campaigns: Path) -> list[tuple[Path, Exists]]:
    """Return (sample table, rule) pairs; a rule maps a CCD-sector to whether its output exists."""
    cotrend = campaigns / "cotrend"

    def stage(study: Path) -> Exists:
        return lambda s, c, d: (study / f"ccd{s}{c}{d}_summary.json").is_file()

    def retention(directory: Path) -> Exists:
        return lambda s, c, d: (directory / f"{_key_name(s, c, d)}_summary.json").is_file()

    def diagnostic(s: int, c: int, d: int) -> bool:
        report = cotrend / "diagnostic" / "stage2" / "bases_report.parquet"
        if not report.is_file():
            return False
        rows = pd.read_parquet(report)
        rows = rows[(rows["sector"] == s) & (rows["camera"] == c) & (rows["ccd"] == d)]
        if rows.empty:
            return False
        row = rows.iloc[0]
        if not bool(row["basis"]):
            return True
        return (cotrend / "diagnostic" / "bases" / str(row["file"])).is_file()

    return [
        (cotrend / "sample.parquet", stage(cotrend / "study")),
        (cotrend / "stage1b" / "sample.parquet", stage(cotrend / "stage1b" / "study")),
        (cotrend / "diagnostic" / "stage2" / "sample.parquet", diagnostic),
        (cotrend / "confirm" / "sample.parquet", retention(cotrend / "confirm" / "retention")),
        (cotrend / "adopt" / "sample.parquet", retention(cotrend / "adopt" / "retention")),
    ]


def uses(campaigns: Path) -> Uses:
    """Index every source that names a raw file, with whether its output exists (ADR 0006)."""
    found: dict[str, int] = {}
    missing: dict[str, int] = {}
    segment_sha: dict[str, set[str]] = {}

    def note(name: str, *, ok: bool) -> None:
        found[name] = found.get(name, 0) + 1
        if not ok:
            missing[name] = missing.get(name, 0) + 1

    for segments in sorted(campaigns.rglob("tic*_segments.parquet")):
        points = segments.with_name(segments.name.replace("_segments", "_points"))
        table = pd.read_parquet(segments, columns=["file_name", "sha256"])
        for name, sha in zip(table["file_name"], table["sha256"], strict=True):
            note(str(name), ok=points.is_file())
            segment_sha.setdefault(str(name), set()).add(str(sha))
    for sample, exists in _study_outputs(campaigns):
        if not sample.is_file():
            continue
        table = pd.read_parquet(sample, columns=["sector", "camera", "ccd", "path"])
        cache: dict[tuple[int, int, int], bool] = {}
        for s, c, d, path in table.dropna(subset=["path"]).itertuples(index=False):
            key = (int(s), int(c), int(d))
            if key not in cache:
                cache[key] = exists(*key)
            note(Path(str(path).replace("\\", "/")).name, ok=cache[key])
    header_keys: set[tuple[int, int]] = set()
    for lookup in sorted(campaigns.rglob("ccd_header_lookup.parquet")):
        table = pd.read_parquet(lookup, columns=["tic_id", "sector"])
        header_keys.update(
            zip(table["tic_id"].astype(int), table["sector"].astype(int), strict=True)
        )
    return Uses(found, missing, segment_sha, header_keys)


def classify(files: Iterable[Path], index: Uses, *, verify: bool = True) -> pd.DataFrame:
    """Return one manifest row per raw file with both ADR 0006 conditions and the verdict."""
    rows = []
    for path in files:
        row = manifest_entry(path)
        name = path.name
        size = path.stat().st_size
        row["path"] = str(path)
        row["size_on_disk"] = size
        sha_ok = bool(row["complete"]) and int(row["size_bytes"] or -1) == size  # type: ignore[call-overload]
        if sha_ok and verify:
            sha_ok = sha256_of(path) == row["sha256"]
        row["matches_manifest"] = sha_ok
        n_found = index.found.get(name, 0)
        n_missing = index.missing.get(name, 0)
        header = qlp_key(name) in index.header_keys
        segment_ok = all(s == row["sha256"] for s in index.segment_sha.get(name, set()))
        row["n_sources"] = n_found + int(header)
        row["n_missing_outputs"] = n_missing
        row["derived_ok"] = (n_found + int(header)) > 0 and n_missing == 0 and segment_ok
        row["deletable"] = bool(row["complete"]) and sha_ok and bool(row["derived_ok"])
        rows.append(row)
    return pd.DataFrame(rows)


def check_paths(paths: Iterable[str], data: Path) -> list[Path]:
    """Return the paths resolved, or raise if any one may not be deleted.

    Every path must resolve inside ``<data>/cache/mast/``, be a file name ending
    in ``.fits``, and not be a link. One failure stops everything: the caller
    deletes nothing.
    """
    allowed = (data / "cache" / "mast").resolve()
    out = []
    for raw in paths:
        path = Path(raw)
        resolved = path.resolve()
        if not resolved.is_relative_to(allowed):
            msg = f"outside {allowed}: {raw}"
            raise UnsafePathError(msg)
        if resolved.suffix.lower() != ".fits" or path.is_symlink():
            msg = f"not a raw FITS file: {raw}"
            raise UnsafePathError(msg)
        out.append(resolved)
    return out


def plan(data: Path, *, verify: bool = True) -> tuple[pd.DataFrame, Path]:
    """Write the file manifest and a deletion list; delete nothing. Return (manifest, list path)."""
    raw = sorted((data / "cache" / "mast").rglob("*.fits"))
    manifest = classify(raw, uses(data / "campaigns"), verify=verify)
    out = data / "manifests"
    (out / "deletions").mkdir(parents=True, exist_ok=True)
    manifest.to_parquet(out / "raw_files.parquet", index=False)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    chosen = manifest[manifest["deletable"]][["path", "file_name", "sha256", "size_on_disk"]]
    check_paths(chosen["path"], data)
    listing = out / "deletions" / f"{stamp}.parquet"
    chosen.to_parquet(listing, index=False)
    summary = {
        "created_utc": stamp,
        "n_raw_files": len(manifest),
        "n_complete_manifest": int(manifest["complete"].sum()),
        "n_matches_manifest": int(manifest["matches_manifest"].sum()),
        "n_derived_ok": int(manifest["derived_ok"].sum()),
        "n_deletable": len(chosen),
        "bytes_deletable": int(chosen["size_on_disk"].sum()),
        "kept_by_directory": manifest[~manifest["deletable"]]["directory"].value_counts().to_dict(),
    }
    listing.with_suffix(".json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return manifest, listing


def prune(listing: Path, data: Path) -> dict[str, int]:
    """Delete exactly the files of a deletion list, after the path check (ADR 0006).

    Every path is checked first; one failure raises before anything is
    deleted. Each file is hashed again just before deletion and kept if its
    hash no longer matches the list.
    """
    table = pd.read_parquet(listing)
    paths = check_paths(table["path"], data)
    deleted = kept = freed = 0
    for path, sha in zip(paths, table["sha256"], strict=True):
        if not path.is_file() or sha256_of(path) != sha:
            kept += 1
            continue
        size = path.stat().st_size
        path.unlink()
        deleted += 1
        freed += size
    return {"listed": len(table), "deleted": deleted, "kept": kept, "bytes_freed": freed}
