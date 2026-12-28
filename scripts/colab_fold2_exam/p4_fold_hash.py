"""The frozen folds' sha256 on Linux.

``golge.validation.sample.fold_hash`` hashes a CSV text that pandas writes with
the platform's line ending. The folds were frozen on Windows (CR LF), so on
Linux (LF) the same rows give another hash and every gate step refuses them.
``install`` puts the same function with the ending fixed to CR LF in its place;
the frozen hashes in configs/validation.toml are compared as before.

Usage: python scripts/p4_fold_hash.py    checks folds 0, 1 and 2 with both endings
"""

import hashlib
import io

import pandas as pd

from golge.validation import sample


def fold_hash(fold: pd.DataFrame, ending: str = "\r\n") -> str:
    """Return the fold's sha256 as ``sample.fold_hash`` gives it on Windows."""
    canonical = fold.sort_values(["tic_id", "component"]).reset_index(drop=True)
    buffer = io.StringIO(newline="")
    canonical[sorted(canonical.columns)].to_csv(
        buffer, index=False, float_format="%.10g", lineterminator=ending
    )
    return hashlib.sha256(buffer.getvalue().encode("utf-8")).hexdigest()


def install() -> None:
    """Use the Windows line ending in this process."""
    sample.fold_hash = fold_hash


if __name__ == "__main__":
    from golge import cli
    from golge.config import load_config

    frozen = load_config("validation")["folds"]["fold_sha256"]
    for k, want in enumerate(frozen[:3]):
        rows = pd.read_parquet(cli._gate_root() / f"fold{k}.parquet").drop(columns="fold", errors="ignore")  # noqa: SLF001
        print(f"fold {k}: {len(rows)} rows, CR LF equal to the frozen hash: {fold_hash(rows) == want}, LF: {fold_hash(rows, chr(10)) == want}")
