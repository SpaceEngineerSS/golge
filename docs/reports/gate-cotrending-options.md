# Cotrending bases for the gate stars: options (for the operator's decision, 2026-11-15)

Not decided here. Assumes streaming (ADR 0006, branch `p3-streaming`). Raw files are downloaded per CCD-sector, reduced to compact arrays, used for the basis and retention test, then deleted, so peak raw disk stays under the 20 GB budget.

## Which CCD-sectors need a basis

Cotrending applies to QLP only, and a QLP sector is used only where TESS-SPOC has none (`[stitch] priority`). These counts come from the frozen v2 folds and the per-star MAST checks (`pool_checks.parquet`: TESScut CCD placements, product sectors).

| | Fold 0 (the first gate attempt) | All three folds |
|---|---|---|
| Stars | 394 (410 objects) | 1,077 (1,221 objects) |
| Stars using QLP in at least one sector | 169 | 465 |
| QLP star-sectors | 1,005 | 2,651 |
| CCD-sectors with at least 1 star | 364 (342 without a basis yet) | 699 (671 new) |
| CCD-sectors with at least 2 stars | 153 (142 new), covering 79 % of star-sectors | 383 (363 new), 88 % |
| CCD-sectors with at least 3 stars | 87 (77 new), covering 66 % | 227 (211 new), 76 % |

There is a median of 1 gate star per CCD-sector in fold 0, and 2 over all folds.

## Measured unit costs (2026-11-14/15 runs)

- **Download per CCD-sector:** 600 basis and 60 retention stars, plus the CCD checks from file headers, about 2,050 files.
  - Adoption run (48 CCD-sectors, 20,177 s): about 7 min each.
  - ADR 0005 confirm run (24 CCD-sectors with MAST outages, 14,159 s): about 10 min each.
- **Basis and retention test per CCD-sector, night mode:** about 67 s (adoption, 48 in 3,205 s) and 52 s (confirm, 24 in 1,258 s).
- **Disk per CCD-sector:**
  - raw transient about 1.2 GB (0.58 MB mean per QLP file, measured over 98,814 files);
  - compact copy of the basis and retention stars about 0.1–0.2 GB (s0005 c2 ccd1: 9.3 MB compact against 46.7 MB of FITS for 600 stars; later sectors have 200-s cadence and about 9× more rows);
  - basis about 0.4 MB.
- Keeping compact copies is optional. Without them, a rebuild needs the downloads again; the manifest lists them.

## Options for fold 0

| Option | New bases | Download | Compute | Disk kept (bases; compact if kept) | QLP star-sectors cotrended | Notes |
|---|---|---|---|---|---|---|
| **(a)** every needed CCD-sector | 342 | 40–57 h | about 6 h | 0.14 GB; +35–70 GB | 100 % (less any CCD-sector failing retention) | The gate tests the pipeline exactly as adopted. Network-bound, about 2–3 days of downloads. |
| **(b2)** CCD-sectors with at least 2 gate stars; the rest uncotrended and flagged | 142 | 17–24 h | about 2.5 h | 0.06 GB; +15–30 GB | 79 % | 21 % of QLP star-sectors are searched uncotrended, at thresholds calibrated with cotrending. Those must be reported apart. |
| **(b3)** CCD-sectors with at least 3 gate stars; the rest uncotrended and flagged | 77 | 9–13 h | about 1.5 h | 0.03 GB; +8–15 GB | 66 % | As (b2), with a third uncotrended. |
| **(c)** none | 0 | 0 | 0 | 0 | 0 % (22 existing bases cover 7 %) | The gate tests a pipeline that is not the adopted one for QLP. The QLP thresholds (single unpromoted, duo 14.2) were calibrated with cotrending. |

Each figure assumes one CCD-sector at a time with downloads at the measured AWS rate. Overlapping downloads with basis builds hides the compute; the download stays the bottleneck.

For later gate attempts (folds 1 and 2), the all-fold column applies minus fold 0's bases:
- (a) about 330 more bases;
- (b2) about 220 more.

Injection-recovery on the same stars needs no new CCD-sectors. On other stars it would.

## Campaign: whole CCD-sector sweeps

The campaign size per CCD-sector is not fixed yet (`configs/selection.toml` fixes the Tmag range 10–16, not a count). So these are unit costs:
- **One basis per CCD-sector:** TESS Sectors 1–104 × 16 CCDs is about 1,660 CCD-sectors. At 7–10 min download and about 1 min compute each, that is 220–310 h, about 9–13 days of continuous downloading. Kept disk is about 0.7 GB of bases. Compact copies would need 170–330 GB, so they cannot all be kept; they are evicted after the basis.
- **Searching campaign stars on a swept CCD-sector:** per 1,000 QLP star-sectors, about 0.2 h of downloads (4,600 files/h) and about 2 h of search at 4 workers (0.5 worker-min per star-sector, cotrending on, ADR 0005 c05). With streaming, disk is bounded by the budget, not by the campaign size.
- **Sharing:** a sweep pays the basis once per CCD-sector, whatever the number of campaign stars on it. Gate bases built under (a) or (b) are reused by the campaign when it reaches the same CCD-sectors (the same configuration and cap).
