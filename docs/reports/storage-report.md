# Storage report (2026-12-06; report only, nothing deleted)

Measured read-only at 2026-12-06T00:59Z (sizes from the file system; no file opened), before campaign 3 started. Sizes in GiB (2^30 bytes). **Nothing was deleted, moved or changed for this report.** By the gate rule the sealed files `campaigns/gate/fits/` and `campaigns/gate/gate_fold0_objects.parquet` were not listed; they are in none of the numbers.

## Free disk

- **C: 75.8 GiB free of 952.9 GiB** (92 % in use).
- **The data directory (`%LOCALAPPDATA%\golge\Cache`) holds 20.0 GiB in 439,985 files**: 2.1 % of the disk. The other 857 GiB in use are outside the data directory and were not examined.
- So the project cannot free more than about 14 GiB (below); if the disk needs more room, it has to come from elsewhere.
- The limit for tonight (`configs/exploratory.toml [queue] min_free_disk_gb = 25`): no new campaign starts below 25 GiB free. At 76 GiB there is room.

## The 20 largest directories under the data directory

To a depth of four levels; a directory and its parent both appear, so the rows do not add up.

| # | Directory | GiB | Files |
|---|---|---|---|
| 1 | `cache` | 12.71 | 264,432 |
| 2 | `cache/mast` | 12.42 | 263,880 |
| 3 | `campaigns` | 6.83 | 164,492 |
| 4 | `cache/mast/qlp` | 6.56 | 234,989 |
| 5 | `cache/mast/tess-spoc` | 5.46 | 21,279 |
| 6 | `campaigns/gate` | 2.22 | 7,305 |
| 7 | `campaigns/gate/lightcurves` | 2.08 | 1,488 |
| 8 | `campaigns/campaign-2` | 1.97 | 18,027 |
| 9 | `campaigns/campaign-2/lightcurves` | 1.84 | 4,000 |
| 10 | `campaigns/injection` | 1.11 | 97,446 |
| 11 | `campaigns/injection/search` | 0.86 | 79,416 |
| 12 | `campaigns/injection/search/injection` | 0.81 | 77,664 |
| 13 | `campaigns/campaign-1` | 0.60 | 18,017 |
| 14 | `campaigns/campaign-1/lightcurves` | 0.52 | 4,000 |
| 15 | `campaigns/cotrend` | 0.44 | 9,607 |
| 16 | `cache/mast/tglc` | 0.34 | 7,578 |
| 17 | `cache/tic_tiles` | 0.29 | 552 |
| 18 | `campaigns/pilot` | 0.28 | 10,937 |
| 19 | `campaigns/cotrend/confirm` | 0.25 | 5,727 |
| 20 | `catalogs` | 0.23 | 77 |

## What would be reclaimable, by category

| Category | GiB | Cost of removing it |
|---|---|---|
| **Raw FITS that meet the two manifest conditions** (complete manifest entry, size matching it): 35,108 files under `cache/mast` (QLP 6.46, TESS-SPOC 5.46, TGLC 0.34, TESS-SPOC CBV 0.02) | **12.28** | None for finished steps: the tables are extracted; a step that needs a file again downloads it |
| Frozen code copies (`code/`, 37 commits; all but the copies running chains use) | 0.10 | regenerable, at the cost named |
| TIC tile cache (`cache/tic_tiles`; re-queried from MAST when needed, slowly) | 0.29 | regenerable, at the cost named |
| Bulk indexes (`catalogs/bulk_index`; rebuilt at about 2.5 min per sector) | 0.22 | regenerable, at the cost named |
| Check copy of the pilot light curves (`campaigns/pilot/lightcurves_p3check`) | 0.09 | regenerable, at the cost named |
| Cotrending confirmation and diagnostic tables (`campaigns/cotrend/confirm`, `diagnostic`; rerun to regenerate, hours) | 0.31 | regenerable, at the cost named |
| Benchmark campaign (`campaigns/benchmark`; rerun to regenerate) | 0.20 | regenerable, at the cost named |
| TESScut cutouts of the closer look (`previews/campaign-2/tic63015614/*.fits`; re-fetchable) | 0.06 | regenerable, at the cost named |
| **Total** | **13.57** | |

- Of the raw cache (12.32 GiB of FITS) only 8 files (0.03 GiB, `cache/mast/spoc-cbv-2min`) do not meet the two conditions.
- The provenance sidecars of the raw files (`cache/mast/**/*.json`, 0.10 GiB in 225,000 small files) are the manifest entries themselves and are not counted as reclaimable.

## Not reclaimable without losing results or a refetch of days

- Light-curve tables of the campaigns: 4.88 GiB (gate 2.08, campaign 2 1.84, campaign 1 0.52, injection 0.19, benchmark 0.15, pilot 0.09).
- Search and injection outputs: injection 0.86 GiB, campaigns 1 and 2 0.21 GiB, gate 0.05 GiB.
- Bases, manifests, known-object tables, run logs, previews with their hand-written readings: under 0.3 GiB together.

## What tonight's campaigns add

- **Raw cache:** campaign 3 needs about 32,000 QLP files (16 sectors, ten of them at 200 s cadence) and the files of every basis it builds: more than the 7.6 GiB left under the 20 GB raw budget (`configs/runtime.toml [disk] raw_budget_gb`).
- **A point for the operator's decision.** The instruction for tonight says both "no deletion" and "the 20 GB raw budget". The budget is enforced by the pipeline itself (ADR 0006): when the raw cache exceeds it, the fetch and the bases steps remove the oldest raw FITS that meet the two manifest conditions, exactly the category of the first row above, and nothing else. I read the instruction as: I delete nothing, and the campaigns run with the budget as campaign 2 did. So **the pipeline's budget eviction is expected to remove re-fetchable raw FITS during campaign 3**; it is the only thing that removes files tonight, and what it removed is reported in the journal. If no eviction at all was meant, the budget has to be raised instead (about 45 to 50 GiB of raw files for campaign 3, which would bring the disk close to the 25 GiB limit).
- **Tables:** campaign 2 (5 sectors, 2,000 stars) holds 1.84 GiB of light-curve tables; campaign 3 (16 sectors) is expected to hold 8 to 12 GiB.
- **Expected free disk after campaign 3:** about 55 to 60 GiB.
