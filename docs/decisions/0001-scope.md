# 0001. Scientific scope and niche

- Status: Accepted
- Date: 2026-11-02
- Author: Mehmet Gümüş

## Context

TESS has observed most of the sky more than once, often in cycles years apart. A long-period transiting companion (P > 20 d) of a star observed only in full-frame images (FFIs) can appear as a single transit in one sector, or as one transit in an early sector and one in a sector observed years later (a duo-transit). Per-sector and few-sector automated searches handle these cases poorly. The long baseline restricts the period to a discrete set of aliases.

This niche is not empty:

- Hawthorn et al. (2024) already searched Year 1 / Year 3 duotransits in SPOC FFI light curves for hosts with 8 < Tmag < 14. They report 85 candidates, of which 60 were new. Yield predictions for single and duo transits in the extended mission exist (Rodel et al. 2024).
- The QLP and SPOC teams also search FFI light curves and issue TOIs from them.

Facts checked on 2026-11-02 that shape this decision:

- **QLP photometry.** QLP light curves from Sector 94 onward use TGLC photometry, replacing the earlier FIPHOT method (MIT TESS Science Office 2026, QLP Data Release Notes 004). For those sectors QLP and TGLC are not independent measurements.
- **Gaia DR4.** It is scheduled for 2 December 2026 (ESA Gaia news, announced 7 May 2026). The TIC v8.2 is built on Gaia DR2 (Stassun et al. 2019; Paegert et al. 2021).
- **TESS mission status.** TESS is in its third extended mission (planned September 2025 to September 2028). Cycle 9 observations run from September 2026 to September 2027, so baselines including Cycles 5 to 8 exist for much of the sky.
- **Dependency conflict.** On Python 3.12, `triceratops` 1.1.0 requires numpy < 2 and scipy < 1.14, while the rest of the stack supports numpy 2.

## Decision

### Contribution

GÖLGE targets the part of the single and duo-transit niche that earlier searches did not cover:

1. hosts with 13.5 <= Tmag <= 16;
2. K and M dwarfs;
3. baselines that include Cycles 5 to 8;
4. stars outside prior search samples, as recorded by the literature catalogs listed in `configs/literature_catalogs.toml`.

Published single and duo candidate lists, starting with Hawthorn et al. (2024), join the novelty cross-match from Phase 2 on. That way the search is scored against them early, not first compared at the dossier stage.

### Target definition

A target is FFI-only if MAST reports no 2-min or 20-s target data for it in any sector at the time of selection. The query date is recorded with the selection.

### Out of scope

- radial-velocity work;
- claiming confirmed planets, or statistically validating our detections;
- full-sky brute-force searches; campaigns cover 10k to 50k stars on one workstation;
- automated submission to ExoFOP-TESS (the author submits by hand).

### Vocabulary

The stages are signal, TCE, candidate and vetted candidate. Our detections are never called planets. Outputs of the anomaly module are anomalies.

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

- The candidate yield per star is expected to be low. Faint hosts limit sensitivity to large companions, and completeness maps from injection-recovery are needed to interpret any result.
- A literature catalog loader is required in Phase 2, earlier than the rest of the novelty tooling.
- Single and duo events need vetting and fitting methods that do not assume a known period:
  - FPPs are computed for each surviving alias.
  - The period posterior combines per-alias fits.
  - Both get their own ADRs in Phases 4 and 5.
- A second environment adds maintenance cost, but keeps the main stack on current numpy.
- Until the gate passes, the pipeline produces TCEs and diagnostics only.

## References

Each entry shows its verification status as of 2026-11-02.

- Hawthorn, F., et al. 2024, MNRAS, 528, 1841. Duotransit candidates from TESS Year 1 and Year 3. Verified: publisher page.
- Kunimoto, M., et al. 2025, AJ, 170, 280, doi:10.3847/1538-3881/ae070a. LEO-Vetter. Verified via Crossref DOI record; ADS check pending (author).
- MIT TESS Science Office 2026, QLP Data Release Notes 004: TESS-Gaia Light Curve Photometry Implementation, arXiv:2603.22236. Verified: arXiv.
- Paegert et al. 2021, arXiv:2108.04778. TESS Input Catalog versions 8.1 and 8.2. Verified: arXiv and ADS abstract.
- Huang, C. X., et al. 2020, RNAAS, 4, 204, and 4, 206. QLP photometry, parts I and II. Verified: ADS.
- Caldwell, D. A., et al. 2020, RNAAS, 4, 201. TESS-SPOC FFI target products. Verified: ADS.
- Han, T., & Brandt, T. D. 2023, AJ, 165, 71. TGLC. Verified: ADS.
- Osborn, H. P., et al. 2016, MNRAS, 457, 2273. Single-transit period estimation. Verified: institutional repository.
- Lindegren, L. 2018, Gaia technical note GAIA-C3-TN-LU-LL-124. RUWE. Landing page verified; exact document number UNVERIFIED.
- Rodel et al. 2024, arXiv:2402.07800. Single and duo-transit yield predictions. arXiv listing seen; author list and journal UNVERIFIED.
- Stassun, K. G., et al. 2019, AJ, 158, 138. UNVERIFIED.
- Lindegren, L., et al. 2021, A&A, 649, A2. UNVERIFIED.
- ESA Gaia mission news, Gaia DR4 release date announcement, 7 May 2026. Verified: ESA news page.
