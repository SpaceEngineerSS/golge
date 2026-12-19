# 0003. Photometry strategy

- Status: Accepted
- Date: 2026-11-03
- Author: Mehmet Gümüş

## Context

The Phase 1b pilot (`docs/reports/p1b-coverage.md`) measured which published light-curve products cover 100 FFI-only stars with 10 <= Tmag <= 16 and multi-year baselines.

- **QLP stops at T = 13.5.** The QLP readme describes "a magnitude limited (TESS magnitude < 13.5) set of stars". No pilot star fainter than 13.5 has a QLP light curve.
- **TESS-SPOC selects Tmag <= 13.5** (plus bright-H and nearby stars, per the TESS-SPOC readme). One pilot star fainter than 12 has one.
- **TGLC is the only product for faint stars, and it ends at Sector 55.** Target lists exist for Sectors 1-55 only. No pilot star has TGLC data after Sector 49.
- **TGLC Sectors 12-55 are reachable only through the target lists.** The TGLC HLSP page says they "are not yet available via the MAST Portal, API, or astroquery". The pilot found them in the official per-sector target lists.
- **Faint stars therefore have no published light curves from Cycles 5-8.** That rules out the cross-year baselines ADR 0001 names as the project's contribution.
  - With TGLC including the target lists, 32 of 60 faint pilot stars have a cross-year pair.
  - Under the tightened novelty axis 3, which requires light curves in both sectors and at least one sector outside the sectors Hawthorn et al. used, only 3 of those 60 stars qualify.
- **AWS holds the Sector 12-55 files.** An anonymous listing of the AWS Open Data bucket (`https://stpubdata.s3.amazonaws.com/?list-type=2&prefix=mast/hlsp/tglc/&delimiter=/`, 2026-11-03) shows prefixes `s0001/` to `s0055/`, plus `download_scripts/` and `target_lists/`.
  - Sample listings returned light-curve files under `s0012/`, `s0036/` and `s0055/`.
  - The Sector 36 file of pilot star TIC 36226729 is present: `mast/hlsp/tglc/s0036/cam2-ccd1/0054/1182/7812/8165/hlsp_tglc_tess_ffi_gaiaid-5411827812816596992-s0036-cam2-ccd1_tess_v1_llc.fits`.
  - No credentials were needed.

## Decision

### (a) Phases 2 and 3 use the existing HLSPs

- For Tmag < 13.5: QLP and TESS-SPOC, in every sector they cover, including Cycles 5-8.
- For 13.5 <= Tmag <= 16: TGLC HLSPs, which limits faint-star baselines to Years 1-4 (Sectors 1-55).
- TGLC files for Sectors 12-55 are located through the official per-sector download scripts. MAST also publishes these at `mast/hlsp/tglc/download_scripts/` on AWS. File paths are never constructed by the pipeline. The files are fetched from the URLs in those scripts; the AWS copy is a documented alternative, reachable over HTTPS with no account.
- Missing TGLC uncertainties are estimated from point-to-point scatter (Han & Brandt 2023, Eq. 5). Every cadence records `flux_err_method`.

### (b) Phase 3b produces faint-star photometry for later sectors

After Phase 3, a new Phase 3b extracts light curves for faint stars (13.5 <= Tmag <= 16) in sectors without TGLC HLSPs, starting with Sectors 56 and later. It runs the official open-source `tglc` package (Han & Brandt 2023) on TESScut cutouts.

This ADR justifies a **third isolated uv environment**, `envs/tglc/`, as CONVENTIONS.md requires. It is called through a subprocess bridge with a versioned file schema, like `envs/triceratops/`.

Findings that support this decision (repository https://github.com/TeHanHunter/TESS_Gaia_Light_Curve, branch `main`, and PyPI, read 2026-11-03):

- **Version.** `tglc` 0.8.1 (PyPI 2026-09-19; `__version__ = "0.8.1"` on `main`). Processing convention `PROCVER=spoc-0.8.0`.
- **Licence.** MIT ("Copyright (c) 2022 Te Han"). Compatible with GÖLGE's licence (BSD-3-Clause when written; MIT since 2026-12-19), since the package is installed, not vendored.
- **Sectors after 55.**
  - `tglc/ffi_cut.py` requests cutouts with `astroquery.mast.Tesscut.get_cutouts(..., sector=sector)` and has no sector limit.
  - The usage documentation gives `sector=56` as its example.
  - The code's progress message says "later sectors with 200s cadence can take ~20 minutes".
- **200 s cadence.**
  - With `ffi="SPOC"`, the documented "recommended public workflow", the flux is read from the cutout's calibrated `FLUX` column, with times and cadence numbers taken from the cutout. Nothing depends on the cadence.
  - The `ffi="TICA"` path divides by a hard-coded `200 * 0.8 * 0.99`, which assumes 200 s exposures. The authors call it "experimental". Phase 3b uses `ffi="SPOC"` only.
- **Dependency pins.**
  - Pins: `numpy>=1.23,<2.0`, `astropy>=6.1,<6.2`, `astroquery==0.4.7`, `wotan~=1.9`, `scipy>=1.10,<2.0`; Python 3.10-3.12.
  - These conflict with the main environment: numpy 2.5, astropy 8.0, astroquery 0.4.11, wotan 2.0.
  - They resolve on their own for Python 3.12 on both Windows and Linux, to numpy 1.26.4, astropy 6.1.7, astroquery 0.4.7, scipy 1.17.1 and wotan 1.10.

Conditions and limitations Phase 3b must handle:

- **Not yet tested.** No extraction has been run here yet. The first Phase 3b task is one faint pilot star in one 200 s sector, end to end.
- **Version mismatch with MAST.** Version 0.8.0 corrected "an error in the subpixel coordinate mapping used for bilinear interpolation" (tglc CHANGELOG). The MAST HLSPs were produced before that, so comparisons with them compare different processing versions.
- **Depth bias.** The tglc 1.0 roadmap (`docs/release_1_0_0.md`) reports that a 1% synthetic transit in a sparse 12-star field is recovered as 0.83% (aperture) and 0.74% (PSF). The bias largely disappears in more populated fields. Depth recovery must be measured, not assumed.
- **Uncertainties.** tglc's header error keywords are "header scatter statistics", not "independently propagated per-cadence measurement uncertainties" (tglc `docs/usage.rst`). The `flux_err_method` labels apply to our output as well.
- **Other pins and defaults.**
  - The pinned astroquery 0.4.7 predates the main environment's 0.4.11, so TESScut compatibility is checked in the first test.
  - Cutouts are limited to under 100 pixels on the ordinary TESScut path.
  - tglc queries Gaia DR3 at the ESA archive by default, with a configurable mirror (`gaia_tap_server`). Phase 3b passes the endpoint from `configs/endpoints.toml`.

### Validation plan for Phase 3b

Our extraction is compared with the TGLC HLSPs in sectors where both exist, star by star. All thresholds go in `configs/photometry_validation.toml`, each with its rationale; that file is written in Phase 3b, before any comparison is run.

1. **Precision.** The RMS ratio of our light curve to the HLSP one, each measured with the same point-to-point estimator. Threshold: an upper bound on the median ratio, and on the fraction of stars above a limit.
2. **Depth recovery.** Inject synthetic transits (labelled synthetic) into the pixel data or into both light curves, and compare recovered with injected depth. Threshold: a bound on the median depth ratio and on its scatter. Because of the known sparse-field bias, the bound is also checked by field density.
3. **Flux correlation.** The Pearson correlation of the two normalised, quality-masked light curves of each star. Threshold: a lower bound on the median correlation. Low correlation is only expected for quiet stars, whose variance is mostly noise, so the bound applies to stars above a variability floor.

The 0.8.0 interpolation correction means some disagreement with the HLSPs is expected. If a threshold fails, injection-recovery on our own extraction decides, not agreement with the HLSP.

## Consequences

- Until Phase 3b passes validation, the faint axis supports Year 1-4 baselines only. Most faint stars are not new ground on axis 3.
- Phase 2 needs a TGLC bulk-access path for Sectors 12-55, based on the official download scripts.
- A third environment adds maintenance; it is the only way to run tglc next to a numpy 2 main stack.
- TESScut extraction for 200 s sectors is slow (tglc's own estimate is about 20 minutes per request), so Phase 3b is a sampled campaign before it is a full one.

## References

- Han, T., & Brandt, T. D. 2023, AJ, 165, 71, doi:10.3847/1538-3881/acaaa7. Verified: Crossref DOI record (ADR 0001). Equation 5 read in the arXiv:2301.03704 full text.
- tglc package, https://github.com/TeHanHunter/TESS_Gaia_Light_Curve, version 0.8.1. Verified: repository files and PyPI metadata, 2026-11-03.
- MAST TGLC HLSP page, https://archive.stsci.edu/hlsp/tglc. Verified: page text, 2026-11-02.
- AWS Open Data, bucket `stpubdata`, prefix `mast/hlsp/tglc/`. Verified: anonymous listing, 2026-11-03.
