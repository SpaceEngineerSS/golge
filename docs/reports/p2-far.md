# Phase 2: false-alarm rates and detection thresholds

Date: 2026-11-03. Campaign: pilot, 89 searchable stars. 11 of the 100 selected stars (Tmag 13.6-15.7) have no QLP, TESS-SPOC or TGLC light curve. Every null realization is synthetic by construction.

This is the baseline on the Phase 2 pipeline. ADR 0004 (proposed) must improve on it.

## Pipeline measured

- **Detrending:** per-duration windows with k per product (TESS-SPOC 4, QLP 10, TGLC 12), floor 0.5 d, cap 3.4 d. Detections are re-measured on a masked detrend (`docs/reports/p2-window-benchmark.md`).
- **Cleaning,** in `configs/detrend.toml`:
  - the QLP stray-light bit (2048);
  - a symmetric single-cadence outlier cut;
  - a two-cadence minimum trial duration;
  - the time-clustering veto at 0.5 d bins with N = 5 (`configs/search.toml [veto]`).
- **Null families** (`golge.search.null`):
  - `shuffle`: orbits put in random order and rolled within each sector;
  - `inverted`: the same rearrangement of 2 - f.
- **Realizations:** 125 per star and family; 12 per star and family for the periodic search.
- **Star-equivalents:** TESS-SPOC 2000 (16 stars), QLP 4125 (33), TGLC 6250 (50); periodic 1068 per family.
- **Target:** 0.01 false single events per star, shared equally among products. With 1.11 products per star, that is 0.00899 per product star-equivalent.
- **Adopted curve:** the larger of the two families at every threshold.
- **Intervals:** exact Poisson and star-bootstrap, both 95%. Realizations of one star share its noise, so the bootstrap interval is the honest one for a population of stars.
- **Files:**
  - `far_single.parquet` sha256 `be571b2cda10ad2cac06847658578cdca557c5fdf639de53d1079e17b55eaf8b`
  - `far_periodic.parquet` sha256 `cd753eef62771d19bb65622d48fb20726353ca153b92dd7871be111dcd41b2c7`
  - `far_duo.parquet` sha256 `f64003fa022db35f02048ed98016f533e83486a9e24b383015c671623e4951dc`
- **Provenance.** The curves were produced by `golge far --analyse-only` through the output consistency check (`golge.campaign.consistency`, commit `c62ba70`).
  - 176 per-star outputs come from the final run (config hash `cdab17b40818...`, started 17:39Z). Run IDs were not yet recorded, so they show as "unrecorded".
  - A superseded run, started 16:55Z and not stopped, overwrote TIC 31604223 in both families. Both jobs were rerun with the final run's seeds, realizations and masked-pass floor (commit `5ed61f0`).
  - The rerun's outputs are the one documented exception in `configs/run_overrides.toml`.
  - The checked curves are byte-identical to those of the first analysis: the same three sha256 values above. The rerun reproduced the final run's outputs for that star exactly.
  - Since then, every writing command takes a run lock (commit `69a52a6`).

## Single-event FAR per star-equivalent: rate [star-bootstrap 95%]

| Product | Family | SNR 9 | SNR 12 | SNR 15 | SNR 20 | SNR 30 | SNR 40 |
|---|---|---|---|---|---|---|---|
| TESS-SPOC | shuffle | 0.028 [0-0.082] | 0.001 [0-0.003] | 0 | 0 | 0 | 0 |
| TESS-SPOC | inverted | 0.123 [0-0.307] | 0 | 0 | 0 | 0 | 0 |
| QLP | shuffle | 7.13 [3.86-11.1] | 5.02 [2.48-8.14] | 4.10 [1.91-6.85] | 3.12 [1.34-5.36] | 2.25 [0.77-4.11] | 1.77 [0.55-3.43] |
| QLP | inverted | 6.75 [3.12-11.5] | 5.01 [2.07-8.86] | 3.95 [1.51-7.10] | 2.83 [1.02-5.09] | 1.71 [0.49-3.26] | 1.20 [0.31-2.37] |
| TGLC | shuffle | 1.10 [0.29-2.52] | 0.78 [0.09-2.04] | 0.66 [0.05-1.79] | 0.53 [0.01-1.50] | 0.38 [0-1.14] | 0.31 [0-0.92] |
| TGLC | inverted | 0.86 [0.07-2.25] | 0.73 [0.02-2.05] | 0.68 [0.02-1.95] | 0.59 [0-1.75] | 0.51 [0-1.53] | 0.46 [0-1.39] |

- **TESS-SPOC** meets the target at SNR 11.2. There the adopted rate is 0.0030, Poisson 0.0011-0.0065, bootstrap 0-0.0090.
- **QLP and TGLC do not meet the target at any SNR up to 40.**
- **The rates are concentrated in a few stars:**
  - TGLC: TIC 241006903 (Tmag 15.6) gives 93% of TGLC null events at SNR >= 20. This is the star whose Sector 18 TGLC data held a 61,000% spike in the first run. Without it, TGLC meets the target at SNR 28.3, with rates 0.165 at SNR 12 and 0.053 at SNR 20.
  - QLP: the five south-pole stars give 78% of QLP null events at SNR >= 20. Without them QLP still does not meet the target: 1.65 at SNR 12 and 0.77 at SNR 20. This matches the widespread common-mode signal in QLP `SAP_FLUX` (below).

## Periodic FAR per star: rate [Poisson; star-bootstrap]

| Family | SDE 12 | SDE 15 | SDE 20 | SDE 23.4 | SDE 25 | SDE 30 |
|---|---|---|---|---|---|---|
| shuffle | 0.108 [0.089-0.129; 0.052-0.176] | 0.051 | 0.012 | 0.0037 [0.0010-0.0096; 0-0.0084] | 0.0019 | 0 |
| inverted | 0.129 [0.109-0.153; 0.058-0.223] | 0.067 | 0.015 | 0.0084 [0.0039-0.0160; 0.0009-0.0197] | 0.0066 | 0.0009 |

The periodic search meets 0.01 per star at SDE 23.4. That is more than twice the white-noise value of about 9 from Hippke & Heller (2019), which is recorded for comparison only.

## Duo FAR per star-equivalent

These are consistency-passing pairs of null events in different seasons. Alias pruning is not applied.

| Family | SNR 9 | SNR 12 | SNR 15 | SNR 20 |
|---|---|---|---|---|
| shuffle | 0.50 [0.16-0.94] | 0.16 [0.02-0.35] | 0.077 [0.003-0.17] | 0.028 [0-0.072] |
| inverted | 0.97 [0.22-2.06] | 0.48 [0.10-1.05] | 0.26 [0.02-0.58] | 0.11 [0.005-0.25] |

- **The duo FAR is not far below target.** At equal SNR it is of the same order as the single-event rate for QLP and TGLC.
- **So the trade-off case of the P2 instructions does not apply:** a high single-event threshold is not offset by a low duo FAR. No new single-event target is proposed on that ground.

## Duo FAR per product

Null duos that pass all pairing and consistency tests, per star-equivalent of the product. A pair counts for a product when both events are in it.

| Product | Family | SNR 12 | SNR 20 | SNR 40 |
|---|---|---|---|---|
| TESS-SPOC (2000) | both | 0 (Poisson upper 0.0018) | 0 (0.0018) | 0 (0.0018) |
| QLP (4125) | shuffle | 0.428 [boot 0.074-0.949] | 0.076 [0-0.180] | 0.029 [0-0.086] |
| QLP (4125) | inverted | 1.307 [0.226-2.735] | 0.286 [0.014-0.626] | 0.022 [0-0.058] |
| TGLC (6250) | shuffle | 0.0002 (1 pair; Poisson 0-0.0009) | 0 (0.0006) | 0 (0.0006) |
| TGLC (6250) | inverted | 0 (0.0006) | 0 (0.0006) | 0 (0.0006) |
| Cross-product (1250) | both | 0 (0.0030) | 0 (0.0030) | 0 (0.0030) |

- **TGLC is the trade-off case.** Its single-event FAR does not meet the target at any SNR up to 40, but its duo FAR is already below 0.01 per star at SNR 12.
  - TGLC data end at Sector 55, so false TGLC events seldom fall in two seasons and pass the consistency tests.
  - On these numbers the TGLC single-event threshold could be set at the duo level. Changing the target is left to the author.
- **QLP's duo FAR stays above target at SNR 20.** It approaches the target at SNR 40.
- Table: `far_duo_by_product.parquet`, from `scripts/p2_far_extras.py`, through the check.

## TIC 241006903 (TGLC) inspection

- **Data.** TGLC light curves for Sectors 17 and 18 only, 1800 s cadence, Tmag 15.6, Teff 5600 K.
  - It gives 93% of TGLC null events at SNR >= 20, all in Sector 18, 2-3 cadences long, with apparent depths of 680-1000%.
  - Figure: `docs/reports/figures/p2-tic241006903.png` (`scripts/p2_inspect_star.py`).
- **Defect.** In the first orbit of Sector 18 the cadences that pass every mask have normalised flux near 0, and 15.6% of them are <= 0.
  - The masked stray-light cadences (TGLC flag) reach -6 to -7.7.
  - Dividing by a trend near zero sends the detrended residuals up to about 770, and the null events come from those residuals.
- **Neighbours** (TIC, within 63 arcsec):
  - a Tmag 10.8 star at 21.6 arcsec, about one TESS pixel;
  - six more stars brighter than the target;
  - in all, the neighbours within 42 arcsec are 119 times the target's flux.
  - The PSF deblending leaves the target's flux near zero or negative. This is a photometry defect, not the star.
- **Candidate rule** (not applied). Drop a segment when more than 0.5% of its good cadences have normalised flux <= 0; such a dip is impossible for a star.
  - It flags six pilot segments: five TGLC Sector 18 segments in this crowded field, including this star, and TIC 36326033 Sector 9.
  - With it the TGLC FAR becomes 0.161 (SNR 12), 0.052 (SNR 20) and 0.0032 (SNR 30). TGLC then meets the target at SNR 28.3 (bootstrap 0-0.023 there), instead of never.
  - An alternative star-level rule would use the TIC contamination ratio; it is not cached in the pilot tables.

## FAR with candidate cuts (no cut applied)

The cross-star flag (`golge star-flags`, Spearman |r| >= 0.4) and the beta metric (Winn et al. 2008, Eq. 2, on 6-12 h bins):

| Product | Cut | Stars kept (removed) | Rate at SNR 12 | Rate at SNR 20 | Threshold meeting target |
|---|---|---|---|---|---|
| TESS-SPOC | none | 16 (0) | 0.0010 | 0 | 11.2 |
| TESS-SPOC | flag | 10 (6) | 0 | 0 | 11.2 |
| TESS-SPOC | beta > 2 | 12 (4) | 0.0013 | 0 | 11.2 |
| QLP | none | 33 (0) | 5.02 | 3.12 | not reached |
| QLP | flag | 14 (19) | 3.93 | 2.22 | not reached |
| QLP | beta > 3 | 21 (12) | 3.22 | 1.89 | not reached |
| QLP | beta > 2 | 11 (22) | 1.39 | 0.94 | not reached |
| QLP | beta > 1.5 | 3 (30) | 0.49 | 0.061 | 27.3 |
| TGLC | none | 50 (0) | 0.78 | 0.59 | not reached |
| TGLC | beta > 3 | 48 (2) | 0.81 | 0.62 | not reached |
| TGLC | beta > 2 | 37 (13) | 0.12 | 0.042 | 27.8 |
| TGLC | beta > 1.5 | 22 (28) | 0.11 | 0.024 | 21.1 |

The flag is star-level, so it also removes TESS-SPOC sectors of stars flagged on QLP. The full table is in `far_variability_cuts.parquet`.

## Diagnostics behind the QLP result

- **The south-pole stars.** Five QLP stars within 0.26° on camera 4, CCD 2 (RA 90°, Dec -66.6°, Sectors 61-69 and 87-96):
  - per-sector noise of 0.4-1.1% at Tmag 12.5-13.4;
  - weak periodogram peaks (power <= 0.01) at the same periods (about 44, 52 and 60 h) in every star;
  - 6 h residuals correlated between stars at 0.50-0.72 (pooled).
  - This is a shared QLP systematic, not stellar variability.
- **The shared signal is widespread.** 19 of the 31 testable QLP stars carry the cross-star flag, and the median per-sector rank |r| is 0.41.
- **SPOC CBVs do not remove it.** FFI CBVs were used for Sectors 61-69 and 2-min CBVs for 87-96, where FFI CBVs do not exist.
  - Beta fell from 2.2-4.7 to 2.0-3.7; robust scatter and the cross-star correlation were unchanged (median |r| 0.23).
  - Cotrending costs little depth: search-pass retention with the fit was within about 0.07 of the benchmark, and masked-fit retention was 0.97-1.02.
  - See `scripts/p2_cbv_test.py`. This motivates ADR 0004.
- **Veto cost at 0.5 d bins:**
  - data removed: 3.7% (QLP), 2.7% (TESS-SPOC), 4.5% (TGLC);
  - 12 h injected transits losing half their span: 3.5%, 2.7% and 5.0%.
- **Sensitivity proxy** (`scripts/p2_variability.py depth-floor`): median companion radius reaching SNR 7 for a 12 h transit, with TIC radii (5 stars without a radius use 1 R_sun):
  - TESS-SPOC FGK: 6.4 R_earth;
  - QLP FGK: 12.1 R_earth;
  - TGLC FGK: 26 R_earth;
  - TGLC M (3 stars): 9.7 R_earth.

## Thresholds (decided 2026-11-03)

These are recorded in `configs/search.toml` with the curve hashes (commit `06b4eae`).

| Statistic | Threshold | Status | Adopted rate at threshold |
|---|---|---|---|
| Single, TESS-SPOC | SNR 11.2 | calibrated | 0.0030 per star-equivalent (Poisson 0.0011-0.0065; bootstrap 0-0.0090) |
| Single, QLP | SNR 20 | provisional, target not met | 3.12 per star-equivalent |
| Single, TGLC | SNR 20 | provisional, target not met | 0.59 per star-equivalent |
| Periodic | SDE 23.4 | calibrated | 0.0084 per star (Poisson 0.0039-0.0160; bootstrap 0.0009-0.0197) |

- **Detection floor.** Every event at or above SNR 11.2, the lowest calibrated threshold, gets the masked pass and is recorded together with every duo candidate, so results can be rescored at any higher threshold without a new search.
- **Baseline.** These are the Phase 2 baseline values. ADR 0004 (ensemble cotrending for QLP) must improve on them before the Phase 3 gate.
