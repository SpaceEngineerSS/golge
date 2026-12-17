"""Disk budget for raw files (ADR 0006, streaming).

When the raw files under ``<data>/cache/mast/`` exceed the budget
(``configs/runtime.toml [disk] raw_budget_gb``), the oldest are evicted until
the total is back under it. Only re-fetchable files are evicted: a raw FITS
file whose manifest entry (provenance sidecar) is complete and whose size
matches it. Files in use (``keep``) and anything else are never touched, and
every path passes ``golge.data.retention.check_paths`` first.
"""

from collections.abc import Iterable
from pathlib import Path

from golge.data.retention import check_paths, manifest_entry


def raw_files(data: Path) -> list[Path]:
    """Return the raw FITS files of the cache, oldest modification first."""
    return sorted((data / "cache" / "mast").rglob("*.fits"), key=lambda p: p.stat().st_mtime)


def refetchable(path: Path) -> bool:
    """Whether a raw file has a complete manifest entry matching its size."""
    entry = manifest_entry(path)
    return bool(entry["complete"]) and int(entry["size_bytes"]) == path.stat().st_size  # type: ignore[call-overload]


def evict(data: Path, budget_bytes: int, keep: Iterable[Path] = ()) -> list[Path]:
    """Delete the oldest re-fetchable raw files until the cache fits the budget.

    Returns the deleted paths. Files in ``keep`` are never deleted; when the
    rest cannot bring the total under the budget, as many as possible are
    deleted and the caller sees the total still above it.

    Each file is listed and its size read once, and a file's manifest entry
    is read only when its turn comes, oldest first, until the total fits:
    with the cache at its budget the fetch calls this after every batch, and
    reading the entries of every file each time took longer than the batch
    (docs/reports/p3-fetch-step-time.md).
    """
    sized = [(path, path.stat()) for path in (data / "cache" / "mast").rglob("*.fits")]
    sized.sort(key=lambda item: item[1].st_mtime)
    total = sum(stat.st_size for _, stat in sized)
    if total <= budget_bytes:
        return []
    kept = {p.resolve() for p in keep}
    chosen: list[Path] = []
    for path, stat in sized:
        if total <= budget_bytes:
            break
        if (kept and path.resolve() in kept) or not refetchable(path):
            continue
        chosen.append(path)
        total -= stat.st_size
    deleted = []
    for path in check_paths([str(p) for p in chosen], data):
        path.unlink()
        deleted.append(path)
    return deleted


def cache_bytes(data: Path) -> int:
    """Return the total size of the raw files in the cache."""
    return sum(p.stat().st_size for p in raw_files(data))
