"""Streaming of raw QLP files, CCD-sector by CCD-sector (ADR 0006).

For each CCD-sector: download its files, extract the compact arrays
(``golge.data.compact``), run the work on them (basis, retention, search),
then delete the raw files whose manifest entry is complete and whose compact
copy holds the same sha256, and evict the oldest re-fetchable raw files if the
cache is still over budget. A CCD-sector whose compact tables already exist is
not downloaded again.
"""

from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

import pandas as pd

from golge.config import load_config
from golge.data.budget import evict, refetchable
from golge.data.compact import write_ccd_sector
from golge.data.readers import FileProvenance
from golge.data.retention import check_paths

Key = tuple[int, int, int]
GB = 1024**3


def compact_paths(data: Path, key: Key) -> tuple[Path, Path]:
    """Return the cadence and file tables of one compact CCD-sector."""
    stem = f"s{key[0]:04d}_c{key[1]}_{key[2]}"
    directory = data / "compact" / "qlp"
    return directory / f"{stem}_cadences.parquet", directory / f"{stem}_files.parquet"


def budget_bytes() -> int:
    """Return the raw-file budget (configs/runtime.toml [disk] raw_budget_gb) in bytes."""
    return int(float(load_config("runtime")["disk"]["raw_budget_gb"]) * GB)


def release(provenances: Iterable[FileProvenance], files_table: Path, data: Path) -> list[Path]:
    """Delete the raw files a compact CCD-sector holds (same name and sha256), if re-fetchable."""
    held = pd.read_parquet(files_table, columns=["file_name", "sha256"])
    copies = dict(zip(held["file_name"].astype(str), held["sha256"].astype(str), strict=True))
    chosen = [
        p.path
        for p in provenances
        if p.path.is_file() and copies.get(p.path.name) == p.sha256 and refetchable(p.path)
    ]
    deleted = []
    for path in check_paths([str(p) for p in chosen], data):
        path.unlink()
        deleted.append(path)
    return deleted


def stream_ccd_sector(
    key: Key,
    fetch: Callable[[], Sequence[FileProvenance]],
    work: Callable[[Path, Path], Mapping[str, Any]],
    data: Path,
    budget: int | None = None,
) -> dict[str, Any]:
    """Download, compact, work on and release one CCD-sector; return a summary."""
    cadences, files = compact_paths(data, key)
    fetched: Sequence[FileProvenance] = ()
    if not (cadences.is_file() and files.is_file()):
        fetched = fetch()
        write_ccd_sector(key, fetched, cadences.parent)
    result = dict(work(cadences, files))
    released = release(fetched, files, data)
    evicted = evict(data, budget_bytes() if budget is None else budget)
    return {
        "sector": key[0],
        "camera": key[1],
        "ccd": key[2],
        "downloaded": len(fetched),
        "released": len(released),
        "evicted": len(evicted),
        **result,
    }
