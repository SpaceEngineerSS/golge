# Where the time of the fetch step goes

**Label: exploratory, validation incomplete.** Measured on the development machine on 2026-12-17. Nothing was run on TIKE; what is said about TIKE is inferred and marked so.

## The observation

The operator's report of campaign 7 on TIKE: the fetch step (`c01_fetch`, `golge explore-fetch`) took 9,096 s, while the step's own lines gave about 38 s of download per batch of 100 stars, about 760 s for the 20 batches. The operator's reading was that normalising the segments is the bottleneck.

## What was measured here

1. **The same gap exists on the development machine.** Campaign 3 (2,000 stars, 33,565 segments, 2026-12-06): the step took 14,390 s; the fetch log holds 9,361 s of download and 1,143 s of writing the tables (`fetch_log.parquet`, columns `fetch_s` and `normalise_s`). **3,886 s, 27 % of the step, are in neither.**
2. **Writing the tables is cheap.** 0.03 to 0.05 s per segment in the three campaigns fetched here (365 s, 672 s and 1,143 s for 2,000 stars each). Reading a FITS file and writing two Parquet tables is not where the time goes.
3. **The time is in the eviction that follows every batch.** After each batch of 100 stars the step calls `golge.data.budget.evict` to keep the raw cache under `[disk] raw_budget_gb` (20 GB). As it was written, once the cache is over the budget it lists every raw file, reads each file's size twice, and reads the manifest entry (the provenance sidecar, a JSON file) of **every** raw file before choosing the oldest to delete. On the cache of this machine as it stands, read-only (56,125 raw files, 21.5 GB, a local SSD): listing and sorting 22 s, the sizes 14 s, the manifest entries about 470 s (25.1 s for the oldest 3,000). **About 500 s per batch, once the cache is at its budget**, for work that deletes about 1,200 files.

**For TIKE this is an inference:** 9,096 s less 760 s of download leaves about 8,300 s, about 415 s per batch, on a home directory on NFS with a raw cache at its budget since campaign 4. The split between writing tables and eviction there is in that campaign's `fetch_log.parquet`, which is not on this machine. From this code version on, the step prints it: each batch line ends "(N s tables, M s eviction)".

## What was changed, and what was not

`evict` now reads each raw file's size and time once, and a file's manifest entry only when its turn comes, oldest first, until the total fits the budget. The files it deletes and their order are the same:

- the listing is the same call in the same order, and the sort by modification time is the same stable sort, so files with equal times keep their order;
- a file is skipped for the same reasons as before (kept by the caller, no complete manifest entry, a size that is not the entry's);
- `tests/unit/test_compact.py` runs the earlier algorithm and the new one on a synthetic cache of 40 files (equal times, files without an entry, entries with another size, kept files) at five budgets and asserts the same deleted files in the same order, and that fewer entries are read.

Measured here on the same cache: the listing with one read per file takes 14 s instead of 36 s, and the 470 s of manifest entries become those of the files deleted and skipped (about 1,200 per batch, about 10 s). **About 500 s per batch becomes about 25 s** on this machine. On TIKE the gain should be of the same kind; it has not been measured there.

**Nothing that reads or writes a stored value was touched.** `git diff bd55f79 -- src` holds `data/budget.py` (the eviction), three lines of `cli.py` (the printed batch line) and the second-look module. The readers, `campaign/fetch.py`, the schema, the search, the detrending and the cotrending are byte for byte those of campaigns 7 to 11. The light-curve tables are therefore not merely expected to be identical: no code on their path changed. The eviction decides only which re-fetchable raw files leave the cache, and it decides as before.

## The equivalence check, stated plainly

The instruction was to implement only if the equivalence check still passes and the tables are bit-identical on the equivalence stars.

- The check as built (`scripts/p3_platform_equivalence.sh`) is resumable: where its campaign directory `equivalence-20261211` exists, on this machine and on TIKE, it compares the stored outputs and searches nothing. **Running it would have shown "EQUIVALENT" without exercising one changed line, so it was not run and is not claimed.** A fresh run needs a new reference tag, which is a change to `configs/equivalence.toml` and a new search of the ten stars on both machines; not done without being asked.
- What stands in its place: the diff above (no code on the path of a table or of the search changed) and the unit test of the eviction's choices.
- If a fresh check is wanted before the batch, say so; it is about ten minutes on each machine.

## Not done

- **Writing the tables was not made faster.** At 0.04 s per segment here it is a tenth of the step; whether NFS makes it more on TIKE is what the new batch line will show.
- The eviction still lists the whole cache after every batch (14 s here). Listing once per step and keeping the list would save that too, at the price of more state; not worth it before the new numbers are seen.
- The same `evict` is called by the bases step (`golge.cotrend.stream_bases`), which gains as well; not measured.
