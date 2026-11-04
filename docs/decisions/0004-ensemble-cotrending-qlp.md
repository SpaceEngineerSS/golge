# 0004. Ensemble cotrending for QLP

- Status: Proposed (draft; not implemented)
- Date: 2026-11-03
- Author: Mehmet Gümüş

## Context

The Phase 2 false-alarm work (`docs/reports/p2-far.md`) found that most false single events on the pilot come from QLP, and that their source is a signal shared by stars on the same CCD and sector.

- **The shared signal is widespread.** The 6 h-binned residuals of QLP stars on the same CCD and sector correlate with each other.
  - 31 of the 33 pilot QLP stars share a CCD and sector with another pilot star.
  - The median per-sector maximum rank correlation is 0.41; about 0.1 is expected from noise over about 100 bins.
  - 19 of the 31 stars carry the cross-star flag (`golge star-flags`, `configs/search.toml [cross_star]`).
- **The south ecliptic pole shows it most clearly.** Five QLP stars there, within 0.26° on camera 4, CCD 2, gave 77-79% of the remaining QLP false events after cleaning, and had per-sector noise of 0.4-1.1% at Tmag 12.5-13.4.
- **The pipeline reads QLP `SAP_FLUX`, which QLP does not detrend** (`configs/products.toml`).
- **SPOC's cotrending basis vectors do not remove the signal.** The test is in `scripts/p2_cbv_test.py`.
  - Used: TESS-SPOC FFI CBVs for Sectors 61-69, and SPOC 2-min CBVs for Sectors 87-96, where FFI CBVs do not exist.
  - Fitting 8 single-scale vectors lowered beta somewhat but left the robust scatter and the cross-star correlation unchanged (median |r| 0.23 before and after).
  - The signal is therefore specific to QLP's photometry, most likely its background estimate, and not to the SPOC systematics.
- **The basis must come from the QLP light curves themselves.** No external basis describes this signal.

## Proposal

### Method

Build a cotrending basis per sector, camera and CCD from QLP light curves on that CCD. Fit it to each star's `SAP_FLUX` before the biweight detrending.

Two candidates, to be compared on the tests below:

1. **SysRem.** Tamuz, Mazeh & Zucker (2005, MNRAS 356, 1466-1470, doi:10.1111/j.1365-2966.2004.08585.x; verified on Crossref 2026-11-03). It finds the effects shared by many light curves iteratively, with per-point weights from the uncertainties. It handles missing points naturally, and QLP light curves have different gaps after masking.
2. **PCA (SVD) cotrending.** This is the approach of the Kepler and TESS PDC basis vectors (Smith et al. 2012, PASP 124, 1000-1014, doi:10.1086/667697; verified on Crossref 2026-11-03), applied to QLP stars instead of SPOC targets.
   - The light curves are put on a common cadence grid, and gaps are filled only for building the basis.
   - A star is fitted only on its own unmasked cadences.

Common rules:

- **Candidate events and edges are masked from both the basis and the fit:**
  - every recorded single event at or above `record_snr`, over `width_factor` times its duration (`configs/detrend.toml [masked]`);
  - orbit edges, as in `[masks]`;
  - vetoed times (`[veto]`);
  - the outlier cut.
- **No star is fitted with a basis that contains it.** The basis for star i is built from the other stars on the CCD (leave-one-out), so a transit on star i cannot enter its own basis.
- **The number of components is set by a stopping rule fixed before the tests.** The proposal is to add components until the fractional reduction in the median cross-star correlation is below a configured value. The maximum count is configured.
- **Which stars build the basis.** Campaign QLP stars alone may be too few (see below). QLP publishes light curves for all stars to T = 13.5 (ADR 0003), so the basis can also use non-campaign QLP stars on the same CCD and sector, chosen by brightness and low intrinsic variability. This costs downloads but does not change which stars are searched.

### Minimum number of stars per CCD-sector

There is no verified published minimum for this setting, so the minimum is to be measured, not assumed.

Argument for why the pilot cannot set it:

- The pilot has a median of 5 QLP stars per CCD-sector, at most 14. Its distribution over 55 CCD-sectors: 20 with 1 star, 4 with 2, 17 with 5, 3 with 7, 4 with 9, 1 with 13, 6 with 14.
- A basis vector estimated from N stars carries the stars' own noise and astrophysical signals with weight of order 1/N. With N around 5, one variable star or one transit can dominate a component. Leave-one-out protects the fitted star but not the others.

Measurement design, at the start of Phase 3:

1. Choose about 10 CCD-sectors with many QLP stars, including the south-pole CCD (camera 4, CCD 2, Sectors 61-69 and 87-96) and fields elsewhere.
2. Build the reference basis from all available stars, for example 300.
3. For each N in {5, 10, 20, 40, 80, 160}, build the basis from 50 random subsets of N stars.
4. Measure:
   - the principal angles between the subset basis and the reference basis;
   - the cross-star correlation and beta of held-out stars after correction;
   - the depth retention below.
5. The minimum N is the smallest value at which the median retention and the median held-out cross-star correlation are within configured tolerances of the reference.
6. CCD-sectors with fewer stars than the minimum are not cotrended. They keep the current pipeline and carry a flag.

### Depth-retention test

This is the same design as the Phase 2 window benchmark (`golge detrend --benchmark --passes`, `configs/detrend.toml [benchmark]`), with cotrending added in front:

- Labelled-synthetic transits of 0.5% depth are injected into the SAP flux of real QLP stars, at durations 2-60 h.
- The injection goes in before the basis is built, so a transit can enter the basis through the stars that build it as well as through the fit.
- The same segments, the same random seed and the same per-product k, floor and cap are used.
- Three arms, each through both the search pass and the masked pass:
  - (a) no cotrending, which reproduces Phase 2;
  - (b) cotrending with the transit masked from the fit;
  - (c) cotrending with the transit unmasked, which is the search pass.
- Retained depth is reported per duration.
- **Acceptance:** search-pass retention of arm (c) may not fall more than a configured amount below arm (a) at any duration up to the longest pilot T14_max. For reference, the Phase 2 SPOC-CBV test lost at most about 0.07 at 30-40 h.

### Recalibration after cotrending

Cotrending changes the noise, so every quantity calibrated on the Phase 2 pipeline is recalibrated, in this order:

1. Window benchmark (k per product), since cotrending removes slow trends and could change the best k.
2. Pass benchmark (search and masked retention).
3. Time-clustering veto: N recalibrated at the adopted 0.5 d bins. The bin rule is rerun only if the event population changes markedly.
4. Cross-star flag, as a check that the shared signal is gone. The target is a median per-sector rank correlation within noise.
5. FAR with the same realizations, families and star-equivalents as Phase 2, and thresholds per product and for the periodic search from the same rule (`[far]`).
6. Duo FAR at the new thresholds.

The Phase 2 FAR and thresholds stay recorded as the baseline. ADR 0004 is accepted only if, on the same pilot, it meets both conditions:
- lower QLP false-alarm rates at fixed threshold, outside the bootstrap interval of the baseline;
- no loss of depth retention beyond the acceptance limit.

### Place in the phase order

At the start of Phase 3, before the validation gate, because the gate must run on the final pipeline. Order within Phase 3:

1. Implementation and the minimum-N measurement.
2. The retention test.
3. Recalibration.
4. Then the Phase 3 injection-recovery gate.

The P3b TGLC re-extraction (ADR 0003 b) is the other fix for the south-pole field. Whichever of the two is adopted there must also run before the gate.

## Consequences

- Phase 3 starts with a pipeline change and a full recalibration. The Phase 2 numbers remain the comparison baseline.
- More QLP data are downloaded if non-campaign stars are needed for the basis.
- CCD-sectors with too few stars stay uncotrended and flagged, so false-alarm rates may differ between fields. The rates are reported per product, and per flag where the numbers allow.

## Stage 1 execution order (2026-11-04)

Stage 1 runs in two parts per CCD-sector, cheapest decisive criterion first:

1. Components, method choice and the retention test, for every CCD-sector. Then the pooled retention rule (`configs/cotrend.toml [acceptance]`) is applied (`golge cotrend-stage1-report --retention-only`). If it fails, ADR 0004 fails and the Phase 3 chain stops there.
2. Only if retention passes: the minimum-N subsampling for every CCD-sector, and then the full stage 1 report (minimum-stars rule and stage 2 choices).

Rationale: timed on CCD-sector 59-4-2 (200 s cadence, 300 stars, single thread), the components and method choice take about 2 min and the retention test about 1 min, while the subsampling takes 9 min with PCA and 50 min with SysRem. A retention failure decides the outcome on its own, so the subsampling would not change it.

What did not change: every acceptance rule and threshold (`[study]`, `[acceptance]`, `[stage2]`). Each part uses the same seeded generators as the single-pass study, so its numbers are identical to those of the single-pass study (`tests/unit/test_cotrend.py::test_study_parts_match_the_full_study`). The four CCD-sectors completed by the single-pass study before the reordering (Sectors 1, 9, 17, 58) are kept as they are.
