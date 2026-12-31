# 0001. Scientific scope and niche

- Status: Accepted
- Date: 2026-11-02
- Author: Mehmet Gümüş

## Context

TESS has observed most of the sky more than once, often in cycles years apart. A long-period transiting companion (P > 20 d) of a star observed only in full-frame images (FFIs) can appear as a single transit in one sector, or as one transit in an early sector and one in a sector observed years later (a duo-transit). Per-sector and few-sector automated searches handle these cases poorly. The long baseline restricts the period to a discrete set of aliases.

This niche is not empty:

- Hawthorn et al. (2024) already searched for duotransits in SPOC FFI light curves of the Southern Ecliptic Hemisphere. The sectors they used are taken here to be Sectors 1-13, 27-39 and 42 (see "Sectors used by Hawthorn et al." below). They state that Cycle 5 observations were not included in that work. They report 85 candidates with host brightness 8 < Tmag < 14, of which 60 were new.
- Rodel et al. (2024) predict single-transit and duo-transit yields for the Year 1 and Year 3 SPOC FFI light curves.
- The QLP and SPOC teams also search FFI light curves and issue TOIs from them.

The following facts were checked on 2026-11-02. Each has an entry in the reference list.

- **QLP photometry.** Petitpas et al. (2026) state that QLP replaced its FIPHOT photometry with the TGLC method, implemented as of Sector 94. For those sectors QLP and TGLC are not independent measurements. The same note gives the QLP light-curve generation limit as T = 13.5.
- **Gaia DR4.** The Gaia ESA Archive is scheduled to close on 25 November 2026 and to reopen on 2 December 2026 with Gaia DR4 (ESA Gaia news, 8 October 2026). The TIC v8.2 is built on Gaia DR2 (Stassun et al. 2019; Paegert et al. 2021).
- **TESS mission status.** The third extended mission was planned for September 2025 to September 2028, contingent on the outcome of the 2025 Astrophysics Senior Review (TESS Science Support Center 2024).
  - Observations continued at least through Sector 106, 11 July to 9 August 2026 (MIT TESS Science Office, Sector 106 page).
  - The HEASARC sector table lists Cycle 8 beginning with Sector 97 on 15 September 2025, and Cycle 9 beginning with Sector 108 on 7 September 2026.
  - The project's science does not depend on the mission continuing: all data it uses are already archived.
- **Dependency conflict.** On Python 3.12, `triceratops` 1.1.0 requires numpy < 2 and scipy < 1.14, while the rest of the stack supports numpy 2.

## Decision

### Search sample

The search sample is FFI-only stars with 10 <= Tmag <= 16 that have a multi-year baseline. Every target must be FFI-only.

Stars with TIC luminosity class GIANT are excluded (decided 2026-11-03). Their expected transit durations exceed a day, which forces a detrending window too wide to remove stellar variability, and their large radii make companion transits very shallow.
- The exclusion removed 19 of the 100 Phase 1b pilot stars: 8, 4, 3, 3 and 1 in the Tmag bins [10, 12), [12, 13.5), [13.5, 14.5), [14.5, 15.5) and [15.5, 16].
- Replacements come from the same shuffled TIC pool under the same rules, so the pilot again holds 20 stars per bin.
- Stars with no TIC luminosity class stay in the sample, flagged `p5_gaia_radius_check` for the Gaia radius check in Phase 5.

### Novelty axes

A target is reported as new territory only if it falls on at least one of these axes:

1. host brightness 13.5 <= Tmag <= 16;
2. K or M dwarf host;
3. a baseline that Hawthorn et al. (2024) did not use. That search used Sectors 1-13, 27-39 and 42. A star qualifies if it has light curves in both sectors of at least one pair at least a year apart, with at least one of the two sectors outside that set. Such pairs come from:
   - northern-hemisphere and ecliptic fields;
   - southern fields observed in Cycle 5 or later, including Cycle 8, which starts with Sector 97 on 15 September 2025 (HEASARC sector table).

   Hawthorn et al. state that they are searching Cycle 5 data for third transits of their own candidates. For those candidates, Cycle 5 is therefore not counted as new ground.
4. a star outside prior search samples, as recorded by the literature catalogs listed in `configs/literature_catalogs.toml`.

Published single and duo candidate lists, starting with Hawthorn et al. (2024), join the novelty cross-match from Phase 2 on. That way the search is scored against them early, not first compared at the dossier stage.

### Sectors used by Hawthorn et al.

The paper gives three different accounts of which Cycle 3 sectors it used:

- Section 2, "TESS observations": "We use Sector 1-13 data from Cycle 1, and Sector 27-38 data from Cycle 3".
- Section 4.1, "85 Duotransit Planet Candidates": the candidates come from "the SPOC FFI lightcurves for the Southern Ecliptic TESS fields (Sectors 1-13, 27-34)".
- Appendix A, Table A2, "The transit event properties of our duotransit candidates", lists second transits in Sector 39 for candidates 45, 66, 70, 75 and 77, and in Sector 42 for candidate 38.

Sector 42 belongs to Cycle 4 (HEASARC sector table), so the tables show data beyond what either sentence states. GÖLGE treats the union, Sectors 1-13, 27-39 and 42, as used by Hawthorn et al. A narrower set would count some of their baselines as new ground. The set lives in `configs/selection.toml` (`[novelty].hawthorn_sectors`).

### Target definition

A target is FFI-only if MAST reports no 2-min or 20-s target data for it in any sector at the time of selection. The query date is recorded with the selection.

### Out of scope

- radial-velocity work;
- claiming confirmed planets, or statistically validating our detections;
- full-sky brute-force searches; campaigns cover 10k to 50k stars on one workstation;
- automated submission to ExoFOP-TESS (the author submits by hand).

### Vocabulary

The stages are signal, TCE, candidate and vetted candidate. None of our detections is labelled a planet. Outputs of the anomaly module are anomalies.

### Validation gate

No candidate is exported until blind recovery of known TOIs and confirmed objects in the niche passes all of the following:

1. **Detection.** The recovered fraction is at least the configured minimum.
2. **Coverage.** For each fitted parameter (P, T0, Rp/R*, duration), compute z = (x_ours - x_lit) / sqrt(sigma_ours^2 + sigma_lit^2). The fraction with |z| < 1 must match 0.683, and the fraction with |z| < 2 must match 0.954, within binomial tolerances.
3. **Bias.** The mean z is consistent with zero at the configured level.
4. **Duo transits.** The literature period lies inside our surviving alias set.

"Within 1 sigma for every object" is rejected as a criterion: even a correct pipeline gives only about 68 percent of objects within 1 sigma. All gate thresholds live in `configs/validation.toml`, each with its rationale.

### Catalogs

All catalog access goes through a versioned `CatalogRelease` protocol. Gaia DR3 ships first. A DR4 implementation follows once DR4 is public and its archive schema is documented; switching releases is a configuration change. TIC to Gaia DR3 matching uses the archive's DR2 to DR3 neighbourhood table.

### Product independence

Every light curve records `source_product` and `photometry_method`. Agreement between QLP (Sector 94 and later) and TGLC is never counted as independent confirmation.

### Faint-star photometry

For now, only the published HLSP light-curve products are used. Phase 1 reports TGLC HLSP coverage by sector and Tmag bin (13.5-14.5, 14.5-15.5, 15.5-16). Whether to build our own photometry from TESScut cutouts is decided after Phase 3, based on that report.

### Data location

Downloaded data and caches live in the directory named by `GOLGE_DATA_DIR`. When that is unset, they go in the platform user cache directory. Paths inside the repository are refused. Paths under Desktop or a OneDrive-synced folder trigger a warning.

### False-positive probabilities

TRICERATOPS runs in its own isolated environment and is invoked as a subprocess. Inputs and outputs are files with a versioned schema. The main environment targets numpy 2. Phase 1 must show that the main stack imports and passes a smoke computation under numpy 2 on Windows and Ubuntu: juliet, celerite, batman, dynesty, wotan, transitleastsquares, lightkurve and leo-vetter. If any of them fails, the project falls back to a single numpy < 2 environment, and ADR 0002 records the failing package and error.

## Consequences

- Faint hosts restrict sensitivity mainly to large companions, roughly Neptune-sized and larger around FGK hosts. M dwarfs partly offset this through their small radii. Completeness maps from injection-recovery are needed to interpret any result.
- A literature catalog loader is required in Phase 2, earlier than the rest of the novelty tooling.
- Single and duo events need vetting and fitting methods that do not assume a known period:
  - FPPs are computed for each surviving alias.
  - The period posterior combines per-alias fits.
  - Both get their own ADRs in Phases 4 and 5.
- A second environment adds maintenance cost, but keeps the main stack on current numpy.
- Until the gate passes, the pipeline produces TCEs and diagnostics only.

## References

Verification as of 2026-11-02. Each entry names the record that was opened.

- Caldwell, D. A., Tenenbaum, P., Twicken, J. D., et al. 2020, RNAAS, 4, 201, doi:10.3847/2515-5172/abc9b3. TESS Science Processing Operations Center FFI Target List Products. Verified: Crossref DOI record.
- ESA Gaia news, "Advance warning: Gaia ESA Archive downtime", 8 October 2026, https://www.cosmos.esa.int/web/gaia/news-2026. Verified: ESA Gaia news page.
- Han, T., & Brandt, T. D. 2023, AJ, 165, 71, doi:10.3847/1538-3881/acaaa7. TESS-Gaia Light Curve: A PSF-based TESS FFI Light-curve Product. Verified: Crossref DOI record.
- Hawthorn, F., Gill, S., Bayliss, D., Osborn, H. P., et al. 2024, MNRAS, 528, 1841, doi:10.1093/mnras/stad3783. TESS duotransit candidates from the Southern Ecliptic Hemisphere. Verified: Crossref DOI record (23 authors) and arXiv:2310.17268v2 full text.
- HEASARC TESS Science Support Center, TESS Observations (sector table), https://heasarc.gsfc.nasa.gov/docs/tess/sector.html. Verified: HEASARC page.
- Huang, C. X., Vanderburg, A., Pál, A., et al. 2020a, RNAAS, 4, 204, doi:10.3847/2515-5172/abca2e. Photometry of 10 Million Stars from the First Two Years of TESS Full Frame Images: Part I. Verified: Crossref DOI record.
- Huang, C. X., Vanderburg, A., Pál, A., et al. 2020b, RNAAS, 4, 206, doi:10.3847/2515-5172/abca2d. Photometry of 10 Million Stars from the First Two Years of TESS Full Frame Images: Part II. Verified: Crossref DOI record.
- Kunimoto, M., Bryson, S., Jaffee, D., et al. 2025, AJ, 170, 280, doi:10.3847/1538-3881/ae070a. LEO-Vetter: Fully Automated Flux- and Pixel-level Vetting of TESS Planet Candidates to Support Occurrence Rates. Verified: Crossref DOI record.
- Lindegren, L. 2018, Re-normalising the astrometric chi-square in Gaia DR2, Gaia technical note GAIA-C3-TN-LU-LL-124-01, Lund Observatory. Verified: ESA Gaia Public DPAC Documents page and DR2 known-issues page.
- Lindegren, L., Klioner, S. A., Hernández, J., et al. 2021, A&A, 649, A2, doi:10.1051/0004-6361/202039709. Gaia Early Data Release 3: The astrometric solution. Verified: Crossref DOI record.
- MIT TESS Science Office, Observation Sector 106, https://tess.mit.edu/observations/sector-106/. Verified: MIT TESS page.
- Osborn, H. P., Armstrong, D. J., Brown, D. J. A., et al. 2016, MNRAS, 457, 2273, doi:10.1093/mnras/stw137. Single transit candidates from K2: detection and period estimation. Verified: Crossref DOI record.
- Paegert, M., Stassun, K. G., Collins, K. A., et al. 2021, arXiv:2108.04778. TESS Input Catalog versions 8.1 and 8.2: Phantoms in the 8.0 Catalog and How to Handle Them. Verified: arXiv record.
- Petitpas, G., Haviland, J., Han, T., et al. 2026, arXiv:2603.22236. QLP Data Release Notes 004: TESS-Gaia Light Curve Photometry Implementation. Verified: arXiv record and full text.
- Rodel, T., Bayliss, D., Gill, S., & Hawthorn, F. 2024, MNRAS, 529, 715, doi:10.1093/mnras/stae474. TIaRA TESS 1: estimating exoplanet yields from Years 1 and 3 SPOC light curves. Verified: Crossref DOI record and arXiv:2402.07800 abstract.
- Stassun, K. G., Oelkers, R. J., Paegert, M., et al. 2019, AJ, 158, 138, doi:10.3847/1538-3881/ab3467. The Revised TESS Input Catalog and Candidate Target List. Verified: Crossref DOI record.
- TESS Science Support Center 2024, Guide for TESS Extended Mission Planning, https://heasarc.gsfc.nasa.gov/docs/tess/docs/Guide-to-TESS-for-EM-planning.pdf. Verified: HEASARC PDF (created 2024-04-29).

## Amendment (2026-11-15): the gate pool is not limited to FFI-only stars

- **Decision (operator).** The FFI-only rule belongs to the campaign's novelty definition, not to validation. The gate tests whether the pipeline recovers known objects from FFI data, and a star's 2-min data does not change its FFI light curves. The gate pool drops the FFI-only requirement (`configs/validation.toml [pool] ffi_only_required = false`) and keeps the period and Tmag niche and every other rule. For these stars, as for campaign stars, the pipeline reads only the FFI products (QLP, TESS-SPOC FFI, TGLC), never 2-min data; `tests/unit/test_ffi_products_only.py` asserts it. The campaign keeps FFI-only.
- **Why now.** A design error found before any gate result was read: only the pool size was seen. Version 1 of the folds (frozen 2026-11-15T09:59Z, pool sha256 `a63077fa...`) kept 53 objects (4 archive-confirmed, 49 PC TOIs, 1 duo test case), too few for the coverage, bias and duo tests. 1088 of the 1218 niche stars had 2-min or 20-s data.
- **Folds.** Re-frozen as version 2 with new hashes; the version 1 hashes stay in `configs/validation.toml` (`*_v1`) and its outputs in `<data>/campaigns/gate/v1`. No gate attempt has been consumed.

## Amendment (2026-11-21): cotrending bases for the gate, option (b)

- **Decision (operator).** For the gate (fold 0) and the injection-recovery stars, a QLP CCD-sector is cotrended when it already has a basis, or when at least 3 fold 0 gate or injection stars are searched in it (`configs/validation.toml [bases] min_stars`). Those bases are built by `golge gate-bases`, with the ADR 0005 configuration. Every other QLP star-sector is searched uncotrended, flagged in the star's summary, with the uncotrended thresholds (`configs/search.toml [uncotrended]`). This is the pipeline's defined fallback for a CCD-sector without a basis, so the gate tests a configuration the campaign can use.
- **Why.** A design change made for run time, before any gate result was read and before any gate or injection search ran. Option (a) of 2026-11-16 (a basis for every needed CCD-sector, 364 of them) proved network-bound at about 15 min per CCD-sector, about 3.5 days. 20 had been decided when the change was made.
- **Freeze.** The list of CCD-sectors to build is written once with its sha256 (`<data>/campaigns/cotrend/gate_bases/policy.json`), when both star lists exist and before any QLP star is searched. So no star is searched uncotrended on a CCD-sector that gets a basis later.
- **Also before any gate search.** The QLP duo thresholds were recalibrated with the final duo pairing (`configs/search.toml`: 16.7 cotrended, 50.6 uncotrended), by the same procedure.

## Amendment (2026-11-23): a premature read in attempt 1, and sealed gate outputs

- **The read.** Attempt 1 on fold 0 was logged at 2026-11-22T18:25:39Z. At about 22:50Z, while counting its fit jobs to diagnose slow fits, I loaded `<gate>/gate_fold0_objects.parquet` and printed: the number of objects (410), of component-a objects (320), of recovered component-a objects (20, the fit jobs), and per QLP category the sums of `expected_detectable` and `recovered`. No fit result, z-score, bias, duo containment or detection fraction was computed or printed. I reported it to the operator at about 23:10Z.
- **No decision was influenced.** The operator fixed the path A / path B rule for the slow fits (`docs/reports/open-questions.md`, e0ca4ff) on run time alone, before the copy fit's time was known; path A changes nothing in attempt 1, and path B moves the gate to fold 1, untouched. The operator's assessment (2026-11-23): attempt 1's integrity holds.
- **Sealing (operator decision).** From `golge.validation.sealed` on, `gate-evaluate` writes the per-object table, the fit jobs and the fits of an attempt only into `<gate>/sealed/fold<F>_attempt<N>`, computes and prints no statistic, and marks the directory complete when every fit job has ended (fitted, not converged or failed). `gate-report` is the only reader of the sealed files and refuses (exit 5) before the mark. Supervision counts fit jobs with `golge gate-progress`, from the job manifest (statuses and job counts), never from a result table. `tests/unit/test_gate_sealed.py` tests both. The sealing does not change any fit or any statistic: the same functions run on the same inputs, only the output paths and the step that computes the statistics move.
- **Attempt 1 is sealed by procedure.** The change alters the code tree hash, and attempt 1 runs from the frozen copy `5dda91d` with its state computed at start, so the change applies to future attempts only. Until attempt 1's report is written, neither `gate_fold0_objects.parquet` nor `<gate>/fits/` is opened, and its fit jobs are counted from the manifest only (`gate-progress` reads the same manifest).
- **A residual.** The number of fit jobs equals the number of recovered archive-confirmed objects with limb darkening, so a job count reveals it. The operator accepted job counts as the supervision measure.

## Amendment (2026-11-23): injection on its frozen copy; fold 1 bases if the gate moves to fold 1

- **Injection (operator).** The injection steps (observed search of the injection stars and injection-recovery) run to completion on the frozen copy `8f7493d` and its configuration hash. A later change to `configs/validation.toml` (the fit budget of path B) changes the search hash but not what these steps compute, since they read neither `[fit]` nor `[gate]`; they are not rerun for it, and their outputs keep the `8f7493d` hash.
- **Fold 1 QLP bases (operator, applies if the gate moves to fold 1).** The same rule as fold 0: a QLP CCD-sector is cotrended when it already has a basis or when at least 3 fold 1 stars fall on it (`[bases] min_stars`); every other QLP star-sector is searched uncotrended and flagged. The fold 1 list is frozen with its sha256 before the first fold 1 QLP star is searched.

## Amendment (2026-11-23): path B, attempt 1 stopped, fold 0 sealed

- **Decision by the operator's rule** (`docs/reports/open-questions.md`, rule e0ca4ff, estimate a6dee77). At 06:46:16Z the copy of the TOI-700 e fit had run 27,293 s without ending (9.50 million likelihood calls, efficiency 0.0007), so the remaining 19 fits at 4 workers would take more than 36.0 h: path B.
- **Attempt 1 stopped.** At 06:50Z the gate chain (`5dda91d`) and its `gate-evaluate --fold 0` step were stopped with 10 of 20 fit jobs done (manifest count). Had it run on, the old code would have written a fold 0 report, which path B forbids.
- **Fold 0 is sealed.** Its attempt 1 outputs (`gate_fold0_objects.parquet`, `<gate>/fits/`) are left where they are. They are never opened, listed, moved or reported, and no `gate-report --fold 0` is run. The gate chain of `5dda91d` is not restarted.
- **Development data (operator).** Fold 0 objects may serve as fitter development data. Their fits are rerun from their inputs only (light curves, search values, priors); the sealed result files stay unopened.
- **Before fold 1**, one commit is recorded here with:
  - the budget rule (branch `fit-budget`);
  - a fitter change diagnosed and validated on development data and on pilot injections.

## Amendment (2026-12-01): fold 1 by the fast path; one injection star dropped; T14 prior

Operator decisions of 2026-12-01, recorded before fold 1 is prepared, fetched or searched.

- **Fold 1 bases, fast path.** This replaces the fold 1 rule of the 2026-11-23 amendment. No basis is built for fold 1.
  - A fold 1 QLP star-sector is cotrended when its CCD-sector already has a basis: the adopted pilot bases, or the bases built for fold 0 and the injection stars.
  - Every other QLP star-sector is searched uncotrended, flagged, with the uncotrended thresholds (`configs/search.toml [uncotrended]`), the pipeline's defined fallback.
  - The frozen basis policy (`<data>/campaigns/cotrend/gate_bases/policy.json`) is used unchanged, and `gate-bases` is not run.
  - The fold 1 list of CCD-sector states is frozen with its sha256 before the first fold 1 search.
  - Consequence: more of fold 1 than of fold 0 is searched uncotrended, and uncotrended QLP singles are not promoted. The detection statistic is split by QLP cotrending category, as before.
- **Injection: TIC 35911383 dropped for run time.** It needs about 2.4 h per job and has 44 jobs.
  - It is listed in `configs/runtime.toml [injection] drop_for_run_time`, counted in `injection_dropped.json` and reported.
  - The injection set loses its longest southern-CVZ baseline.
  - Injection-recovery therefore finishes on a frozen copy later than `8f7493d`. Its `configs/` apart from the operational `runtime.toml` are identical to `8f7493d`'s, so the search hash and the finished jobs stand.
- **T14 prior.** Log-uniform within a factor 4 of the search's duration (it was 2), `[fit] t14_prior_factor`. On both development objects the posterior sat against the factor-2 edge. It is validated on pilot injections together with the fitter change, before fold 1.

## Amendment (2026-12-01): duo injections drawn on the data; recovery by promoted TCEs; fold 1 fetch

Operator decisions of 2026-12-01, after `docs/reports/p3-duo-injection-loss.md`.

- **Duo draw.** A duo injection's two epochs are good cadences of different seasons, and its period is their separation over an integer (`golge.validation.injection.draw_duos`, `[injection] duo_draw = "data"`).
  - The integer is the one that brings the period nearest a log-uniform draw over the injected range.
  - Both transits are covered (`duo_epoch_coverage = 0.7`) and no other epoch touches the data.
  - A star with one season gets no duo injection and is counted (59 of 265).
  - Their jobs are labelled `inj-duoc-NN`. The span-drawn duo jobs (`inj-duo-NN`) are no longer built; their outputs are left in place and are not reported.
- **Recovery rule.** Only promoted TCEs count, in every mode.
  - A duo is recovered only by a promoted duo TCE on both its epochs.
  - Reported apart: "true period in the surviving alias set" (the gate's alias tolerance) and "at least one event found".
- **Completeness against covered epochs**, for periodic injections as well. An injection with no covered epoch leaves every denominator and is counted.
- **The finished periodic and single jobs are kept, and only the duo jobs run.** This is valid because only the duo draw changed:
  - the configuration differs from the one they ran under only in `[injection] duo_draw` and `duo_epoch_coverage`, which the search does not read;
  - their injections are identical: `build_jobs` consumes the same random generator in the same order for the periodic and single draws, and the duos on the data use a separate stream. A unit test compares the payloads under both rules;
  - the recovery rule is applied to their stored TCE tables when the report is written.

  Their search hash is pinned in `configs/run_overrides.toml` (`[[pin]]`, `ae4639c7…`). The new duo jobs are pinned to the hash of this commit (`a7e4b8b9…`), so the later `[fit]` and `[gate]` changes of path B do not rerun them.
- **Fold 1 fetch started; nothing searched.** `scripts/p3_gate_fold1_fetch.sh` (`d54b9b4`) prepares fold 1 and fetches its light curves. The fetch does not depend on the basis decision. The fast-path decision of the amendment above is **suspended**: the operator decides between the fast path and new bases after seeing the duo completeness by product and cotrend status, and the number of fold 1 QLP star-sectors the fast path would cotrend.

## Amendment (2026-12-01): the fold 1 basis rule, fixed before the corrected duo results exist

Operator rule of 2026-12-01, recorded at 00:45Z. At that time no corrected duo injection job (`inj-duoc`) had run, and the fold 1 fetch was in progress (80 of 350 stars).

- **Measure:** the fraction of fold 1 QLP star-sectors that would be cotrended under the fast path, that is, whose CCD-sector already has a basis.
- **50 % or more: fast path.** Fold 1 is searched with the existing bases; every other QLP star-sector is uncotrended, with the uncotrended thresholds.
- **Below 50 %:** bases are built for every CCD-sector with at least 3 fold 1 stars (the fold 0 rule), the list frozen before the first fold 1 QLP search; then the search.
- The measured fraction and the chosen path are recorded below, before the first fold 1 search.
- The corrected duo completeness by product and cotrend status is reported in the journal as information. It does not enter the rule.
- **Then fold 1 runs to the end:** search, fits with the validated fitter, and the gate report through the sealed procedure, with the statistics overall and split by no QLP, QLP cotrended, QLP uncotrended and mixed.
- **Gate passes:** the first campaign is planned (plan only, nothing run). **Fails or inconclusive:** stop and report.

## Amendment (2026-12-01): fold 1 measured at 41.1 % cotrended; bases are built

Measured at 08:20Z, after the fold 1 fetch ended (04:00Z, 388 stars) and before any fold 1 search, by `scripts/p3_gate_fold1_bases.py --freeze`.

- **Fraction:** 361 of 879 fold 1 QLP star-sectors lie on a CCD-sector with a basis: **0.411**. 165 of the 388 stars have QLP sectors. The other star-sectors: 141 on CCD-sectors with a recorded decision of no basis, 377 never drawn.
- **Path, by the rule above:** below 50 %, so bases are built for the CCD-sectors with at least 3 fold 1 stars.
- **Frozen list:** every star-sector's state, in `<gate>/stages/fold1_bases.json`, sha256 `68f12a87…`.
- **Build list:** 17 CCD-sectors, frozen as the policy addendum `<cotrend>/gate_bases/policy_fold1.json` before the first fold 1 QLP search. The frozen policy of fold 0 and injection (`policy.json`) is not rewritten; the search reads both (`golge.cotrend.stream_bases.load_policy`).
  - 61 CCD-sectors have at least 3 fold 1 stars: 34 already have a basis; 10 carry a recorded decision of no basis and are not drawn again (a CCD-sector decided once is never drawn again); 17 were never drawn and are built.
  - The frozen file's own field `ccd_sectors_min_stars_would_build` says 27: it counted the 10 decided ones as well. The build list is the 17.
  - The 17 hold 59 star-sectors. If every one gets a basis, 420 of 879 (0.478) are cotrended; the rest are searched uncotrended, with the uncotrended thresholds.
- **A consequence for earlier searches.** 12 of the 17 CCD-sectors held one or two fold 0 or injection stars, which were searched uncotrended there under the policy of their time. Those searches stand as run: each star's summary records the bases it used (`bases_tag`), and neither fold 0 nor the injection run is searched again.
- **Chain:** `scripts/p3_gate_fold1_run.sh` runs `golge gate-bases`, then refuses to search unless every CCD-sector of the build list is decided and every other state equals the frozen list.

## Amendment (2026-12-01): final pre-gate decisions and the freeze

Operator decisions of 2026-12-01, recorded before the validation rerun and before any fold 1 search or evaluation. After the three items below the pipeline and the gate are frozen: nothing else is improved before the fold 1 gate, and anything found later is recorded as a known limitation.

### 1. Family-wise tolerance of the coverage and bias tests (pre-registered)

- **The flaw.** The gate, and the pilot fitter validation with it, require every coverage and bias test of every parameter to pass: 12 tests for the four parameters, each run at 0.05 (bias limit 2.0). A perfectly calibrated fitter then fails at least one of them often. This is a multiple-comparison flaw, independent of any data.
- **The correction.** The 12 tests are one family at `[gate] family_alpha = 0.05`. Each test runs at the Šidák level 1 − (1 − 0.05)^(1/12) = 0.004265; the bias limit is the two-sided normal quantile at that level, 2.858 standard errors (`golge.validation.gate.test_levels`). The targets (0.683 and 0.954) and the tests themselves are unchanged. The pilot fitter validation uses the same function, so the correction applies there as well; its three criteria are otherwise unchanged.
- **Rationale: simulation** (`scripts/p3_gate_tolerance.py`, 20,000 trials per case, synthetic z-scores through `golge.validation.gate.coverage`; `<pilot>/gate_tolerance.json`). Fraction of trials in which every test passes:

  | Case | Perfect fitter, each test at 0.05 | Perfect fitter, corrected | Errors 30 % too small, corrected |
  |---|---|---|---|
  | Pilot validation (87, 87, 87 and 18 values) | 0.614 | 0.959 | 0.001 |
  | Gate, 20 fitted objects | 0.707 | 0.968 | 0.260 |
  | Gate, 40 fitted objects | 0.620 | 0.961 | 0.039 |
  | Gate, 80 fitted objects | 0.629 | 0.958 | 0.000 |

  A perfect fitter passes the family at least 95 % of the time in every case. Against errors underestimated by 30 % the power is 0.999 in the validation, and 0.74, 0.96 and 1.00 at 20, 40 and 80 fitted gate objects. The parameters are drawn independently; dependence between them raises the pass rate of a perfect fitter.
- **What it does not cover.** The detection and duo containment statistics have their own thresholds and are not part of the family.

### 2. Fitter error model: measured errors with the correlated-noise factor

- **Finding** (pilot validation of `e77a1bb`, 87 synthetic injections; `docs/reports/open-questions.md`): the white likelihood with the reported errors under-covers, |z| < 2 at 0.78–0.89 against 0.954, with the old sampler as well. The reported white errors are right in the median. The cause is correlated noise: fits with β below 1.5 cover at 0.88–0.93, those above 3 at 0.25–0.89.
- **Change** (`[fit] noise = "measured"`, `golge.validation.fits.measured_error`): each fitted sector's per-point error is σ_w × β, β = √(1 + n σ_r² / σ_w²), n the cadences in one duration, σ_w and σ_r at the duration measured with the search's estimators outside the fit window (Winn et al. 2008 and Pont et al. 2006; both references given from memory, UNVERIFIED). The factor is the standard one and was not tuned on the validation fits.
- **Validation:** rerun with the new setting only, against the corrected criterion of item 1; the old setting's fits of the same injections are reused.
  - Passes: the result is recorded here, `fit-budget` is merged into main, and fold 1 runs to the sealed gate report.
  - Fails: no further iteration. The numbers are recorded and the fold 1 gate runs with the fitter as it is, labelled accordingly.
- **Budget.** `maxcall` stays 2e6, now justified by the measured calls of the 20 development fits with the final settings (1.9e5 to 1.07e6). This departs from the letter of the rule of 2026-11-23 ("from the copy fit's call count"), because the copy fit ran the old sampler. The wall-time safety limit grows with the number of points above 17,000, from the measured time of the largest development input (39,455 points, 521,605 calls, 3,270 s).

### 3. Duo depth test at a common trial duration

Recorded with its measured term and recalibrated thresholds in the amendment that follows this one, before the fold 1 search hold is released.

### 4. Known limitations, recorded and not fixed

- **Fits contaminated by real dips or bad edge data.** A fit follows what is in its window. In the validation, three of the seven fits with some |z| > 5 had a flux excursion, a deeper real or systematic dip, or a broken partial epoch at a sector edge under the injection (TIC 36226876, 36226729, 31604451). The error model widens such fits where the sector's red noise is high; it does not remove them.
- **Grazing degeneracy on short TGLC events.** A single event with about 20–30 points in transit does not separate b from k: the fitted radius ratio was 1.7–1.9 times the true one for two such events (TIC 36326012, 36326314), and at b > 0.8 the median fitted ratio is 0.88 of the true one.

### The freeze

Once items 1–3 are committed and the validation is evaluated, `fit-budget` is merged into main and fold 1 runs to the sealed gate report. Whatever the verdict, the report is written and work stops there.

## Amendment (2026-12-01): pre-gate design correction of the duo depth test

Found on synthetic development data (the corrected duo injections; `docs/reports/open-questions.md`, "Duo gap") and corrected on the operator's instruction of 2026-12-01, before the first fold 1 search, while no fold 1 result exists. Item 3 of the amendment above.

- **The flaw.** The duo depth test compared each event's own best masked-pass box. A box's depth depends on its trial duration, and the depth error holds noise only. Two transits of one planet measured at different trial durations therefore failed the test: 127 of 212 detected TESS-SPOC pairs, and more of them the deeper the transit.
- **Correction 1: a common trial duration.** Both depths are measured again by the masked pass at one trial duration, the one both events were measured at with the largest combined SNR (`[duo] depth_at_common_duration`, `golge.search.duo.pair_events`, `7dea369`). The duration test, the pair's reported values, alias pruning and promotion are unchanged. Every detection now stores its box at each trial duration (`masked_trials`).
- **Correction 2: a measured same-product depth term.** The robust sigma of ln(depth 1 / depth 2) between the two events of one injected planet, at the common duration: TESS-SPOC 0.056 (213 pairs), QLP 0.067 (497), TGLC 0.087 (153); at each event's own duration it was 0.146, 0.163 and 0.183. These values are `[duo] same_product_depth_frac` per depth-scale key; QLP from Sector 94 takes the QLP value, having no pair of its own. The cross-product term stays as it was.
- **Correction 3: duo thresholds recalibrated** by the pre-registered procedure (`scripts/p3_thresholds.py`: the per-product target 0.008990, the family with the higher rate at each threshold, the lowest threshold at or below the target), from the stored null detections with their per-duration boxes measured again (`golge.search.remeasure`; nothing searched). Every re-measured detection reproduces its stored masked-pass value: injections 8,154 of 8,154, pilot nulls 6,593 of 6,593, off arm 117,528 of 117,528. The procedure also reproduces the thresholds in force (16.7 and 50.6) and the recorded recovery of every pair under the old rule.

  | Duo threshold | Before | After | Null rate per star-equivalent at the threshold, before → after |
  |---|---|---|---|
  | QLP, cotrended (pilot nulls) | 16.7 | **15.4** | 0.0090 → 0.0090 (at 16.7 the new pairing gives 0.0065) |
  | QLP, uncotrended (off arm) | 50.6 | **57.3** | 0.0090 → 0.0090 (at 50.6 the new pairing gives 0.0142) |
  | TESS-SPOC | floor 11.2 | floor 11.2 | no null pair → no null pair |
  | TGLC | floor 11.2 | floor 11.2 | 0.0011 → 0.0019 |
  | Cross-product | floor | floor | no null pair → no null pair |

  Null pairs of two QLP events: pilot 102 and 167 (shuffle, inverted) before, 113 and 162 after; off arm 4,538 and 3,044 before, 5,375 and 3,370 after.
- **Duo completeness on the injections, before and after** (synthetic; a pair of the two injected events that passes pairing and the duo thresholds; `<pilot>/duo_common_duration.json`, sha256 `5fa21f5a…`):

  | Pair of events | n | Before | After |
  |---|---|---|---|
  | TESS-SPOC + TESS-SPOC | 293 | 87 (0.297) | 191 (0.652) |
  | QLP + TESS-SPOC | 192 | 90 (0.469) | 95 (0.495) |
  | QLP + QLP | 944 | 172 (0.182) | 287 (0.304) |
  | QLP + QLP uncotrended | 581 | 25 (0.043) | 54 (0.093) |
  | QLP uncotrended + QLP uncotrended | 44 | 1 (0.023) | 0 (0.000) |
  | QLP uncotrended + TESS-SPOC | 66 | 7 (0.106) | 6 (0.091) |
  | QLP uncotrended + TGLC | 20 | 1 (0.050) | 0 (0.000) |
  | TGLC + TGLC | 1,980 | 107 (0.054) | 137 (0.069) |

  The three pairs with an uncotrended QLP event that lose one each do so to the higher uncotrended threshold.
- **Tests:** true same-planet pairs at different search durations pass at the common duration; depth-mismatched false pairs still fail (`tests/unit/test_duo_common_duration.py`).
- **Consequences.** The search configuration hash changes. The injection run keeps its pinned hashes and is not rerun; its completeness tables were made under the old rule and say so here. Fold 1 is searched with the corrected rule from its first search. Fold 0 was searched under the old rule and stays sealed.

## Amendment (2026-12-01): validation of the final fitter: not accepted, by one test; the gate runs with the fitter as it is

The rerun of the pilot fitter validation ended 2026-12-01T11:29Z (code `d61b6a4`, new setting only, the old setting's fits of the same 87 synthetic injections reused; `<pilot>/stages/fit_validation_d61b6a4/summary.json`, sha256 `b0c3ab786fe642d5…`). It is evaluated against the corrected criterion pre-registered above (12 tests as one family, each at 0.004265, bias limit 2.858), exactly as committed.

- **Verdict: not accepted.** Criterion 2 fails on one test of twelve: T14, |z| < 1, on all the fits of the new setting.
- **Criterion 1** (on the 75 injections both settings fitted, the new setting passes every test the old one passes): passed. The new setting passes all 12 there; the old one fails four (T0 and radius ratio: |z| < 2 and bias).
- **Criterion 2** (the new setting passes every test on all 87 of its fits): 11 of 12 pass.

  | Parameter | n | \|z\| < 1 (target 0.683) | p | \|z\| < 2 (target 0.954) | p | Bias, standard errors |
  |---|---|---|---|---|---|---|
  | T0 | 87 | 0.736 | 0.36 | 0.931 | 0.30 | 0.79 |
  | Radius ratio | 87 | 0.713 | 0.65 | 0.897 | 0.019 | 1.09 |
  | T14 | 87 | **0.839** | **0.0012** | 0.943 | 0.60 | 1.68 |
  | Period | 18 | 0.722 | 0.81 | 0.833 | 0.047 | 2.22 |

  The failing test is over-coverage: 73 of 87 T14 values lie within one reported error of the truth, where 59 are expected. The T14 errors are too wide in the core, not too narrow; the test is two-sided and counts that as a failure. The under-coverage found in the first validation (|z| < 2 at 0.78–0.89) is gone: 0.83–0.94 now, no test failing on that side.
- **Criterion 3** (non-converged fraction at most 0.20): passed, 0 of 87 (the old setting: 12 of 87). Fit time: median 79 s, largest 803 s.
- **Consequence, by the operator's decision of 2026-12-01.** No further iteration: the fitter, the error model and the tolerance stay as committed. The fold 1 gate runs with the fitter as it is, and its report carries the label **"fitter not accepted by the pilot validation (T14 over-covered at |z| < 1)"**. The gate's own coverage test of T14 can fail for the same reason; that is then the gate's result.
- **The merge.** The operator's condition for merging `fit-budget` into main was a passing validation. It did not pass, so the branch is **not merged**; this replaces the sentence in "The freeze" above, which said the merge follows the evaluation either way. The gate runs from a frozen copy of `fit-budget`, whose commit and source trees the gate state records. The merge waits for the operator.
- **Decided 2026-12-01 (operator), after the result: the fitter is merged as it is.** `fit-budget` is merged into main through the commit gate, so that main is the code the gate runs on. The pilot validation stands as not accepted on 1 of 12 tests: T14 at |z| < 1 is over-covered, the errors too wide, which is the conservative side. The fold 1 gate report carries that label. No further fitter change is made: the freeze stands. This replaces "not merged" in the item above.

## Amendment (2026-12-02): host stars shared between folds; the gate is computed twice

Recorded before the fold 1 sealed evaluation is started and before anything of it is read.

- **Design flaw.** The gate folds were split by object, not by host star (`folds.json`, frozen 2026-11-15). Stars hosting several objects can therefore be in two folds. Counted from the frozen fold files: 43 of the 407 fold 1 objects, on 38 of its 388 host stars, have a host star that was also in fold 0. The light curves of those 38 stars were searched, and fold 0 objects on some of them fitted, during the fold 0 attempt and the fitter development on fold 0 inputs. No fold 1 object's result was read then. Found 2026-12-02 while fixing the fold 1 chain; no fold 1 result existed.
- **Decision (operator, 2026-12-02).** The fold 1 gate statistics are computed twice:
  - **primary:** on all fold 1 objects, as frozen (407 objects);
  - **clean subset:** without every object whose host star was also in fold 0 (364 objects on 350 stars).
- **Verdict rule.** The gate passes only if both computations pass. It fails if both fail. If the two differ, or either is inconclusive by the convergence rule, the verdict is "inconclusive". Both sets of numbers are reported in every case.
- **Scope.** Only the report step changes (`golge gate-report`: `golge.validation.gate_run.subset_gate` and `joint_verdict`, with tests). The search, the evaluation, the fits, the thresholds, the tolerance and the frozen folds are unchanged. The clean subset is computed with the same functions and the same per-test levels as the primary (`family_alpha` is not split between the two); requiring both to pass can only make the gate harder to pass, never easier.
- **Fold 0 outputs of the 38 stars.** The fold 1 search replaces them in the campaign's search directory. Copies (228 files) are kept in `<gate>/stages/fold0_inputs/search_observed_of_stars_also_in_fold1/` and stay unread.
- **Open item.** Fold 2, and any future split, must be grouped by host star (`docs/reports/open-questions.md`).

## Amendment (2026-12-02): FFI-only is read from the official target lists; the indexed fetch path

- **Definition change (operator, 2026-12-02).** A star is FFI-only if it is in none of the official per-sector two-minute and 20-second target lists, for any sector observed or planned (TESS Science Office, `configs/endpoints.toml [tess_target_lists]`; `golge.data.target_lists`). This replaces "MAST reports no 2-min or 20-s target data for it in any sector at the time of selection" above. The date the lists were downloaded is recorded beside the table.
- **Rationale.** The two tests were compared on the 1,327 stars tested the old way (1,218 of the gate pool, 109 of the pilot): 1,326 verdicts are equal. TIC 132766482 was FFI-only at MAST on 2026-11-15 and is a two-minute target in Sectors 109-111, whose data were not at MAST then. The lists are ahead of the archive: they do not depend on the query date, and they never keep a star that has, or is about to have, short-cadence data. The new test is the stricter one.
- **Scope.** New selections only. The pilot selection, the gate pool and the benchmark were drawn with the old test and are not redrawn; the gate pool does not require FFI-only (amendment of 2026-11-15).
- **Indexed fetch path.** A star's QLP and TESS-SPOC files and sectors are read from local per-sector indexes of the official bulk download scripts (`golge.data.bulk_index`), with every URL verbatim from a script line; files come from the AWS copy over parallel connections, with the script's MAST URL as the fallback, paced and inside the global MAST limit; the raw cache stays under `[disk] raw_budget_gb`. Proven on 241 gate stars fetched the old way: the same 683 files, the same sha256 for all 683, and the same sectors on 2,436 star-product comparisons (`scripts/p3_bulk_equivalence.py`; report `catalogs/bulk_index/equivalence_2026-12-02T101101+0000.json`). Camera and CCD still come from the light-curve header. TGLC is not part of the indexed path.

## Amendment (2026-12-28): when the gate record of fold 2 carries over to campaigns 21 to 28

Author's decision, 2026-12-28. **Written after the fold 2 result was known** ([Part B](../reports/p4-gate-v2-proposal.md)) and before any data of campaign 21 on were read. Committed before the code that checks it.

- **Why.** The gate record holds for one exact state of `src/` and `configs/`. Adding a campaign changes `configs/exploratory.toml`, and with it the state, although nothing that the gate tested has changed.
- **Baseline.** The state in the gate record of fold 2: `src` tree `5b7424bb990944cfb6d237af719665a817710590`, `configs` tree `58d86d5d9ee915af6e03673b8fdc38f808ae3575` (both as in commit `77da38f`).
- **Rule.** The record stays valid for a later state only if all of this holds:
  - **a) Configuration.** The parsed content of every file in `configs/` equals the baseline's, except for the values below. Any other added, removed or changed value refuses, and so does an added or removed file.
    - `exploratory.toml`: new tables `[fields.campaign-N]` with N from 21 up, holding only the keys that the existing field tables use (`ra`, `dec`, `radius_deg`, `ring`, `flag`).
    - `exploratory.toml`: new names appended to the end of `[field_rule] earlier_campaigns` (`campaign-N` with N from 21 up, each once).
    - `exploratory.toml`: the values of `[queue]` `enabled`, `series` and `batch`.
    - `runtime.toml`: worker counts, thread counts, timeouts and waits, which are the values of these keys and no others:
      - workers: `[tglc_lists] workers`, `[campaign] workers`, `[campaign.night_mode] workers` and `max_workers`;
      - threads: `[cotrend] lookup_threads`, `aws_threads` and `tile_threads`, `[process] blas_threads`;
      - timeouts: `[triceratops_bridge] ping_timeout_s`, `[http] timeout_s`, `[mast] connect_timeout_s` and `read_timeout_s`;
      - waits: `[http] retry_pause_s`, `[network] transient_budget_s`, `first_pause_s` and `max_pause_s`, `[campaign] mast_min_interval_s` and `manifest_open_wait_s`, `[mast] slot_poll_s`.
  - **b) Code.** `src/` equals the baseline, except for the code of this check itself: one new module, `src/golge/validation/carryover.py`, and the body of the `export-candidates` command in `src/golge/cli.py`. Any other change in `src/` refuses. A later change that is needed (a bug, or fault b1) gets its own dated amendment, with a test on development data whose limits are fixed first.
  - **c) Record.** The fold's hash is unchanged, and the record says that the gate passed.
  - **d) Machines.** Every machine that searches a new campaign first passes `scripts/p3_platform_equivalence.py` with the limits of `configs/equivalence.toml`, and the result is kept with the campaign. The check in the code cannot see this; it is a step of the campaign.
- **If the baseline cannot be read** from the repository's history, the record does not carry over.
- **What carries over** is the verdict with all the limits of Part B, and nothing more. Campaigns 1 to 20 stay "exploratory, validation incomplete", periods of the periodic fitter stay "not validated", and nothing is a planet.
- **Label (author's decision, 2026-12-29):** `[campaign] label` in `configs/exploratory.toml` stays "exploratory, validation incomplete" for campaigns 21 to 28 too, because the raw tables of a search hold unvetted signals, and that the search passed gate version 2, with the limits of Part B, is stated only where candidates are reported after triage and vetting (the export, the campaign reports and the paper).
- **Addition (author's decision, 2026-12-29): library versions.** Written after the fold 2 result was known and before any data of campaign 21 on were read.
  - **e) Libraries.** `uv.lock` must be the same git blob as in commit `77da38f` (`23150d6b30237211e29648d707b74b756b7cce2f`), the file the fold 2 run installed from with `uv sync --frozen`. Any change refuses and needs its own dated amendment, with a test on development data whose limits are fixed first.
  - Every machine that searches a new campaign installs with `--frozen`.
- **What the check does not cover (2026-12-29).** `scripts/` is not compared, because the gate tested the search and the fits, not triage and vetting, which follow [pre-registration 2](../preregistration-2.md). The verdict must therefore not be quoted for triage or vetting. Each new campaign records the commit it was run, triaged and vetted with.
- **Addition (author's decision, 2026-12-29): one more wait.** Written after the fold 2 result was known, and after campaigns 21 to 27 had been searched and their stage-1 survivors read.
  - **Rule.** `[mast] tic_box_budget_s` in `runtime.toml` joins the waits of part a. `[mast] tic_cone_tile_deg` does not: it stays fixed.
  - **Why.** It is a wait: how long MAST's TIC box query may go without an answer before the field's rows are read from small cones instead. It was left out of the list by oversight.
  - **What had happened.** On the Google Colab copy the value was changed from 900 to 1 at 09:37Z on 2026-12-29, **before this addition; the rule did not allow it then.** Two steps read it, `explore-select` and `explore-bases`. It was in force for campaign 23's bases step and for campaigns 24 to 27.
  - **It had no effect there.** The logs of those steps hold no "TIC box query failed" warning: MAST answered at the first try, so the wait was never used. Only the bases step of campaign 22 and the selection of campaign 23 fell back to the cones, and both had started before the change, with 900. No campaign is repeated.
  - **The test** (`scripts/colab_campaigns/ticcheck.py` on that machine, with the unchanged 900 s, 2026-12-29, 15:16Z to 15:33Z). The box query answered for all six fields, so each row compares the box with the cones:

    | Campaign | TIC rows, unchanged 900 s | Answer of the box query | Rows from the cones | Stars tested in the stored selection |
    |---|---|---|---|---|
    | 22 | 4,715 | second try (first: read timeout, 300 s) | 4,716: 1 more | 4,715, the same stars |
    | 23 | 4,962 | first try | identical | 4,962, the same stars |
    | 24 | 5,547 | first try | 5,550: 3 more | 5,547, the same stars |
    | 25 | 5,311 | second try | identical | 5,311, the same stars |
    | 26 | 5,170 | first try | identical | 5,170, the same stars |
    | 27 | 5,043 | second try | identical | 5,043, the same stars |

  - **Known limitation: the two routes can differ by a few stars.** The configuration's comment that the rows do not depend on the setting is not exact. Checked for campaign 24: the box is radius / cos(dec) wide in right ascension, which at high declination is a little narrower than the circle (9.146 deg against 9.179 deg at declination +67.5 deg and radius 3.5 deg), so the box misses stars at the circle's extreme edges in right ascension and the cones do not.
  - **What such a difference does.** The stars of a campaign, and those of a basis, are drawn from the shuffled list with a fixed seed. One more eligible star in the list therefore gives another random draw, not the same draw with one star more (in a synthetic list of 3,660, one star more left 1,255 to 1,837 of the 2,000 drawn the same). It is as random as the first and favours no star, and the stars drawn are stored with the campaign. The cones are also used with 900 when MAST does not answer; a shorter wait only makes them more likely. `src/` is not changed for it.
  - **It covers** campaigns 28 to 64 too. For campaigns 21 to 27 it comes after the fact and rests on the test: the change was made before the rule allowed it, and it had no effect.
- **Addition (author's decision, 2026-12-31): two corrections in `src/`.** Written after campaigns 21 to 108 had been searched, except 37 and what it holds up, and before either correction was run on any data. Part b asks for this and for a test whose limits are fixed first.
  - **Why.** Two faults keep 3,464 stars unsearched: campaign 37 (2,000 stars), the rest of its field (up to 1,463, to be campaign 81) and one star of campaign 100.
  - **1. A broken file in the archive.** `hlsp_qlp_tess_ffi_s0057-0000000352319869_tess_v01_llc.fits` has 8,640 bytes instead of 656,760, at MAST and in the AWS copy (checked 2026-12-30, 08:03Z). `explore-bases` draws this star for a cotrending basis and stops at its file every time; `explore-fetch` records such a star as failed and goes on. **Correction:** the files named in `UNREADABLE_QLP_FILES` (`src/golge/cli.py`) are no candidates for a basis or its retention test. The list holds this one file. Another file joins it only if it is shown in the same way to be short at both sources, with a line here. For a CCD-sector without a listed file the draw is unchanged.
  - **2. A season without a transit fit.** For TIC 248781013 (campaign 100) `transitleastsquares` fits no transit at any period and returns "not a number" as the count of transits, and `search_season` stops on turning it into an integer. **Correction:** `search_season` returns None, "no periodic signal in this season", when that count is not finite. Every star that has a finished search had a finite count, or it would have stopped at the same line; so no finished result can change.
  - **The check** (`golge.validation.carryover`) allows these two changes by their exact text and nothing beside them.
  - **The test, and its limits.** (i) `scripts/p3_platform_equivalence.py` on its fixed development stars, once with the code of campaigns 65 to 108 (`a14e00a`) and once with the corrected code, on the same machine: every table must be **identical**, with no tolerance. (ii) Unit tests: the draw keeps every candidate when no listed file is among them; a finite count gives the same result as before; a count that is not finite gives None. If (i) or (ii) fails, the corrections are not used.
  - **Then:** campaign 37 is searched, the rest of its field as campaign 81 (`scripts/p4_rest_select.py`, as campaigns 65 to 108), and the one star of campaign 100, all with the corrected code. Their results are triaged with the same rules, and the reports name the code. No other star is searched again.
  - **Result (2026-12-31): the test passed, and the corrected code is in use (`bd58a1d`).** (i) The ten development stars, searched with `a14e00a` and with `bd58a1d` on the same machine: 60 files with 50 tables, identical with no tolerance. Left out are the run id, the run times and the hash of the configuration, which name the run; the hash differs because the table of campaign 81 was added. A first comparison had kept the id and the hash and so reported a difference. (ii) The unit tests pass.
  - **One departure from "no other star is searched again":** a new configuration hash makes every job of a campaign new, so campaign 100 searched all its 796 stars again and not only the one. Its reports with and without the corrections were compared: the 545 promoted events of the other 795 stars, both triages and the 2 survivors are identical in every column. TIC 248781013 has no promoted event.
