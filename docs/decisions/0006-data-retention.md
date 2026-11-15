# 0006. Data retention

- Status: Accepted (operator, 2026-11-15)
- Date: 2026-11-15
- Author: Mehmet Gümüş

## Context

On 2026-11-15 the system disk had about 54 GB free. The data directory held 58.6 GB, and 57.5 GB of it was 98,814 raw QLP light-curve FITS files in `cache/mast/qlp`. Almost all were downloaded for the cotrending studies (ADR 0004, ADR 0005, the adoption run): as basis and retention stars, and for the CCD checks read from file headers. Their results are already written: bases, retention tables, study summaries and light-curve tables. Every file is a public MAST/AWS product that can be fetched again by its URL. The gate, injection and campaign stages would download several times more.

## Decision

**Keep manifests, not copies of re-fetchable public files.**

### The manifest

`<data>/manifests/raw_files.parquet` has one row per raw file ever cached, with:
- source URL (and the MAST URL it mirrors, for AWS copies)
- product and product version, read from the HLSP file name
- size in bytes, sha256, and retrieval date (UTC)

It is built from the provenance sidecar written at download time (`golge.data.cache`). The sidecars stay. A file fetched again is checked against its recorded sha256; a different hash means a new product version, and it is reported, never silently accepted.

### Always kept

- results: TCE tables, FAR tables, reports, run records and job manifests (`runs.jsonl`, `manifest.duckdb`)
- cotrending bases and their retention tables and summaries
- configurations, logs, chain markers and the file manifests
- the pilot and benchmark light-curve tables (`campaigns/*/lightcurves*`)
- the gate sample (pool, checks and frozen folds, every version)
- test fixtures (in the repository)

### Disposable

A raw FITS file in `cache/mast/` may be deleted only when both conditions hold, verified per file:

1. **Manifest.** Its manifest entry is complete (URL, product, version, size, sha256, retrieval date), and the file on disk has that sha256 and size.
2. **Derived outputs.** Every output it was read for exists. A file can count only through these sources:
   - **a light-curve table:** its `segments` row has the same sha256, and the star's `points` table exists;
   - **a cotrending sample row:** the result of that study for the CCD-sector exists:
     - stage 1 and stage 1b: `study/ccd<sector><camera><ccd>_summary.json`;
     - the ADR 0004 diagnostic: the `bases_report.parquet` row, and the basis file when that row has one;
     - ADR 0005 and the adoption run: `retention/s<sector>_c<camera>_<ccd>_summary.json`;
   - **a CCD check from file headers:** its (TIC, sector) row in a `ccd_header_lookup.parquet`.

A file that fails either condition, or that no source mentions, is kept.

### Deletion procedure

Each step is separate and logged:

1. `golge retention-plan` writes `<data>/manifests/raw_files.parquet`. It also writes `<data>/manifests/deletions/<UTC>.parquet` (the exact list) and its `.json` summary (count and bytes). It deletes nothing.
2. `golge retention-prune <list>` reads that list. Before deleting anything, it checks that every path:
   - resolves inside the data directory (`GOLGE_DATA_DIR` or `%LOCALAPPDATA%\golge\Cache`);
   - lies under `cache/mast/`;
   - ends in `.fits`.

   If any path fails, it stops and deletes nothing.

   Each file is then hashed again just before deletion, and a file whose hash no longer matches is kept. The log records each deletion and the totals.

There are no wildcards, no directory removals, and nothing outside the data directory. Sidecars are kept.

### From now on

Raw files are streamed: CCD-sector by CCD-sector, downloaded, read into compact float32 arrays, used, and evicted when a disk budget is reached. Only files with a manifest entry are evicted. This is designed on a branch and shown to give identical results before it is used. A running step is never changed.

## Consequences

- About 57 GB is freed now. Later stages stay within a fixed disk budget.
- Re-running a study whose raw files were deleted means downloading them again. The manifest lists them, and their hashes show whether MAST changed a product since.
- Reproducibility rests on the manifests and on MAST keeping the products. MAST HLSP products are versioned (`_v01_`, `_v1_`), and a reprocessing gets a new version name.
