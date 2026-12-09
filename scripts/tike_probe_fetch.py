"""Time the indexed fetch of the probe's 20 campaign-style stars (TIKE probe).

The stars are the first 20 selected stars of campaign 3 (exploratory,
validation incomplete) with their 349 light-curve files (291 QLP, 58
TESS-SPOC, Sectors 17 to 86); the URLs in ``scripts/tike_probe_files.csv``
come from the official bulk download scripts through the campaign's
``files.parquet``. The fetch is the campaign's own
(``golge.campaign.fetch.fetch_indexed``, the configured number of
connections): files from the AWS copy where it has them, MAST otherwise.

The reference numbers are those the same 20 stars took on the development
machine inside the first batch of 100 stars of campaign 3 (2026-12-06,
``fetch_log.parquet``; a home connection, 8 connections).

usage: GOLGE_DATA_DIR=<dir> python scripts/tike_probe_fetch.py <files.csv> <out dir>
"""

import json
import sys
import time
from collections import Counter
from pathlib import Path
from urllib.parse import urlparse

import pandas as pd

from golge.campaign.fetch import fetch_indexed
from golge.config import load_config
from golge.data import bulk_index
from golge.paths import data_dir

# Development machine, the same 20 stars (see the module docstring).
REFERENCE = {"download_s": 114.9, "normalise_s": 12.4, "files": 349, "points": 2_082_943}


def sources(cache: Path) -> Counter[str]:
    """Count the hosts the cached files came from, from their provenance sidecars."""
    hosts: Counter[str] = Counter()
    for sidecar in cache.rglob("*.json"):
        try:
            record = json.loads(sidecar.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        url = record.get("source_url") if isinstance(record, dict) else None
        if url:
            hosts[urlparse(str(url)).netloc] += 1
    return hosts


def main() -> int:
    """Fetch the listed stars once and print the timings beside the reference."""
    table = pd.read_csv(sys.argv[1])
    out = Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    files = bulk_index.files_of(table)
    connections = int(load_config("runtime")["download"]["aws_connections"])
    print(f"data directory: {data_dir()}")
    print(f"{len(files)} stars, {len(table)} files, {connections} connections")
    start = time.monotonic()
    results = fetch_indexed(files, out, {}, connections)
    wall = time.monotonic() - start
    failures = [(r.tic_id, r.failures) for r in results if r.failures]
    download = sum(r.fetch_s for r in results)
    normalise = sum(r.normalise_s for r in results)
    size = sum(p.stat().st_size for p in (data_dir() / "cache").rglob("*.fits"))
    print(f"stars fetched: {len(results)}; incomplete: {len(failures)}")
    for tic, why in failures:
        print(f"  TIC {tic}: {'; '.join(why)[:300]}")
    print(f"segments: {sum(r.segments for r in results)} (reference {REFERENCE['files']})")
    print(f"points: {sum(r.points for r in results)} (reference {REFERENCE['points']})")
    print(f"raw FITS downloaded: {size / 2**20:.1f} MiB")
    print(f"sources of the files: {dict(sources(data_dir() / 'cache'))}")
    print()
    print("                      here      development machine")
    print(f"download, s      {download:9.1f}    {REFERENCE['download_s']:9.1f}")
    print(f"normalise, s     {normalise:9.1f}    {REFERENCE['normalise_s']:9.1f}")
    print(f"wall clock, s    {wall:9.1f}    {'(not recorded)':>9}")
    if download > 0:
        print(f"download speed-up: {REFERENCE['download_s'] / download:.1f} times")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
