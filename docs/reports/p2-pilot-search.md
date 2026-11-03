# Phase 2: pilot search, resume test and benchmark

Date: 2026-11-03.

Pipeline: the Phase 2 baseline, with the thresholds of `configs/search.toml` (commit `06b4eae`):
- TESS-SPOC SNR 11.2, calibrated;
- QLP and TGLC SNR 20, provisional, target not met;
- periodic SDE 23.4.

Every number here comes from outputs that passed the consistency check (`golge.campaign.consistency`). No TCE here is a claim about any object: TCEs are threshold crossings pending vetting (Phase 4).

## Pilot search

- **Stars searched: 89.** 11 of the 100 selected stars (Tmag 13.6-15.7) have no QLP, TESS-SPOC or TGLC light curve.
- **Run:** config hash `1efc9179d9a7...`, one run ID `20261103T201012Z-9fdf607c` over two attempts. Summary from `scripts/p2_campaign_summary.py`.

| Tmag bin | Stars | Single TCEs | Duo TCEs | Periodic TCEs | Stars with a single TCE | Detections (SNR >= 11.2) | Duo candidates |
|---|---|---|---|---|---|---|---|
| 10.0-12.0 | 20 | 15 | 0 | 0 | 6 | 29 | 0 |
| 12.0-13.5 | 20 | 98 | 2 | 1 | 9 | 160 | 31 |
| 13.5-14.5 | 16 | 0 | 0 | 0 | 0 | 4 | 1 |
| 14.5-15.5 | 16 | 3 | 0 | 0 | 3 | 6 | 0 |
| 15.5-16.0 | 17 | 23 | 0 | 0 | 1 | 33 | 0 |
| all | 89 | 139 | 2 | 1 | 19 | 232 | 32 |

- **Concentration.** The 12.0-13.5 bin holds the QLP stars, including the five south-pole stars with the shared systematic (`docs/reports/p2-far.md`).
- **The 15.5-16.0 bin.** All 23 of its single TCEs come from TIC 241006903, whose Sector 18 TGLC photometry is defective.
- **Interpretation.** These counts mostly measure the false-alarm levels reported for QLP and TGLC, not astrophysical signals.

### Wall time per star and step (seconds, 2 workers)

| Step | Mean | Median | 90% | Max |
|---|---|---|---|---|
| Detrend (all windows) | 0.52 | 0.14 | 1.17 | 3.74 |
| Single-event search | 0.06 | 0.03 | 0.13 | 0.34 |
| Periodic (TLS and BLS per season) | 2.89 | 0.98 | 3.14 | 36.16 |
| Masked pass | 0.02 | 0.00 | 0.04 | 0.46 |
| Duo, aliases, writing | 0.08 | 0.03 | 0.07 | 2.05 |
| Total | 3.57 | 1.39 | 4.16 | 40.89 |

- **Totals.** 318 CPU-side seconds for 89 stars. The fetch for the pilot took 1661 s; the false-alarm run (125 realizations per star and family) took 5107 s.

## Resume test

1. **Attempt A.** Started 20:10:12Z and killed with its whole process tree after 32 of 89 jobs. Its lock file stayed in place.
2. **Lock held.** A second run started while attempt A was alive refused, with exit code 3, naming the run that held the lock.
3. **Stale lock.** After the kill, a new run refused again, reporting the lock as stale because its process no longer existed. The lock was removed by hand after checking that the 32 finished outputs were complete (32 summaries, 32 done rows in the manifest).
4. **Attempt B.** Started 20:12:47Z and ran the remaining 57 jobs. 0 failed, and the 32 finished jobs were skipped.
5. **Result.** All 89 outputs carry the same config hash and run ID. The manifest lists both attempts under that run ID, with 89 and 57 pending jobs.

Before this test, an earlier interrupted attempt (35 summaries, before run IDs were recorded) was moved to `stages/search_attempt_pre_runid`, and its 33 manifest rows were removed. The removal is logged in the manifest table `maintenance`.

## Benchmark (scoring only; not the Phase 3 gate)

- **Targets:**
  - 85 Hawthorn et al. (2024) duotransit candidates; all 85 have light curves in both event sectors.
  - 10 long-period TOIs by the recorded query: P > 20 d, 10 <= Tmag <= 13.5, disposition PC, CP or KP, no 2-min or 20-s data, first 10 by TOI number.
- **Procedure.** The benchmark stars were searched with the pilot's veto intervals, since the veto is defined per sector, camera and CCD. Each target was then scored from the recorded events and duo candidates at four threshold levels.
- **File:** `benchmark_results.parquet` sha256 `46008aa457042bd62c632ee74b7c7074c8e65096f2ad6e5e264d8cd0b5a2103b`.

| Level | Event 1 recovered | Event 2 recovered | Duo recovered | Published alias survives | Surviving aliases, median |
|---|---|---|---|---|---|
| SNR 11.2, all products | 68/85 | 65/85 | 43/85 | 6/43 | 8 |
| SNR 12 | 66/85 | 62/85 | 41/85 | 6/41 | 8 |
| SNR 20 | 38/85 | 34/85 | 19/85 | 3/19 | 8 |
| configured (11.2 / 20 / 20) | 68/85 | 65/85 | 43/85 | 6/43 | 8 |

- **The provisional SNR 20 halves recovery.** For the Hawthorn stars, which mostly have TESS-SPOC light curves, the configured thresholds score as SNR 11.2.
- **The published alias usually does not survive.** The published alias is taken as n = round((Tc2 - Tc1) / P_marg). It survives our pruning in only 6 of 43 recovered duos. We keep a median of 8 aliases; Hawthorn et al. allow a median of 31.
  - Diagnostic (`scripts/p2_alias_diagnostic.py`): 109 of the 115 predicted epochs that prune those aliases fall in Sectors 61-98, after the sectors Hawthorn et al. used (1-13, 27-39, 42).
  - The measured depths there are near zero (within a few hundred ppm) against event depths of 1000-15000 ppm.
  - Adding red noise to the pruning sigma changes nothing (0 of 37).
- **This is either new information from later data, or over-pruning from timing errors.** The prediction error of an epoch grows with the cycle count, about m × sqrt(2) × sigma_t / n with sigma_t of about 0.03 d. Years later it reaches 1-2 h, a large fraction of a 2-10 h transit. The pruning test measures the box only at the exact predicted time.
  - Proposal for Phase 3: prune only when no dip consistent with the event is found within the propagated timing uncertainty of the prediction.
  - Until then the surviving alias sets are not reliable, and alias containment is not a valid benchmark metric.
- **Scoring bug fixed.** The first scoring compared Hawthorn's alias count `n_alias` with our alias index, which was wrong. Fixed in commit `eda2324`; the table above uses the fixed scoring.

### TOIs

| Level | Transits in our data | Recovered | Period or alias match |
|---|---|---|---|
| SNR 11.2 | 74 | 25 | 2/10 |
| SNR 12 | 74 | 25 | 2/10 |
| SNR 20 | 74 | 18 | 1/10 |
| configured | 74 | 19 | 2/10 |

- **Low recovery matches the TOIs' SNR.** Most of these TOIs have pipeline SNR of 12-19 summed over all their transits, which is about 4-8 per transit, below every single-event threshold. They can only be found as periodic signals, and the periodic threshold is SDE 23.4.
- **The deep TOIs are recovered.** TOI 7018.01 (SNR 110) has all 19 transits recovered and its period matched, and TOI 6929.01 has both of its transits.
