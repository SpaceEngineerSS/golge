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

## On TIKE with `fd40e0f`, and two failures (operator's report, 2026-12-18)

**The batch line on TIKE** (campaigns 12 to 16): per batch of 100 stars, download 9 to 13 s, tables 12 to 14 s, **eviction 115 to 132 s**. The eviction is now about five times the rest of the batch. The home directory is a network file system.

**Can the eviction avoid listing the whole cache every batch? Yes; not done in this commit.** What it still does per batch: one walk of `<data>/cache/mast` with a `stat` of every raw file (tens of thousands of network round trips on NFS), then the manifest entry of each file it deletes, oldest first. The fetch step knows every file it adds (the path in each download's provenance) and every file it deletes, and nothing else writes the raw cache while a campaign's fetch runs (the steps of a chain run one after another). So the list and sizes can be made once when the step starts and then kept up to date in memory: add a batch's downloads, remove what was deleted. What stays per batch is reading the manifest entries of the files to delete and the deletions themselves, about as many as one batch downloads. The files chosen would be the same, oldest first, so nothing the search reads would change. Expected: a few seconds instead of about two minutes. That is an estimate, not a measurement. If the list went stale (something else writing the cache during the step), the step would delete less than it should, never a file in use. The bases step (`golge.cotrend.stream_bases`) calls the same `evict` and would need the same change.

### Campaign 15: a short file kept in the cache

`c01_fetch` failed twice (04:54Z, and 07:10Z after 45 s). astropy warned "File may have been truncated: actual file length (213440) is smaller than the expected size (221760)", then the QLP reader raised `TypeError: buffer is too small for requested array`. `write_tables` caught only `KeyError`, `ValueError` and `OSError`, so the `TypeError` stopped the step. And the short file stayed in the cache under its final name, so every rerun read it again.

How a short file got there is not known. urllib3 2.8 refuses a body shorter than its `Content-Length` and the client retries that as a transient failure, so the body either came without a length that disagreed with it or was cut while being written to disk. **Which star and file it was is not known here**: the lines quoted name neither. On TIKE, read-only: `find ~/golge-data/cache/mast -name '*.fits' -size 213440c`. The new code also names the file in the step's log when it removes it.

What changed (`golge.data.fits_size`, `golge.data.cache`, `golge.campaign.fetch`, `explore-fetch`):

- **Before a FITS file is cached**, its body is checked against its headers: every HDU's data must be there, `|BITPIX|/8 x GCOUNT x (PCOUNT + NAXIS1 x ... x NAXISn)` bytes after its header (FITS Standard 4.0, section 7.3). A short body is downloaded again, at most `[download] whole_file_attempts` (3) times in all, with `[http] retry_pause_s` between tries, each try logged. After the last it is never cached. After writing, the file's size is compared with the body's before the rename.
- **A cached file** is checked when it is used: its size against the size recorded in its sidecar at download, and the same header test. A file that fails is logged ("Removing cached <path> (<why>)"), removed with its sidecar, and downloaded again.
- **A file the reader cannot read** (`TypeError` is now caught with the others) is removed from the cache and downloaded once more, with the same bounded check, then read again.
- **A star whose file is still short or unreadable** is recorded in `<campaign>/fetch_failed.parquet` (TIC, files and errors, UTC). Its tables are removed and the step goes on. Such a star is left out of the selected stars (`_selected`: bases, search, their status) and out of the chain's completion test. The step exits 0 when these are the only incomplete stars. A star whose download failed on the network stays incomplete as before (exit 1, fetched again by the next run). To try a recorded star again, delete its row.
- Tested on the real QLP fixture cut to 80,000 of 83,520 bytes (`tests/unit/test_whole_files.py`). The reader raises the same `TypeError` on it, and the step now goes on. A short file in the cache is removed and downloaded again. A download that stays short is tried three times and never cached. A star with such a file is recorded and its neighbour in the batch is fetched. The AWS-or-MAST download tests now serve a whole synthetic FITS body (`tests/unit/test_download.py`).

### Campaign 16: one HTTP 503 stopped the selection

`c00_select` failed at 04:55Z: `EndpointError: HTTP 503 from .../hlsp_qlp_tess_ffi_s0085_tess_v01_llc-fits.sh: no Content-Length`. The size of a bulk script was asked with one `HEAD` request and no retry. The byte ranges and the product page had three tries 15 s apart. Restarted at 07:10Z, the selection passed in 54 s.

Now the size request (`golge.data.tglc_lists.content_length`), every byte range (`http_range_reader`) and the product page (`bulk_index.page_links`) retry HTTP 429 and 5xx, dropped connections and timeouts with the `[network]` backoff, the same as the TIC queries: pauses from 30 s doubling to 20 min, at most 2 h per request, each retry a warning in the log. A client error (404) still fails at once. The size request now reports the real status and reason of a failed answer; "no Content-Length" is said only when the answer was good and had none. The TGLC target lists and the TGLC download scripts use the same two functions and retry the same way.

**Nothing the search reads changed.** `git diff fd40e0f -- src` touches the download cache, the fetch's reading loop, the bulk-script requests, `_selected` and `explore-fetch`. A file that is whole gives byte for byte the table it gave before. No reader, schema, search, detrending or cotrending file and no search threshold changed.
