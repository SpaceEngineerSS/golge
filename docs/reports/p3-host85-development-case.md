# Host 85: why the true alias is pruned (development case, information only)

- Date: 2026-11-16
- Star: benchmark host 85, TIC 466206508, TOI 5542.01 (CP), literature period 75.1247 d
- Inputs:
  - the benchmark search after the t0_err inflation (`<data>/campaigns/benchmark/search/observed`);
  - its light-curve tables;
  - the inspection script, kept outside the repository: it rebuilds the search pass and calls `golge.search.aliases.epoch_outcomes` as the search does.
- Operator instruction: inspect it and report; change nothing because of it. The blind check is the gate's duo-containment test on fold 0.

## The duo and the alias

The duo TCE pairs the two TESS-SPOC events (search-pass depth, duration 7.45 h for both):

| Event | Sector | Cadence | Depth |
|---|---|---|---|
| 1679.357 BTJD | 13 | 1800 s | 10,065 ppm |
| 2054.961 BTJD | 27 | 600 s | 10,243 ppm |

The gap is 375.60 d, so the alias n = 5 is 75.1206 d (literature 75.1247 d).

Timing errors after inflation:
- Sector 13: 1.52 h (factor 1.627);
- Sector 27: 0.93 h (factor 1.0).

## The epoch that prunes it

The alias n = 5 has two constrained predicted epochs:

| m | Predicted time | Sector, product | sigma_m | Outcome |
|---|---|---|---|---|
| 29 | 3857.856 | 94, QLP 200 s | 9.1 h | allows (a 24,000 ppm box nearby, not the transit's shape) |
| 33 | 4158.339 | 103, QLP 200 s, camera 3 CCD 1 | 10.5 h | **prunes** |

At m = 33 the pruning test is:
- **Event depth.** It is set by the TESS-SPOC events: 10,154 ppm. The test needs a box reaching 75 % of it: 7,616 ppm.
- **Box found.**
  - The deepest box in the ±3 sigma_m window measures 5,651 ppm.
  - It sits at 4158.457, which is 0.003 d from the literature ephemeris's prediction (4158.47) and 0.12 d (2.8 h) from our alias's prediction.
  - The box holds 134 points: full coverage.
- **Noise.** It is taken from the whole light curve: sigma_w 2,138 ppm, sigma_r 276 ppm, so sigma = 332 ppm for the box.
- **Reach.** 5,651 + 3 × 332 = 6,647 ppm, short of 7,616. The epoch prunes.

## What the data show

- **Timing is not the cause.** The transit is where the literature period puts it, well inside our ±31 h window (3 sigma_m).
- **Coverage is not the cause.** Sector 103 covers the transit fully at 200 s cadence.
- **Cotrending.** None of this star's sectors is cotrended: its CCD-sectors have no basis. The Sector 94 and 103 QLP data are uncotrended.
- **Depth is the cause.** Raw normalized flux, median within ±0.1 d of the literature epoch against 0.3–1.0 d outside it:

| Product | Sector | Depth |
|---|---|---|
| QLP | 13 | 11,621 ppm |
| QLP | 27 | 11,173 ppm |
| QLP | 94 | 8,320 ppm |
| QLP | 103 | 8,306 ppm |
| TESS-SPOC | 13 | 10,766 ppm |
| TESS-SPOC | 27 | 11,022 ppm |

  - QLP agrees with TESS-SPOC in Sectors 13 and 27. It is about 25 % shallower in Sectors 94 and 103.
  - QLP moved to TGLC photometry from Sector 94 (`configs/products.toml`; Petitpas et al. 2026). A different aperture or dilution correction there would explain the step. That cause is UNVERIFIED.
  - The search-pass box then measures 5,651 ppm in Sector 103. That is 68 % of the raw central depth, against about 93 % for the TESS-SPOC events with the same 7.45 h box. Detrending of the noisier, uncotrended QLP data and the box shape together take the rest.
- **The pruning test has no cross-product depth allowance.** It compares a QLP box with a depth measured in TESS-SPOC, at the fixed depth_tolerance of 0.25. The duo consistency test allows `cross_product_depth_frac` (0.1) extra for events in different products; the pruning does not.

## Status

Nothing was changed. The case points at a QLP depth step from Sector 94 on, and at a cross-product depth comparison in alias pruning. Whether either needs a rule is for the operator, after the fold 0 gate, whose duo-containment test is the blind check.
