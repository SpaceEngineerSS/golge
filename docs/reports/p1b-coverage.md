# Phase 1b pilot: light-curve coverage of FFI-only stars

- Date: 2026-11-02 (final run 20:47Z to 21:17Z)
- Configuration hash: `c3b05d972792d6a4b63d916cafa7dd1c6b308edfc174ce4e319b928af33ab2c1` (every command of the final run; `runs.jsonl` in the campaign directory)
- Commands: `golge sync-known`, `select`, `match-gaia --endpoint gaia_ari`, `fetch --campaign`, `tglc-lists`, `coverage`
- Outputs (data directory, `campaigns/pilot/`): `selection.parquet`, `coverage_by_bin.parquet`, `coverage_by_sector.parquet`, `coverage_multi_year_pairs.parquet`, `tglc_target_lists.parquet`, `fetch_log.parquet`, `lightcurves/`

## Sample

- **Pool.** The TIC v8.2 pool came from 8 fields of radius 0.2 deg (`configs/selection.toml`): 2117 stars with 10 <= Tmag <= 16, object type STAR, no artifact, duplicate or split disposition. It was shuffled with a fixed seed and tested bin by bin until 20 stars per Tmag bin passed.
- **Tested:** 106 stars.
- **Passed the FFI-only test:** 102. The 4 that failed had TESS 2-min data in Sectors 61-69 or 44-46.
- **Multi-year baseline** (sector midpoints at least 365.25 d apart): 100. Two FFI-only stars failed, with 235 d each (Sectors 44-46 only).
- **Selected:** 100, 20 per bin. Baselines span 734 to 2908 d (median 2309 d).
- **Cross-match:** none of the 100 is a Hawthorn et al. (2024) candidate, an ExoFOP TOI host or a CTOI host (tables retrieved 2026-11-02T20:44Z).
- **Gaia DR3 matches:** 100 of 100; 5 stars had two DR3 candidates. The ESA archive was returning HTTP 503 at the time, so matching used ARI. The archives give identical results: `docs/reports/p1b-gaia-archives.md`.

Novelty axes (ADR 0001); every selected star is on at least one:

| Tmag bin | faint | K/M dwarf | baseline not used by Hawthorn | outside prior samples |
|---|---|---|---|---|
| [10, 12) | 0 | 1 | 20 | 19 |
| [12, 13.5) | 0 | 1 | 20 | 20 |
| [13.5, 14.5) | 20 | 5 | 20 | 20 |
| [14.5, 15.5) | 20 | 6 | 20 | 20 |
| [15.5, 16] | 20 | 7 | 20 | 20 |
| all | 60 | 20 | 100 | 99 |

The "baseline not used by Hawthorn" axis is true for every star, so as defined it does not discriminate (see Recommendation, point 4).

## Coverage per product and Tmag bin

Fraction of selected stars with at least one light curve. In brackets: median sectors per star over all 20 stars / over stars that have any.

| Product | [10, 12) | [12, 13.5) | [13.5, 14.5) | [14.5, 15.5) | [15.5, 16] |
|---|---|---|---|---|---|
| QLP | 1.00 (4 / 4) | 1.00 (7 / 7) | 0.00 | 0.00 | 0.00 |
| TESS-SPOC | 0.70 (2 / 3) | 0.05 (0 / 2) | 0.00 | 0.00 | 0.00 |
| TGLC, MAST API (Sectors 1-11) | 0.35 (0 / 1) | 0.40 (0 / 1) | 0.35 (0 / 1) | 0.60 (1 / 1) | 0.50 (0.5 / 1) |
| TGLC incl. target lists (Sectors 1-55) | 0.95 (2 / 2) | 0.75 (2 / 2) | 0.70 (2 / 2) | 0.80 (2 / 2) | 0.80 (2 / 2) |

Fraction of stars with a **cross-year pair**: two light-curve sectors of the product at least 365.25 d apart, the minimum for a cross-year duo-transit.

| Product | [10, 12) | [12, 13.5) | [13.5, 14.5) | [14.5, 15.5) | [15.5, 16] |
|---|---|---|---|---|---|
| QLP | 0.80 | 0.85 | 0.00 | 0.00 | 0.00 |
| TESS-SPOC | 0.25 | 0.00 | 0.00 | 0.00 | 0.00 |
| TGLC, MAST API | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 |
| TGLC incl. target lists | 0.40 | 0.40 | 0.40 | 0.70 | 0.50 |

Per-sector fractions, relative to the stars whose FFIs covered each sector according to TESScut, are in `coverage_by_sector.parquet`.

## Findings behind the numbers

1. **QLP and TESS-SPOC stop at Tmag 13.5 by design.** The QLP readme states a magnitude limit of TESS magnitude < 13.5. TESS-SPOC selects stars with Tmag <= 13.5, plus bright-H and nearby stars (TESS-SPOC readme). Neither covers the faint axis.
2. **TGLC Sectors 12-55 are invisible to the MAST API.** The TGLC page says: "The TGLC light curves for Sectors 12-55 are not yet available via the MAST Portal, API, or astroquery, but can be accessed for bulk download via the provided curl script."
   - Coverage beyond Sector 11 was therefore measured against the official per-sector target lists (0.1 to 1.2 GB each), by binary search with HTTP range requests (`golge.data.tglc_lists`).
   - The lists are sorted by Gaia DR3 ID as text, not as a number. The search uses that order and checks it before and during every search.
   - Spot checks found known list members and rejected non-members in Sectors 12, 14 and 17.
3. **No TGLC beyond Sector 55.** TGLC HLSP target lists exist for Sectors 1-55 only, and no pilot star has TGLC data after Sector 49. Faint stars therefore have no HLSP light curves at all from Cycles 5-8. Those are the baselines ADR 0001 names as the project's contribution.
4. **Some sectors list none of our stars.** No pilot star is in the TGLC lists for Sectors 12-16, 24-27, 29, 32, 35, 37-38, 40-41 and 52-55. Other sectors list all or nearly all (for example 36 lists 37 of 37 and 44 lists 12 of 12). The method returned true positives in the spot checks, but these negatives have not been confirmed independently. If they are real, they mean TGLC skipped those camera-sector combinations; this is not established.
5. **TGLC uncertainties are missing for most API-visible files.** In 40 of 47 cached TGLC files (every file from Sectors 5, 6 and 9) all four error keywords (`PSF_ERR`, `APER_ERR`, `CPSF_ERR`, `CAPE_ERR`) are NaN. The reader keeps the uncertainty NaN, with a note on the segment; it does not invent one.
6. **QLP timing notices.** 14 fetched QLP segments fall in Sectors 74-79 or 99-104, which have barycentric timing notices on the QLP page. They carry a note. 30 QLP segments are from Sector 94 or later and are labelled with TGLC photometry.

## Fetch and normalise timing

100 stars, 357 segments (QLP 265, TESS-SPOC 46, TGLC 46), 2,628,285 cadences, no read failures. 31 stars have no API-visible light curve from any product.

- **First run (downloads):** fetch per star median 8.9 s, mean 12.9 s, max 135.9 s, total 1285 s. Normalise per star median 0.04 s, max 1.06 s.
- **Final run (files cached; MAST product queries only):** fetch per star median 7.3 s, max 18.5 s. Normalise median 0.04 s, max 1.60 s.

Per-star wall time is dominated by MAST queries, not by reading or normalising. At 50k stars, sequential product queries alone would take about 4 days. That is the main argument for a parallel fetch and for bulk access at campaign scale.

## Note for campaign scale: AWS Open Data (evaluated, not used)

- The AWS Open Data registry entry `mast-tess-spoc` documents unsigned, credential-free access (`aws s3 ls --no-sign-request`) to `stpubdata/mast/hlsp/tess-spoc`.
- astroquery's `Observations.list_cloud_datasets()` lists `mast/hlsp/qlp` and `mast/hlsp/tglc` as well.
- The STScI cloud-data-access notebook confirms anonymous `s3fs` access.
- MAST states that AWS copies lag MAST by about a month (TESS updated monthly).
- Using it would add `boto3`/`botocore`.

For a 100-star pilot, MAST alone was sufficient. Whether the AWS copy includes the TGLC Sectors 12-55 files that the MAST API does not index was not checked; that is the question that would make AWS worth adding.

## Recommendation on the Tmag 13.5-16 axis

**With TGLC HLSPs alone, the faint axis is viable only for Year 1-4 baselines, and only for about half of faint stars.**

- 32 of 60 faint pilot stars (53%) have a cross-year TGLC pair. Every such pair depends on Sectors 12-55, which can only be found through the target lists and downloaded through the bulk scripts, not through the MAST API.
- No faint star has an HLSP light curve after Sector 55.
- Most API-visible TGLC files lack flux uncertainties.

What this means:

1. The faint axis cannot deliver the Cycle 5-8 baselines that ADR 0001 counts as new ground. That requires photometry we produce ourselves from TESScut cutouts. This is the decision ADR 0001 schedules after Phase 3; this report is its input.
2. If the faint axis is to be used with TGLC before then, Phase 2 needs a bulk-download path for TGLC Sectors 12-55 (the official curl scripts) and a decision on the missing uncertainties.
3. One estimator for the missing uncertainties has a citation: the point-to-point scatter, 1.48/sqrt(2) times the median absolute difference between adjacent fluxes. Han & Brandt (2023) use it as their precision metric, and Petitpas et al. (2026) cite it. It would be labelled as estimated in `flux_err_source`. This needs your approval; it is not applied.
4. The "baseline not used by Hawthorn" axis should be tightened to "a cross-year pair of sectors *with light curves* that are not both in Hawthorn's sectors". As defined now it is satisfied by observability alone and tagged all 100 stars.
5. The Hawthorn sector set should be corrected in ADR 0001. The paper's text says Sectors 27-38, but its tables contain events in Sectors 39 and 42. `configs/selection.toml` already uses the union.

## Addendum, 2026-11-03: decisions applied

**Uncertainties.** Non-finite product uncertainties are now estimated from the segment's point-to-point scatter, `1.4826 / sqrt(2) * median(|D|)` (Han & Brandt 2023, Section V, Eq. 5; `configs/products.toml`, `[uncertainty]`). Every cadence records `flux_err_method`. In the regenerated pilot light curves:

| Product | product | p2p_mad | unavailable |
|---|---|---|---|
| QLP | 2,261,078 | 10,772 | 0 |
| TESS-SPOC | 249,617 | 53,198 | 0 |
| TGLC | 8,530 | 45,090 | 0 |

The estimate replaces NaN wherever it occurs. For TGLC that is whole segments: 39 of 46, all from Sectors 5, 6 and 9. For QLP and TESS-SPOC it is individual cadences that the product leaves without an uncertainty.

**Novelty axis 3 tightened.** A star now needs light curves, not just FFI coverage, in both sectors of a pair at least 365.25 d apart, with at least one of the two sectors outside the sectors Hawthorn et al. used (1-13, 27-39, 42; ADR 0001). The axis is computed by `golge novelty` after `golge tglc-lists`. Pilot counts:

| Tmag bin | faint | K/M dwarf | new baseline | outside prior samples |
|---|---|---|---|---|
| [10, 12) | 0 | 1 | 16 | 19 |
| [12, 13.5) | 0 | 1 | 17 | 20 |
| [13.5, 14.5) | 20 | 5 | 1 | 20 |
| [14.5, 15.5) | 20 | 6 | 2 | 20 |
| [15.5, 16] | 20 | 7 | 0 | 20 |
| all | 60 | 20 | 36 (was 100) | 99 |

Every star is still on at least one axis. With HLSPs alone, faint stars almost never have a new baseline (3 of 60). ADR 0003 records the photometry strategy that follows from this.
