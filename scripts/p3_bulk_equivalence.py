"""Equivalence of the indexed fetch path with the per-star MAST path, on stars already fetched.

The old path asked MAST per star (``golge.campaign.fetch.fetch_star``,
``golge.data.mast.short_cadence_sectors``). The new one reads the per-sector
indexes of the official bulk scripts (``golge.data.bulk_index``) and the
official target lists (``golge.data.target_lists``). This script compares the
two on gate stars fetched the old way:

1. Files: for every sample star, the QLP and TESS-SPOC file names of its
   segments table against the index rows of its TIC in the sample's sectors.
   The sample holds only stars whose old files all lie in those sectors.
2. Sectors: for every star of the gate pool, the QLP and TESS-SPOC sectors
   MAST listed (``pool_checks.parquet``) against the index, within the
   sample's sectors.
3. Bytes: every file of the sample is downloaded again through the new path
   into a scratch data directory, and its sha256 compared with the one
   recorded by the old path.
4. FFI-only: the verdict of the target lists against the verdict of the old
   per-star query, for the gate pool and the pilot selection.

Nothing in the data directory is changed except the report, written to
``catalogs/bulk_index/equivalence_<utc>.json``. Exit status 1 if anything
differs.

Usage: p3_bulk_equivalence.py <sample.json> <scratch data directory>
(sample.json: {"sectors": [...], "stars": [...]}).
"""

import json
import os
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from golge.campaign.fetch import fetch_indexed
from golge.config import load_config
from golge.data import bulk_index, target_lists
from golge.paths import ENV_VAR, data_dir

PRODUCTS = ("QLP", "TESS-SPOC")


def old_files(gate: Path, tic: int) -> dict[str, str]:
    """Return file name -> sha256 of a star's QLP and TESS-SPOC files from the old path."""
    table = pd.read_parquet(
        gate / "lightcurves" / f"tic{tic}_segments.parquet",
        columns=["source_product", "file_name", "sha256"],
    )
    table = table[table["source_product"].isin(PRODUCTS)]
    return dict(zip(table["file_name"].tolist(), table["sha256"].tolist(), strict=True))


def main() -> int:  # noqa: C901, PLR0912, PLR0915 - one linear comparison in four parts
    """Compare the two paths, write the report, return 1 if anything differs."""
    sample = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    scratch = Path(sys.argv[2])
    sectors, stars = [int(s) for s in sample["sectors"]], [int(t) for t in sample["stars"]]
    data = data_dir()
    gate = data / "campaigns" / "gate"
    report: dict[str, object] = {
        "utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "sectors": sectors,
        "sample_stars": len(stars),
    }
    differences: list[str] = []

    # 1. Files of the sample stars.
    indexed = {p: [s for s in sectors if s in bulk_index.indexed_sectors(p)] for p in PRODUCTS}
    report["indexed_sectors"] = indexed
    pool = pd.read_parquet(gate / "pool_checks.parquet")
    pilot = pd.read_parquet(data / "campaigns" / "pilot" / "selection.parquet")
    pilot = pilot[pilot["ffi_only"].notna()]
    every_tic = sorted({*stars, *(int(t) for t in pool["tic_id"])})
    begin = time.perf_counter()
    found = pd.concat(
        [bulk_index.lookup(p, indexed[p], every_tic) for p in PRODUCTS], ignore_index=True
    )
    report["lookup_s"] = round(time.perf_counter() - begin, 2)
    report["lookup_stars"] = len(every_tic)
    of_sample = found[found["tic_id"].isin(stars)]
    files = bulk_index.files_of(of_sample)
    new_names = {t: set(g["file_name"]) for t, g in of_sample.groupby("tic_id")}
    old = {t: old_files(gate, t) for t in stars}
    n_old = sum(len(v) for v in old.values())
    for tic in stars:
        new = new_names.get(tic, set())
        if set(old[tic]) != new:
            only_old, only_new = sorted(set(old[tic]) - new), sorted(new - set(old[tic]))
            differences.append(f"files of TIC {tic}: only old {only_old}, only new {only_new}")
    report["old_files"] = n_old
    report["new_files"] = len(of_sample)

    # 2. Sectors of every pool star, within the sample's sectors.
    by_star: dict[tuple[int, str], set[int]] = {}
    for t, p, s in zip(
        found["tic_id"].tolist(), found["product"].tolist(), found["sector"].tolist(), strict=True
    ):
        by_star.setdefault((int(t), str(p)), set()).add(int(s))
    compared = 0
    for tic, text in zip(pool["tic_id"].tolist(), pool["products"].tolist(), strict=True):
        listed = json.loads(text)
        for product in PRODUCTS:
            was = {int(s) for s in listed.get(product, [])} & set(indexed[product])
            now = by_star.get((int(tic), product), set())
            compared += 1
            if was != now:
                differences.append(
                    f"{product} sectors of TIC {tic}: MAST query {sorted(was)}, index {sorted(now)}"
                )
    report["pool_star_products_compared"] = compared

    # 4. FFI-only verdicts (before the data directory is switched).
    exptimes = [float(x) for x in load_config("selection")["ffi_only"]["short_cadence_exptimes_s"]]
    short = target_lists.short_cadence_sectors(
        [*pool["tic_id"].tolist(), *pilot["tic_id"].tolist()], exptimes
    )
    verdicts = {"pool": 0, "pilot": 0}
    notes: list[str] = []
    for name, table in (("pool", pool), ("pilot", pilot)):
        for row in table.to_dict("records"):
            tic = int(row["tic_id"])
            verdicts[name] += 1
            if bool(row["ffi_only"]) != (not short[tic]):
                differences.append(
                    f"FFI-only of TIC {tic} ({name}): old {bool(row['ffi_only'])}, "
                    f"target lists give sectors {short[tic]}"
                )
            elif name == "pilot":
                before = sorted(int(s) for s in row["short_cadence_sectors"])
                if before != short[tic]:
                    notes.append(
                        f"TIC {tic}: same verdict; old sectors {before}, lists {short[tic]}"
                    )
    report["ffi_only_verdicts_compared"] = verdicts
    report["pilot_sector_notes"] = notes

    # 3. The bytes, through the new path, into the scratch directory.
    os.environ[ENV_VAR] = str(scratch)
    connections = int(load_config("runtime")["download"]["aws_connections"])
    begin = time.perf_counter()
    results = fetch_indexed(files, scratch / "lightcurves", {}, connections)
    report["fetch_s"] = round(time.perf_counter() - begin, 1)
    report["download_s"] = round(sum(r.fetch_s for r in results), 1)
    report["normalise_s"] = round(sum(r.normalise_s for r in results), 1)
    checked = 0
    for result in results:
        differences.extend(f"TIC {result.tic_id}: {failure}" for failure in result.failures)
        table = pd.read_parquet(
            scratch / "lightcurves" / f"tic{result.tic_id}_segments.parquet",
            columns=["file_name", "sha256"],
        )
        got = dict(zip(table["file_name"].tolist(), table["sha256"].tolist(), strict=True))
        for name, digest in old[result.tic_id].items():
            checked += 1
            if got.get(name) != digest:
                differences.append(f"sha256 of {name}: old {digest}, new {got.get(name)}")
    report["sha256_compared"] = checked
    report["differences"] = differences
    out = data / "catalogs" / "bulk_index" / f"equivalence_{report['utc']}.json".replace(":", "")
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "differences"}, indent=1))
    print(f"{len(differences)} differences; report {out}")
    for line in differences[:40]:
        print("  ", line)
    return 1 if differences else 0


if __name__ == "__main__":
    sys.exit(main())
