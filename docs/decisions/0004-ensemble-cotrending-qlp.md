# 0004. Ensemble cotrending for QLP

- Status: Not accepted. Stage 1 minimum-stars criterion not met (2026-11-04); extended minimum-N study (B) ended in pre-registered outcome 3 (2026-11-05); fallback is P3b TGLC re-extraction (ADR 0003 b)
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

What did not change: every acceptance rule and threshold (`[study]`, `[acceptance]`, `[stage2]`). Each part uses the same seeded generators as the single-pass study, so its numbers are identical to those of the single-pass study (`tests/unit/test_cotrend.py::test_study_parts_match_the_full_study`). The CCD-sectors completed by the single-pass study before the reordering are kept as they are: six, not the four first reported, because Sectors 56 and 57 finished before that run was stopped (Sectors 1, 9, 17, 56, 57, 58).

## Stage 1 results (2026-11-04)

ADR 0004 is **not accepted**. The stage 1 minimum-stars criterion failed; the chain stopped at `s01_stage1_report` with exit 3 before stage 2, and `[apply] enabled` stays false. No rule or threshold was changed before or after reading the results.

Study: 29 CCD-sectors, each with 240 stars building the reference basis and 60 held out (`[study]`). Report: `<data>/campaigns/cotrend/stage1_report.json`.

| Criterion (`configs/cotrend.toml [acceptance]`, fixed before any result) | Result | Verdict |
|---|---|---|
| Pooled retention: unmasked-arm loss at most 0.05 at every duration | largest loss 0.028 (40 h); 27 CCD-sectors with retention rows | met |
| Minimum stars measured in at least 0.8 of the CCD-sectors | 13 of 29 (0.45) | **not met** |
| QLP FAR at SNR 20 below the P2 lower bound 1.34 | not run | not evaluated |

Pooled retention (medians over CCD-sectors and held-out stars, about 505-533 injections per duration):

| Duration | No cotrending | Unmasked (search pass) | Loss | Transit masked |
|---|---|---|---|---|
| 2 h | 0.914 | 0.913 | 0.001 | 1.000 |
| 6 h | 0.908 | 0.903 | 0.006 | 1.000 |
| 12 h | 0.862 | 0.849 | 0.012 | 1.000 |
| 24 h | 0.710 | 0.693 | 0.017 | 1.000 |
| 40 h | 0.505 | 0.477 | 0.028 | 1.000 |

The stage 2 choices that the rules would have produced, not used because stage 1 failed: SysRem (17 votes against 12 for PCA), k = 9, 200 stars per CCD-sector (1.25 times the largest measured minimum, 160).

**Why the minimum is missing: the ladder ceiling.** In all 16 CCD-sectors without a measured minimum, the median over 50 draws at the largest ladder size (N = 160) is still outside tolerance of the 240-star reference. The failing metric is the held-out beta (tolerance 5 % relative); the held-out cross-correlation is within its tolerance (0.02 absolute) at N = 160 almost everywhere. Examples: 56-4-2, reference beta 1.73 against 1.82 at N = 160 (limit 1.82); 58-4-2, 1.94 against 2.09; 59-4-2, 1.93 against 2.09. The basis keeps improving between 160 and 240 stars, so in these CCD-sectors the minimum lies above 160. It is a censored value, not an unmeasurable one. With the top of the ladder at two thirds of the reference size, the design could not resolve a minimum above 160. The measured minima are 160 in 11 CCD-sectors and 80 in two (9-2-2, 62-2-2).

**Residual correlated noise with the full basis.** With the full 240-star reference basis, the held-out stars still show:
- beta: median 1.97 (range 1.31-3.46);
- median rank cross-correlation: 0.107 (range 0.073-0.190).

At k = 0 (no correction) the cross-correlation is 0.32 (range 0.20-0.57) on the same held-out split, and at the chosen k it is 0.10. Cotrending reduces the shared signal by about a factor of three but does not remove it, and red noise remains. Whether the remaining shared signal still drives QLP false alarms is the FAR question, which stage 1 does not answer.

**Per CCD-sector retention, separate from the pooled verdict.** The acceptance rule is pooled (`retention_pooled`), and the pooled verdict above is a pass. Six CCD-sectors exceed 0.05 on their own maximum loss over durations (20 held-out stars each, so these are noisy):

| CCD-sector | Max loss |
|---|---|
| 1-1-2 | 0.135 |
| 66-4-2 | 0.099 |
| 56-4-2 | 0.068 |
| 65-4-2 | 0.058 |
| 88-4-2 | 0.056 |
| 67-4-2 | 0.052 |

Two 30-min-cadence CCD-sectors (9-2-2, 17-2-4) give no retention rows (too few cadences per segment).

Next (operator decision, 2026-11-04): a diagnostic FAR with bases built by the stage 2 rules (SysRem, k = 9, 200 stars). It is labelled diagnostic, is not an acceptance decision and sets no threshold. Then a choice between P3b TGLC re-extraction (ADR 0003 b) and a re-registered, extended minimum-N study.

## Diagnostic false-alarm rates (2026-11-04) — DIAGNOSTIC

**DIAGNOSTIC ONLY.** These numbers are not an acceptance decision and set no threshold. They use bases built by the stage 2 rules although stage 1 failed: SysRem, k = 9, 200 stars per CCD-sector, for all 48 pilot QLP CCD-sectors (none without a basis). Chain `scripts/p3_diag_chain.sh` at `43d7104`; report `<data>/campaigns/cotrend/diagnostic/diagnostic_far_report.json` (`scripts/p3_diag_far.py`).

Three arms, each running the same null families, realizations and seeds on the 33 pilot QLP stars:
- **P2:** the Phase 2 baseline (Phase 2 code);
- **off:** current code with cotrending off, the control for code changes since Phase 2;
- **on:** current code with the diagnostic bases.

**The control arm equals P2 at every reported threshold.**
- Single events: every QLP event file of the off arm is identical to P2 on all shared columns. The only difference is the new `t0_err_days` column.
- Duo pairs: the QLP-QLP pair counts at SNR 12, 20 and 40 are identical (inverted 5393, 1181 and 92; shuffled 1766, 314 and 119). The current code records fewer pairs overall (8,416 duo rows against 38,488), but every pair it drops is below SNR 12.
- So the reductions below come from cotrending, not from code changes.

Rates are QLP false events per star (33 stars). Intervals are star-bootstrap 95 %. Each rate is the adopted one, the larger of the two families.

| | SNR | P2 | Off (control) | On |
|---|---|---|---|---|
| Single | 12 | 5.02 (2.48-8.14) | 5.02 (2.48-8.14) | 0.516 (0.116-1.06) |
| Single | 20 | 3.12 (1.34-5.36) | 3.12 (1.34-5.36) | 0.172 (0.004-0.43) |
| Single | 40 | 1.77 (0.55-3.43) | 1.77 (0.55-3.43) | 0.076 (0-0.23) |
| QLP-QLP duo | 12 | 1.31 (0.23-2.73) | 1.31 (0.23-2.73) | 0.012 (0-0.036) |
| QLP-QLP duo | 20 | 0.286 (0.013-0.63) | 0.286 (0.013-0.63) | 0 (no event) |
| QLP-QLP duo | 40 | 0.029 (0-0.086) | 0.029 (0-0.086) | 0 (no event) |

A count of zero is not a rate of zero: with 33 stars the bootstrap gives no upper bound, and the Poisson upper bound (0.0009) ignores clustering by star.

**Cross-star flag** (`[cross_star]`, the threshold calibrated without cotrending):
- stars flagged: 19 of 31 off (as in P2), against 2 of 31 on;
- median over 208 star-sectors of each star-sector's largest |r| with a partner: 0.408 off, 0.263 on.

**Concentration.** With cotrending on, the remaining single events at high SNR come from one star-sector:
- TIC 31604227 in Sector 93 (CCD-sector 93-4-2) gives all of them at SNR >= 40 (313 inverted, 247 shuffled);
- it also gives 467 of the 709 inverted events at SNR >= 20.

The 49 QLP-QLP duo pairs at SNR 12 come from TIC 31604223 and TIC 31604227. TIC 31604227 Sector 93 is inspected by hand before any acceptance (see the B section below).

**By stage 1 class of the CCD-sector.** Each QLP star-sector takes the class of its CCD-sector: minimum N measured (61 star-sectors, 25 stars), ladder ceiling (65, 13) or not studied in stage 1 (98, 28). Single events are counted per star-sector and realization by their sector. A duo pair takes the class of the worst of its star's QLP sectors (ceiling, then measured).

| | SNR | Measured: P2 | Measured: on | Ceiling: P2 | Ceiling: on | Not studied: P2 | Not studied: on |
|---|---|---|---|---|---|---|---|
| Single | 12 | 1.20 (0.46-1.77) | 0.167 (0-0.35) | 0.953 (0.43-1.40) | 0.058 (0.017-0.12) | 0.437 (0.26-0.66) | 0.031 (0.001-0.068) |
| Single | 20 | 0.889 (0.29-1.41) | 0.063 (0-0.19) | 0.468 (0.27-0.66) | 0.003 (0-0.010) | 0.187 (0.08-0.33) | 0.018 (0-0.048) |
| Single | 40 | 0.547 (0.05-1.02) | 0.041 (0-0.13) | 0.283 (0.14-0.40) | 0 | 0.073 (0.006-0.18) | 0 |
| Duo | 12 | 0.114 (0-0.34) | 0 | 3.20 (0.59-6.58) | 0.030 (0-0.091) | 0 | 0 |
| Duo | 20 | 0 | 0 | 0.727 (0.04-1.50) | 0 | 0 | 0 |

Off equals P2 in every cell. With cotrending on, the CCD-sectors at the ladder ceiling are not worse than those with a measured minimum. The measured class is the worse one at SNR 20 and 40, and only because of TIC 31604227 Sector 93 (CCD-sector 93-4-2, minimum 160). In this sample, whether the minimum was measured shows no effect on the false-alarm rate.

## Extended minimum-N study (B), pre-registered (2026-11-04)

Operator decision (2026-11-04): B, with the criterion unchanged. It was recorded and committed before any B result existed.

**Design.**
- **Ratio:** the ladder is extended while keeping stage 1's ratio between the largest rung and the reference. In stage 1 the top rung, 160, was two thirds of the 240 build stars. Extending to 320 with only 400 stars would compare N = 320 with a 340-star reference (94 %), which would pass almost by construction.
- **CCD-sectors:** the same 29 as stage 1 (`stage1_report.json`).
- **Stars:** up to 540 per CCD-sector (`[stage1b] cap_per_ccd_sector`): the 300 stage 1 stars plus extra stars from the same field cones.
  - Campaign stars are still excluded.
  - Each field's thinned candidates grow to `[stage1b] candidates_per_field`. Thinning uses the same seed, so it is a superset of stage 1's.
  - The CCD of each new candidate comes from its QLP light-curve header, which agreed with TESScut on all 9,056 stage 1 files.
  - The extra stars are drawn at random (seed `[stage1b] seed`) from those confirmed on the CCD-sector and not already in it.
- **Split:** 60 held-out stars, as in `[study]`. The held-out set is drawn afresh from the larger sample, so it is not stage 1's.
- **Ladder:** N in {5, 10, 20, 40, 80, 160, 240, 320}, 50 draws each.
  - A rung is used only when N is at most `max_rung_fraction` (2/3) of the build stars. With 540 stars (480 build), all rungs are used. With fewer stars, only the rungs that fit are used.
  - The reference is the basis from all build stars, as in stage 1.
- **Unchanged from stage 1:** method and k by the stage 1 rules on the B sample; the retention test (20 held-out stars, same durations and depth, pooled); and every tolerance and rule:
  - correlation within 0.02 absolute;
  - beta within 5 % relative;
  - minimum measured in at least 0.8 of the studied CCD-sectors;
  - pooled retention loss at most 0.05.
- **Outputs:** `<data>/campaigns/cotrend/stage1b/`. Stage 1 outputs are not touched.

**What happens after B**, fixed now:

1. **B passes all stage 1 criteria.** ADR 0004 is accepted normally:
   - stage 2 bases by the `[stage2]` rules;
   - the false-alarm acceptance comparison of `[acceptance]`.
2. **B fails only because the beta criterion does not converge, and retention passes.** This outcome applies when all of the following hold:
   - the minimum-stars criterion is not met;
   - the pooled retention criterion is met;
   - every studied CCD-sector without a measured minimum meets the correlation tolerance at its largest rung;
   - in every such CCD-sector beta is flat in N: the median held-out beta at its largest rung differs from that at N = 80 by at most `beta_tolerance` (5 %) of the N = 80 value.

   Cotrending is then adopted with a fixed basis size:
   - the basis uses the CCD-sector's available stars up to 320, and needs at least 200;
   - CCD-sectors with fewer than 200 stars are not cotrended and carry a flag;
   - method and k follow the stage 1 rules applied to the B results.

   This is recorded explicitly as a **post-hoc decision**, justified by the diagnostic false-alarm rates above. Its blind test is the validation gate on the held-out fold.
3. **B fails on anything else** (retention; the correlation tolerance; or beta that still changes with N): stop and report. P3b TGLC re-extraction (ADR 0003 b) becomes the fallback.

**Before any acceptance**, under outcome 1 or 2, TIC 31604227 Sector 93 is inspected by hand:
- the light curve before and after cotrending;
- its null events;
- what drives them (scattered light, a neighbour, a basis artefact, or stellar).

If it is a data defect that a general rule would catch, the rule is proposed and not applied without the operator's decision.

### Pre-acceptance check: TIC 31604227 Sector 93 (inspected 2026-11-04)

**Finding: scattered light, not a basis artefact and not stellar.** Inspected by hand on QLP Sector 93, camera 4 CCD 2 (`hlsp_qlp_tess_ffi_s0093-0000000031604227_tess_v01_llc.fits`, Tmag 13.3). The figure (flux before and after cotrending, `SAP_BKG`, centroids, null events) was made in a scratch session and is not kept in the repository.

- **Background excursions:**
  - `SAP_BKG` is about 0-100 for most of the sector (median -23, MAD 89).
  - It climbs to 10^4-10^5 in four windows: the start and end of both orbits (about BTJD 3829.9-3831.0, 3841.0-3842.2, 3843.4-3844.2 and 3854.5-3856.0).
  - In the same windows the centroid moves by 0.3-0.6 px and the raw `SAP_FLUX` rises by up to about 60 %.
- **Null events:** every null event at SNR >= 20 of both families and both arms falls in these windows. Of the cotrended inverted ones, 99.6 % lie on cadences in the top 10 % of the background.
- **Not a basis artefact:** the same windows give events without cotrending (P2 and the control arm). Cotrending halves the scatter (std 0.045 to 0.022) but cannot model a star-specific background error of this size.
- **Not stellar:** the excursions follow the background ramps and centroid shifts at both orbits.
- **Neighbour:** neighbours were not queried, so a neighbour raising the background error cannot be excluded. The flux follows the background in time, not a constant contamination level.

**Defect found on the way: mid-sector orbit boundaries are not trimmed in most QLP sectors.**
- `[masks] edge_trim_hours` finds orbits from time gaps longer than 0.5 d, computed on all cadences.
- QLP keeps cadences, flagged ones included, continuous across the orbit boundary. The `ORBITID` column changes there with a 200 s step.
- So in 216 of 267 pilot QLP star-sectors the mid-sector boundary is never trimmed.
- A 6 h trim would not cover these ramps of about 1 d anyway.

**Rules adopted for the P3.0d recalibration** (operator decision, 2026-11-04). Not applied before P3.0d; both go into the single recalibration, so the gate runs on the final pipeline.

1. **Orbit boundaries from the product's own orbit identifier** (QLP `ORBITID`) where the product has one, with the time-gap rule as the fallback. This is a bug fix.
2. **Background-ramp mask** for every product with a per-cadence background column. Per segment, a cadence is masked when its background exceeds the segment median by more than k robust standard deviations (1.4826 x MAD). The rule is relative per segment, because the QLP sectors from Sector 94 on use TGLC photometry with a background level near 16,000.

   **k is pre-registered in `configs/detrend.toml`** before the recalibration runs. It is the largest k in {10, 30, 100} that meets both conditions:
   - (a) it masks at least 95 % of the pilot null events at SNR >= 20 that fall in background excursions;
   - (b) it removes at most 1 % of pilot cadences at the median and at most 20 % at the 90th percentile, per product.

   The injection retention test then has to confirm that the mask does not cost long-duration transits.

Evidence: a provisional table on QLP only. Cadences are those with quality bits 23231 clear, from the raw files; this is not the final calibration.

| k | Sector 93 events covered (cotrended inverted, SNR >= 20) | Sector 93 good cadences removed | Pilot QLP star-sectors: removed, median (90th percentile) | QLP from Sector 94: median |
|---|---|---|---|---|
| 10 | 100 % | 20.4 % | 9.3 % (21.5 %) | 10.6 % |
| 30 | 100 % | 18.4 % | 0.4 % (16.5 %) | 9.0 % |
| 100 | 94.2 % | 14.5 % | 0.0 % (11.0 %) | 6.4 % |

**Implementation and outcome (2026-11-05, branch `p3-masks`; merged into main after the B chain ends, before P3.0d).**

*Product columns.*
- Background: QLP `SAP_BKG`, TESS-SPOC `SAP_BKG` and TGLC `background`. Only TESS-SPOC defines it, in its file header ("aperture phot. background flux", e-/s). The MAST HLSP pages and READMEs of all three define no columns, and the QLP data product description PDF could not be read. The QLP and TGLC meanings are tagged UNVERIFIED in `configs/products.toml`; the rule uses each only relative to its own segment.
- Orbit identifier: only QLP has one (`ORBITID`).
- Re-ingest: the pilot tables were rebuilt from the cache with both columns (`golge reingest`, sha256 checked). All 119 stars are identical to the fetched tables on every existing column.

*Orbit boundaries* (operator decision, 2026-11-05). A new orbit starts at a change of `ORBITID`, at a gap longer than 0.5 d, or at a change of sector, so the fix only adds boundaries. The same definition is used for the edge trim, the null shuffle blocks and the orbit-shift variant.
- 188 of 224 pilot QLP star-sectors gain a trimmed boundary.
- TESS-SPOC (43) and TGLC (111) are unchanged.
- 63 QLP star-sectors keep their trims around gaps inside one `ORBITID` orbit.

*Background-ramp mask: not adopted.* The pre-registered rule selected no k.
- Inverted-family null events at SNR >= 20: 2,897 of 15,389 lie in background excursions (2,883 QLP, 14 TGLC).
- At the operator's decision, the rule was applied a second time with a 6 h margin around each excursion. The margin was pre-registered (commit `4d093fa`) before that second computation.

| k | Margin | Events masked (a) | QLP removed, median / 90th percentile | TESS-SPOC | TGLC | (a) | (b) |
|---|---|---|---|---|---|---|---|
| 10 | none | 100 % | 11.2 % / 20.6 % | 0.2 % / 13.3 % | 0 % / 9.6 % | met | not met |
| 30 | none | 85.5 % | 0.9 % / 15.7 % | 0 % / 5.3 % | 0 % / 0 % | not met | met |
| 100 | none | 63.9 % | 0 % / 9.6 % | 0 % / 0.6 % | 0 % / 0 % | not met | met |
| 10 | 6 h | 100 % | 13.9 % / 24.5 % | 2.3 % / 15.5 % | 6.9 % / 15.8 % | met | not met |
| 30 | 6 h | 94.3 % | 3.6 % / 18.8 % | 0.4 % / 8.9 % | 1.9 % / 14.0 % | not met | not met |
| 100 | 6 h | 80.2 % | 0 % / 13.5 % | 0 % / 2.2 % | 0 % / 4.5 % | not met | met |

As decided beforehand for this case, the mask stays off (`[masks] background_mask = false`), and the code stays in place. P3.0d runs with the orbit fix and cotrending. The injection retention check of the mask is therefore not run.

## Extended minimum-N study (B): results (2026-11-05)

**Pre-registered outcome 3. ADR 0004 is not accepted.** The chain `scripts/p3_stage1b_chain.sh` (repo `11f51b9`) ran from 2026-11-04 20:42Z to 2026-11-05 06:21Z without errors. Outputs: `<data>/campaigns/cotrend/stage1b/` (`stage1_report.json`, `stage1_retention_report.json`, `extended_outcome.json`).

*Sample.* 15,660 star-sectors: all 29 CCD-sectors at 540 stars, none without a light-curve file. Method and k by the stage 1 rules: SysRem (18 of 29 CCD-sectors; PCA 11), k = 9.

*Minimum stars.* Measured in 18 of 29 CCD-sectors (0.62; criterion 0.8): N = 40 in 1, 80 in 3, 160 in 6, 240 in 2, 320 in 6. Not reached by N = 320 in 11, all in the southern continuous viewing zone: 57-4-2, 59-4-2, 61-4-2, 62-2-2, 62-4-2, 64-4-2, 67-4-2, 68-4-2, 69-4-2, 87-4-2, 88-4-2.

*Beta in the 11 unmeasured CCD-sectors.* Median held-out beta still falls with N in every one; it is not flat in any.

| CCD-sector | beta at N = 80 | beta at N = 320 | change | beta, all 480 build stars | correlation at N = 320 |
|---|---|---|---|---|---|
| 57-4-2 | 1.75 | 1.34 | -23 % | 1.27 | met |
| 59-4-2 | 3.08 | 2.42 | -21 % | 2.21 | not met |
| 61-4-2 | 2.73 | 1.94 | -29 % | 1.73 | not met |
| 62-2-2 | 3.85 | 3.33 | -13 % | 3.24 | not met |
| 62-4-2 | 2.32 | 1.82 | -22 % | 1.69 | met |
| 64-4-2 | 2.14 | 1.58 | -26 % | 1.47 | met |
| 67-4-2 | 2.67 | 2.05 | -23 % | 1.94 | met |
| 68-4-2 | 2.97 | 2.60 | -12 % | 2.40 | not met |
| 69-4-2 | 2.60 | 2.36 | -9 % | 2.13 | met |
| 87-4-2 | 2.81 | 2.32 | -17 % | 2.20 | met |
| 88-4-2 | 2.54 | 1.96 | -23 % | 1.80 | met |

The flat-beta tolerance is 5 %. At N = 320 beta is still 3-13 % above its value from all 480 build stars.

*Retention.* The pooled criterion is met: the loss without masking the transit from the fit is -0.2, 0.6, 1.4, 2.7 and 3.1 % at 2, 6, 12, 24 and 40 h (limit 5 %). With the transit masked, depth is kept at every duration. Per CCD-sector (not the criterion), the largest loss exceeds 5 % in 11 of the 27 CCD-sectors with retention stars; the largest are 66-4-2 (10.7 %), 67-4-2 (7.9 %) and 88-4-2 (7.7 %).

*Outcome.* Outcome 2 needs, in every unmeasured CCD-sector, the correlation tolerance met at the largest rung and beta flat. Beta is flat in none of the 11, and the correlation tolerance fails in 4. So outcome 3 applies: stop and report; P3b TGLC re-extraction (ADR 0003 b) becomes the fallback. The chain names the first failing check ("correlation tolerance not met at the largest rung"); the beta failure applies as well.

*Consequences.*
- No cotrending basis size is fixed, and P3.0d does not run with cotrending. The statement above that P3.0d runs with cotrending no longer holds.
- The fallback needs its own plan and the operator's decision before any work starts.
- The `p3-masks` branch (orbit-boundary fix; background mask off) stays unmerged until the pipeline for P3.0d is decided.
