# Transit depths across products, and cross-product alias pruning

- Date: 2026-11-16
- Operator request of 2026-11-16, after the host 85 development case (`p3-host85-development-case.md`). This is decision 2 of the P3 plan: each product's crowding and dilution correction.
- Data: development stars only.
  - Pilot: 119 stars.
  - Benchmark: 95 stars, with the Hawthorn et al. 2024 duos, 8 hosts with an independent period, and 9 TOIs.
  - The ADR 0005 test stars hold QLP alone, so they give no ratio.
- Script: `scripts/p3_product_depths.py`. Outputs: `<data>/campaigns/benchmark/product_depths.json` and `product_transit_depths.parquet` (505 transit depths, 95 stars).

## Method

- **Per-transit depth, for every product present.** The central depth (within a quarter duration of mid-transit) is taken below a straight line fitted to the flux between 0.75 and max(3, 0.75 d / duration) durations away. Only quality-0 cadences of the normalized product flux are used, before any detrending or cotrending. Depths are kept only when above 3 sigma.
- **One count per transit.** A transit reached from two ephemerides (a Hawthorn tc and a period's epoch) counts once.
- **Intervals.** 2.5–97.5 % of 2,000 star-bootstrap resamples of the median.

## Ratios to TESS-SPOC PDCSAP

| Comparison | Transits (stars) | Median | 95 % interval |
|---|---|---|---|
| QLP < Sector 94 / TESS-SPOC, same transit and sector | 169 (88) | 1.014 | 0.990–1.022 |
| QLP < Sector 94 / the star's TESS-SPOC mean (other sectors) | 197 (88) | 1.006 | 0.992–1.023 |
| **QLP ≥ Sector 94 / the star's TESS-SPOC mean** | 6 (4) | **0.748** | **0.692–0.885** |
| QLP ≥ Sector 94 / the same star's QLP < Sector 94 mean | 6 (4) | 0.752 | 0.666–0.891 |
| Control: one QLP < Sector 94 sector / the same star's other QLP < Sector 94 sectors | 208 (77) | 0.997 | 0.984–1.000 (single-transit 16–84 %: 0.85–1.19) |
| **TGLC aperture_flux / TESS-SPOC, same transit and sector** | 66 (66) | **1.164** | **1.141–1.193** |
| QLP / TESS-SPOC flux scale, same sector, common variability (2-h bins, r ≥ 0.9) | 8 (6) | 1.072 | 1.023–1.124 |
| TGLC / TESS-SPOC flux scale, same sector | 0 | – | no star-sector reached r ≥ 0.9 |

No development star has TESS-SPOC data from Sector 94 on, so the QLP Sector 94+ ratio cannot be measured within a sector. It compares transits of the same planet across sectors, which the control shows to scatter by about ±17 % per transit, with no offset.

The QLP Sector 94+ transits:

| TIC | Sector | Depth | Ratio to the star's TESS-SPOC mean | Note |
|---|---|---|---|---|
| 124029677 | 98 | 4,689 ppm | 0.81 | |
| 333736132 | 100 | 13,465 ppm | 0.89 | |
| 404518509 | 97 | 674 ppm | 1.02 | |
| 404518509 | 97 | 422 ppm | 0.64 | |
| 466206508 | 94 | 7,825 ppm | 0.69 | host 85 |
| 466206508 | 103 | 6,805 ppm | 0.60 | host 85 |

All four stars are below 1 on average. Without host 85, which triggered the question, the three others give 0.81, 0.89 and 0.83 (the mean of 1.02 and 0.64).

## What the documentation says

The MAST pages of all three products refused the connection (certificate rejected). So these come from the papers on arXiv and the product file headers.

- **QLP from Sector 94: "QLP Data Release Notes 004" (Petitpas et al. 2026, arXiv:2603.22236 v1, 23 March 2026).**
  - QLP replaced its FIPHOT aperture photometry with TESS-Gaia (TGLC) photometry from Sector 94, with a single 3×3 pixel aperture for the main flux.
  - The paper says TGLC "forward models the FFIs with the effective point spread function (ePSF) to remove contamination". It calls the change "seamless for external users", and the files "fully compatible with previous QLP lightcurves".
  - It states no expected change in transit depth and does not mention a crowding or dilution keyword.
  - Our measurement does show a change, for these four stars. The paper's claim of compatibility concerns the file format and precision; it does not address depths.
- **TESS-SPOC** (fixture header). The FFI light curves carry CROWDSAP ("Ratio of target flux to total flux in op. ap.") and FLFRCSAP ("Frac. of target flux w/in the op. aperture"). PDCSAP_FLUX, the flux we read, is the SPOC flux that uses them. The SPOC documentation page itself was not read (MAST refused), so "PDCSAP is crowding-corrected" is UNVERIFIED here beyond the keywords.
- **TGLC (Han & Brandt 2023, AJ 165, 71; arXiv:2301.03704).**
  - Both the PSF flux and the aperture flux come from a decontaminated image: "we forward-model the FFI cutout with all stars except the target", then subtract it.
  - The aperture flux's level is scaled to the Gaia-predicted flux times the aperture's encircled fraction.
  - The paper acknowledges leftover contamination for faint targets and from variable neighbours. It reports "a percent-level discrepancy in transit depth" between TGLC light curves of one TOI.
  - Our 16 % deeper TGLC aperture_flux depths are consistent with over-subtracted neighbours or a level scaled below the true flux. Which of the two is not established.

## The pruning rule (pre-registered, `bcc736f`)

`configs/search.toml [aliases] product_depth_scale` and `golge.search.aliases`, before any gate search:

1. **Own product first.** When both events are in one product and that product's own light curve covers the epoch, the epoch is tested on it, unscaled. The search builds that light curve for the duo with the same injections, cleaning, cotrending, detrending and null variant (`golge.search.pipeline.own_product_coverage`).
2. **Otherwise, rescaled depth.** The required depth is the events' depth carried to the epoch's product. Each event depth is divided by its product's scale and multiplied by the epoch product's scale.
3. **Cross-product term.** When the epoch's product differs from the events', the duo test's term (`[duo] cross_product_depth_frac`, 0.1 × depth) joins the box sigma in quadrature.
4. **Scales.** TESS-SPOC 1.0, QLP < Sector 94 1.0, QLP ≥ Sector 94 0.692, TGLC 1.141. These are the ends of the intervals above that lower the expected depth, so an uncertain scale can cost pruning power but cannot remove a true alias.

Tests (`tests/unit/test_cross_product_pruning.py`, synthetic):
- **Host-85-like case.** Two TESS-SPOC events of 10,000 ppm and a QLP Sector 94+ epoch holding a 5,700 ppm transit at 200 s cadence. The old rule pruned the true alias; the new one keeps it.
- **Empty epoch.** An epoch with no transit still prunes.
- **Cross-product term alone.** At scale 1 the term alone keeps the alias, and removing the term prunes it.
- **Own product first.** The events' own product is preferred where it covers the epoch.

## Proposal (not applied; for the operator's decision)

**QLP Sector 94+ dilution.**
- The evidence points to QLP transit depths from Sector 94 on being about 25 % shallower than TESS-SPOC and than the same stars' earlier QLP: 0.748, 0.69–0.89, 4 of 4 stars below 1. That is consistent with flux from neighbours left in the TGLC-based QLP aperture flux.
- Possible correction: rescale QLP Sector 94+ normalized flux as f' = 1 − (1 − f) / s, with s = 0.748. This multiplies depths by 1.34 and noise by the same factor, so SNRs are unchanged.
- I do not recommend applying it yet:
  - it rests on 4 stars and 6 transits;
  - a single factor for every star is unlikely to be right if the cause is crowding, which varies star by star.
- Before any decision, a better measurement would use more planets or eclipsing binaries with transits both in QLP Sector 94+ and in TESS-SPOC. That needs stars outside the development set, so it is your call.
- Per star, the TIC contamination ratio could be tested as a predictor of the ratio.
- Until then, the pruning rule above uses the measured scale only to lower the expected depth.

**Also noted (no change).**
- **The duo consistency test.** It allows only 0.1 extra fractional depth between products. A true duo with one TESS-SPOC event and one QLP Sector 94+ event (ratio about 0.75), or with a TGLC event (about 1.16), may fail it and never form. That would lose a duo, not mis-prune one, which is the conservative direction for false alarms.
- **TGLC aperture_flux reads about 16 % deeper than TESS-SPOC (66 stars).** TGLC is the faint-star product, so its depths, and radii from them, carry that bias until it is understood.

## Alias development check after the rule (information only)

The benchmark's stored light curves were searched again with the rule (`golge benchmark --search-only`, code `11c694e`, `scripts/p3_alias_xprod.sh`) and the alias check rerun. The earlier outputs are kept in `<data>/campaigns/benchmark/stages/p3_before_xprod`.

| Host | Literature period (source) | Before: true alias, surviving | After: true alias, surviving | True alias pruned by |
|---|---|---|---|---|
| 85 | 75.125 d (TOI 5542.01), n = 5 | pruned, 1 of 18 | **survives**, 2 of 18 | Sector 103, then none |
| 25 | 20.330 d (archive TOI-5153 b), n = 36 | survives, 13 of 36 | survives, 17 of 36 | – |
| 25 | 20.911 d (TOI 5153.01), n = 35 | pruned, 13 of 36 | pruned, 17 of 36 | Sector 98 (3 epochs), unchanged |

- Over all Hawthorn hosts with an independent period and a found duo, the true alias survives in 6 of 7 (5 of 7 before).
- Surviving aliases rose from 109 to 119: the rule costs some pruning power, as expected.
- For host 25, the TOI period (20.911 d) and the archive period (20.330 d) differ. The archive's alias survives. The TOI's is still pruned, by three Sector 98 epochs that the rule does not change.
