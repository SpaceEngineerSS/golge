# The tables of finished campaigns: what is needed afterwards, and a retention rule (proposal)

**Label: exploratory, validation incomplete. A proposal: nothing here is implemented, and nothing was deleted, moved or compressed.** Measured on the development machine on 2026-12-17, on campaigns 1 and 2 (2,000 stars each). The campaigns on TIKE were not seen.

## What a finished campaign holds

Campaign 2 (5 sectors), 2.12 GB:

| Files (`campaigns/campaign-N/`) | Size | Share | Read after the search by |
|---|---|---|---|
| `lightcurves/tic*_points.parquet` (one per star) | 1,956 MB | 92.3 % | first look, triage, second look and their figures, **only for stars with a promoted TCE**; a new search; an injection measurement |
| `search/observed/tic*_duo_candidates.parquet` | 46 MB | 2.2 % | nothing after the search (diagnostic) |
| `search/observed/tic*_tces.parquet` | 36 MB | 1.7 % | first look (every star) |
| `search/observed/tic*_detections.parquet`, `tic*_periodic.parquet` | 40 MB | 1.9 % | the platform comparison; diagnostics |
| `lightcurves/tic*_segments.parquet` | 16 MB | 0.8 % | triage (the CCD of every star's sectors; the product searched) |
| `search/observed/tic*_events.parquet` | 15 MB | 0.7 % | triage (the same-time count needs **every** star's events) |
| `search/observed/tic*_summary.json` | 3 MB | 0.2 % | triage (basis state); status; second look (star count) |
| manifest, bases, selection, file list, stellar parameters, logs | 5 MB | 0.2 % | everything |

Reports (`previews/campaign-N*/`) are about 0.1 GB per campaign. Campaign 1 (3 sectors) is 0.64 GB with the same proportions.

## What re-triage and the second look need

- **Every star:** the segments tables, the events tables, the TCE tables, the summaries, the selection, the stellar parameters. Together under 4 % of the campaign.
- **Stars with at least one promoted TCE:** their points tables. The triage, the report flags, the second look and every figure read the points of exactly these stars and of no other.

| Campaign | Stars | Stars with a promoted TCE | Their points tables | All points tables |
|---|---|---|---|---|
| 1 | 2,000 | 18 | 0.01 GB | 0.54 GB |
| 2 | 2,000 | 134 | 0.18 GB | 1.96 GB |

**Between 98 % and 91 % of the points tables belong to stars that no report ever reads again.**

## What compression would give

The points tables are Parquet with Snappy, one row group. Rewritten with zstd at level 9, the same values in every column (checked on 20 files of campaign 2, schema and values equal): 19.3 MB become 16.5 MB, **15 % smaller**. Keeping only the columns the triage reads gains another 5 %. Not worth a rewrite of every file: the bytes are the flux values themselves.

## The proposed rule (not implemented)

> After a campaign's first look, triage and second look are written, the points tables of the stars **without any promoted TCE** may be removed. Everything else of the campaign is kept.

- **What stays possible:** re-triage and the second look with any later rules, every figure, the status, the same-time counts (the events tables stay), the counts of stars searched.
- **What is given up:** searching those stars again, or injecting into them (the triage recovery measurement used 400 stars of each of campaigns 1 and 2), without fetching them again. The fetch is repeatable: `files.parquet` keeps every star's file list and `fetch_log.parquet` what was fetched; a campaign of 2,000 stars took 42 minutes to 4 hours to fetch on the development machine. A re-fetched table holds the same fluxes but a new retrieval time in its `retrieved_utc` column, so it is not bit-identical to the removed one.
- **What it saves:** by the two campaigns measured, 90 % and more of each campaign's tables; for the roughly 13 GB of campaigns 7 to 11 and the 14 GB expected of 12 to 20, about 24 GB of 27. For the campaigns on TIKE the share is not known: campaigns 4, 10 and 11 have 23,000 to 38,000 promoted TCEs, but it is the number of stars that counts, and that is in tables that are not here.
- **How it would be done, if approved,** in the manner of the raw-file rule (ADR 0006) and of the operator's safety rule for deletions: only files named `tic<id>_points.parquet` inside `campaigns/campaign-<N>/lightcurves/` of the data directory; only for a campaign whose chain is done and whose three reports exist; the list of files written to a manifest of deletions first, every path checked to start with the data directory, the total logged; one failed check and nothing is deleted; a dry run that only writes the list as the default. It would be an ADR (an amendment of 0006) and a command of its own, run by the operator, never by a chain.
- **Alternatives:** keep everything (27 GB for campaigns 7 to 20, and the home directory's limit unknown: `df` shows 8.0E); or remove the points tables of whole campaigns (saves the remaining tenth as well, and ends re-triage without a re-fetch); or bring the tables of finished campaigns back to the development machine before removing them there (27 GB to download).

## The sizes, from now on

`scripts/p3_campaign_status.sh` now ends each campaign's line with the size of its tables and of its reports, and prints a last line with the size of the whole data directory, of the campaigns, of the reports and of the raw cache. The last line reads every directory entry and can take minutes (more than nine on the development machine, whose data directory is large); `GOLGE_STATUS_SIZES=campaigns` leaves it out and `GOLGE_STATUS_SIZES=0` every size. The status printed at the end of a series leaves the last line out.

## Open

- The decision is the operator's: the rule, an alternative, or nothing.
- The raw cache is bounded at 20 GB by the existing rule. The cotrending bases and their retention tables under `campaigns/cotrend/` grow with every CCD-sector that gets a basis; their size on TIKE is not known here and will show in the new last line.
