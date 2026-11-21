"""Running the gate and injection searches as bases are decided (operator, 2026-11-16).

A star is searched once every QLP CCD-sector it is searched in is decided:
it has a basis, or it stays uncotrended under the adopted rules (and its
events there take the uncotrended thresholds). Stars without QLP sectors are
ready at once. Each campaign reads its bases from a directory of its own
(``<campaign>/bases``), filled with atomic copies of the decided bases, so a
basis being written by the builder is never read half-written; a star's job
hash covers its own bases only, so bases decided later do not change the
hash of stars searched earlier.
"""

import hashlib
import shutil
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pandas as pd

from golge.cotrend.apply import basis_file
from golge.cotrend.stream_bases import Key, key_name, policy_status
from golge.search.stitch import choose_products


def star_keys(segments: pd.DataFrame, priority: Sequence[str]) -> list[Key]:
    """Return the QLP CCD-sectors a star is searched in (its stitched QLP sectors)."""
    if segments.empty:
        return []
    chosen = choose_products(segments, list(priority))
    keys = {
        (int(r["sector"]), int(r["camera"]), int(r["ccd"]))
        for r in segments.to_dict("records")
        if r["source_product"] == "QLP" and chosen.get(int(r["sector"])) == "QLP"
    }
    return sorted(keys)


def readiness(
    keys: Sequence[Key],
    bases_dir: Path,
    decided: Sequence[Path],
    policy: Mapping[str, Any] | None = None,
) -> tuple[bool, dict[str, str]]:
    """Return whether every key is decided, and each key's status.

    ``policy``: the frozen option (b) basis policy
    (``golge.cotrend.stream_bases.freeze_policy``). With it, a key without a
    basis or a decision that the policy does not build is "uncotrended"
    (decided); without it, such a key is "pending".
    """
    states = {key_name(k): policy_status(k, bases_dir, decided, policy) for k in keys}
    return all(s != "pending" for s in states.values()), states


def stage_bases(keys: Sequence[Key], source: Path, target: Path) -> list[Path]:
    """Copy the keys' basis files (npz and json) into ``target``, atomically; return the copies."""
    target.mkdir(parents=True, exist_ok=True)
    copied = []
    for key in keys:
        npz = basis_file(source, key)
        if not npz.is_file():
            continue
        for path in (npz, npz.with_suffix(".json")):
            destination = target / path.name
            if destination.is_file():
                continue
            partial = destination.with_name(destination.name + ".partial")
            shutil.copy2(path, partial)
            partial.replace(destination)
            copied.append(destination)
    return copied


def bases_tag(keys: Sequence[Key], bases_dir: Path) -> str:
    """Return a sha256 over a star's CCD-sectors and the bytes of their bases ("none" if none)."""
    digest = hashlib.sha256()
    for key in sorted(keys):
        digest.update(key_name(key).encode())
        path = basis_file(bases_dir, key)
        digest.update(path.read_bytes() if path.is_file() else b"none")
    return digest.hexdigest()
