# Fold 1 gate: post-mortem (2026-12-02)

Fold 1 is consumed; it is development data from here on. This post-mortem reads the sealed fold 1 outputs and the fold 1 search outputs. Nothing was downloaded, nothing was changed, no threshold or code was touched. Fold 0's sealed outputs and the saved fold 0 copies of the 38 shared stars stay unread.

Every number is from real data unless marked synthetic. Factors derived here are in-sample (measured on the fold they would correct) and are for diagnosis, not for adoption.

## Summary

| Gate test | Result | Main cause | Class |
|---|---|---|---|
| Duo containment, 0 of 22 | 19 of the 22 cases could not have been recovered; of the 3 that could, 1 was recovered with the true period among the aliases and scored as a miss | Scoring: the denominator and the matching rule | (a) |
| Detection, 39 of 50 | The 11 misses are all multi-transit objects whose single events are found at 6–13 SNR, 0.5–0.9 of the expected SNR | Test design: the expected SNR is too high by about 1.45; and a real gap between the single-event and periodic thresholds | (a) and (c) |
| Period and T0 | One wrong match (a sibling planet), one period alias in a TTV system, and periodic fits that converge on a slightly wrong period | Scoring, a real limitation, and a fitter bug | (a), (c), (b) |
| T14 bias | Driven by the same periodic fits: the wrong period smears the transit | Fitter bug | (b) |

With the scoring faults removed the gate would still not pass: the periodic fits are wrong on real data (period, T14), and three recoverable duo cases cannot support a 0.90 test.

## 1. Duo containment: 0 of 22

**The denominator includes cases the pipeline could not have recovered, as the first duo injections did.** `duo_case` is fixed in the frozen fold from the published ephemeris and the sector list; the gate then counts all 22, whatever our light curves cover and whatever the expected SNR is.

| Covered epochs in our light curve | Cases | Expected-detectable | Could be recovered as a duo |
|---|---|---|---|
| 0 | 7 | 0 | no |
| 1 | 6 | 1 (PH2 b) | no: one event only; PH2 b was recovered as a single, the right outcome |
| 3 | 1 | 0 | no |
| 2 | 8 | 3 | 3 |

**Per case** (P: archive period; SNR: expected single-event SNR against the promotion threshold; "–": no epoch covered):

| Object | P (d) | Covered | SNR / threshold | Detectable | Pipeline produced | Where the true period stands |
|---|---|---|---|---|---|---|
| TOI-4600 c | 482.82 | 2 | 34.0 / 11.2 | yes | **duo TCE, promoted** (SNR 68.2), a single TCE on each event, 3 periodic TCEs of the star | **Enumerated and surviving:** alias n = 2 at 482.852 d, 7e-5 from the archive period; 2 aliases survive of 48 |
| NGTS-30 b | 98.30 | 2 | 45.7 / 11.2 | yes | Single TCE promoted on the first event (TESS-SPOC); second event (uncotrended QLP, S90) found at 27.6, not promoted; **duo candidate, not promoted** (SNR 51.9) | Enumerated and surviving in the candidate: alias n = 15 at 98.2966 d, 2e-5 away; 8 survive of 73 |
| TOI-791 c | 232.02 | 2 | 79.6 / 11.2 | yes | Single TCE promoted on each event (13.9 and 26.5); **no pair formed** | Never enumerated: no duo of these two events exists |
| PH2 b | 282.53 | 1 | 48.2 / 11.2 | yes | Single TCE, promoted | Not a duo in our data |
| K2-387 b | 28.74 | 2 | 5.4 / 11.2 | no | nothing | – |
| Kepler-289 c | 125.87 | 2 | 7.8 / 11.2 | no | events at 7.4 and 7.5, below threshold; no TCE | – |
| K2-172 c | 29.63 | 2 | 3.7 / 11.2 | no | nothing at the epochs | – |
| K2-367 b | 20.65 | 2 | 1.4 / 11.2 | no | nothing | – |
| Kepler-1185 b | 104.35 | 2 | 0.4 / 11.2 | no | nothing | – |
| KOI-351 e | 91.94 | 3 | 0.4 / 30.4 | no | nothing | – |
| LHS 1903 e | 29.32 | 1 | 7.0 / 11.2 | no | nothing at the epoch | – |
| Kepler-149 d | 160.02 | 1 | 1.8 / 11.2 | no | nothing | – |
| Kepler-1996 c | 92.73 | 1 | 1.0 / 11.2 | no | nothing | – |
| Kepler-1816 b | 91.50 | 1 | 0.6 / 11.2 | no | nothing | – |
| Kepler-1294 b | 115.69 | 1 | 0.2 / 11.2 | no | nothing | – |
| Kepler-1410 b | 60.87 | 0 | – | no | nothing | – |
| Kepler-1058 b | 110.97 | 0 | – | no | nothing | – |
| Kepler-700 b | 80.87 | 0 | – | no | nothing | – |
| Kepler-767 b | 161.53 | 0 | – | no | nothing | – |
| Kepler-1550 b | 225.58 | 0 | – | no | nothing | – |
| Kepler-35 b | 131.46 | 0 | – | no | 88 duo and 27 single TCEs on the star (an eclipsing binary), none at this object | – |
| Kepler-1647 b | 1,107.59 | 0 | – | no | 382 duo and 75 single TCEs on the star (an eclipsing binary), none at this object | – |

**Where the three recoverable cases were lost.** None was lost in the alias machinery: no true period was left unenumerated, below P_min, pruned by an epoch, or outside the 0.01 tolerance.

- **TOI-4600 c: lost in the scoring.** The pipeline promoted the duo, with the true period surviving. The gate's `match` returns the promoted TCE whose event lies nearest a covered epoch, of any kind; a single TCE of the same event was a hair nearer and was taken, and `duo_contained` requires the matched TCE to be the duo. A gate scoring bug.
- **NGTS-30 b: lost at the uncotrended QLP threshold.** The pair was formed and the true period survives, but the candidate's SNR, 51.9, is below the uncotrended QLP duo threshold, 57.3. Under the threshold in force until 2026-12-01, 50.6, it would have been promoted; the recalibration of that day raised it. A threshold consequence, not a bug. (The reason is inferred from the numbers: candidates do not store why they were not promoted.)
- **TOI-791 c: lost at the pairing tests.** The first event was measured at 0.0038 depth and 0.25 d, against 0.0054 and 0.49 d for the second (archive: 0.0068, 0.50 d): about half the duration and 0.6–0.7 of the depth. Depth and duration disagree by more than the pairing tolerances, so no pair exists. Why the first event is truncated (a gap, or the detrending of a 12 h transit) was not examined.

**Rescored on the recoverable cases:** 1 of 3 with the scoring fixed (TOI-4600 c), 0 of 3 as scored. Three cases cannot test a 0.90 requirement either way; `[duo_cases]` already says that below `min_cases` the duo test is a limitation, but that rule was applied to the flagged cases, not to the recoverable ones.

## 2. The 11 expected-detectable objects not recovered

"Margin" is expected SNR over threshold. "Events found" are the search's own single-event SNRs at the predicted epochs (recorded above SNR 5; "–" where none was recorded).

| Object | TIC | P (d) | Product, cotrend status | Expected SNR / threshold (margin) | Covered epochs | Events found | Why not recovered |
|---|---|---|---|---|---|---|---|
| K2-18 b | 388804061 | 32.94 | TESS-SPOC, no QLP | 12.0 / 11.2 (1.07) | 3 | 7.8, 9.3, – | Events below the single threshold; no periodic detection |
| Kepler-858 b | 299089652 | 76.14 | TESS-SPOC + QLP cotrended | 13.2 / 11.2 (1.18) | 6 | 6.4, 6.3, four – | Below threshold; four epochs not even recorded |
| TOI candidate | 355867695 | 49.83 | TESS-SPOC, no QLP | 12.0 / 11.2 (1.07) | 4 | 8.1, 7.9, 6.8, 7.2 | Below threshold; 32 % of the cadences masked |
| TOI candidate | 328933398 | 900.19 | TESS-SPOC, no QLP | 11.8 / 11.2 (1.05) | 3 | 9.6, 6.3, 6.7 | Below threshold (a shared host star) |
| TOI candidate | 336075472 | 63.14 | TESS-SPOC, no QLP | 14.0 / 11.2 (1.25) | 5 | 9.8, 9.3, 8.2, 8.6, 5.7 | Below threshold; no periodic detection |
| TOI candidate | 337648770 | 23.90 | TESS-SPOC, no QLP | 16.4 / 11.2 (1.46) | 3 (one season) | 6.7, 10.9, 10.5 | Just below threshold; three transits in one season, no periodic detection |
| TOI candidate | 327126871 | 39.81 | TESS-SPOC + QLP uncotrended | 12.3 / 11.2 (1.10) | 5 | 9.0, 8.4, 6.1, 8.0, – | Below threshold |
| TOI candidate | 229155120 | 29.54 | TESS-SPOC + QLP uncotrended | 15.3 / 11.2 (1.37) | 7 | 10.8, 7.7, 7.4, 9.0, 5.9, 8.1, 7.7 | Below threshold in every sector |
| TOI candidate | 306401382 | 39.05 | QLP uncotrended + TESS-SPOC | 18.2 / 11.2 (1.63) | 4 | 11.2, 13.7 (uncotrended QLP), –, – (TESS-SPOC) | QLP events below the uncotrended threshold; nothing recorded at the two TESS-SPOC epochs where 24–25 was expected. Not explained; the signal may not be on the target in the TESS-SPOC aperture (not checked) |
| TOI candidate | 371596277 | 22.51 | QLP, mixed (8 of 9 sectors uncotrended) | 17.0 / 15.4 (1.10) | 10 | 7.6–13.3 at eight epochs | QLP single events are not promoted alone; 4 duo candidates, none promoted; no periodic detection |
| TOI candidate | 220400080 | 69.66 | QLP, mixed (uncotrended in most) | 25.1 / 15.4 (1.63) | 7 | 8.4–13.4 at five epochs | As above; T14 is 1.3 h, 2–4 points per transit |

**None of the 11 was lost to the veto** (veto fraction 0 on all), **to a consistency test, or to the matching window** (no promoted TCE lies within 2 T14 of any of their epochs). All 11 are multi-transit objects found event by event below the promotion threshold.

Two findings explain them:

- **The expected SNR is too high.** Over 581 predicted epochs with a recorded event, the found SNR is 0.69 of the expected one in the median (quartiles 0.58–0.81; TESS-SPOC 0.70, QLP 0.64, TGLC 0.95 on 14 epochs; 0.58 for T14 above 8 h). It splits into a depth found at 0.82 of the archive depth and a noise 1.20 times the one assumed; the search's best trial duration is 0.81 of T14. The formula takes the full depth over the whole of T14 against white noise.
- **Recovery follows the margin.**

  | Margin (expected SNR / threshold) | Objects | Recovered |
  |---|---|---|
  | 1.0–1.25 | 7 | 1 |
  | 1.25–1.5 | 8 | 5 |
  | 1.5–2 | 10 | 8 |
  | 2–3 | 10 | 10 |
  | above 3 | 15 | 15 |

  With the expected SNR scaled by 0.69 (in-sample, for diagnosis only) the detection fraction is 33 of 36, 0.917 (95 % interval 0.775–0.982); scaled by 0.8, 38 of 43, 0.884.

**What the sample tests.** 48 of the 50 expected-detectable objects have two or more covered epochs (median period 44 d; up to 39 epochs). The two with one covered epoch were both recovered. The gate sample is mostly short-period multi-transit planets scored against a single-event threshold; it says little about the long-period singles and duos the search is built for.

One recovery is false: TOI-2095 c (section 3). Counted properly the detection fraction is 38 of 50.

## 3. Period and T0 outliers

Objects with any |z| > 5:

| Object | Fit kind | Archive P (d) | Fitted P (d) | Fractional period error | z (period; T0; k; T14) | Finding |
|---|---|---|---|---|---|---|
| TOI-2095 c | periodic | 28.17232 | 17.66483 | −0.373 (ratio 0.627) | −73,827; −2,972; −0.0; −1.6 | **Wrong match.** The TCE is the star's other planet, TOI-2095 b (17.66 d, 16 transits). `match` accepts a periodic TCE when any of its epochs over ±200 cycles falls within half a T14 of a covered epoch, with no test on the period. Not an alias and not a fit error |
| TOI-4504 c | periodic | 82.8191 | 124.0112 | +0.497 (ratio 1.497) | none (no archive error); T0 skipped (TTV); **−13.5**; −1.4 | **Period multiple, 3/2**, from the periodic search on three transits in a system with large TTVs. Folded at the wrong period the depth is diluted: k 0.065 against 0.110 |
| TOI-4994 b | periodic | 21.491984 ± 0.000023 | 21.493135 ± 0.000027 | +5.4e-5 | **+32.4; −5.0**; +1.1; **+7.0** | **Real fit error.** See below |

Two more periodic fits show the same fault below |z| = 5: TOI-4940 b (fractional period error −1.1e-5; z −3.9, −4.0, +1.1, +3.6) and TOI-707 b (−2.2e-5; z −4.3, −2.1, +1.9, +2.3).

**The periodic fits converge on a slightly wrong period, with errors far too small.** The search's own single events were compared with both ephemerides, epoch by epoch:

| Object | Events against the archive ephemeris | Events against our fitted ephemeris | Fitted T14 against archive |
|---|---|---|---|
| TOI-4994 b (12 events, 118 cycles) | within −35 to +35 min throughout | drifts from +28 min to −203 min | 6.54 h against 4.45 h |
| TOI-4940 b (16 events) | scatter about 0, no drift | drifts to +58 min in the last sector | 5.16 h against 4.29 h |
| TOI-707 b (11 events) | scatter about 0 | drifts to +88 min | 7.45 h against 6.22 h |

The archive ephemerides hold over the years; ours do not. So this is **not** an archive error that is too small after propagation: no such case was found. The fitted transit is smeared over the misaligned epochs, which is where the long T14 comes from. The period prior is ±5 search errors of a TCE measured in one season: a half-width of 0.24–0.37 d, against a posterior of 3e-5 to 2e-4 d, a ratio of about 10,000. The sampler (400 live points) settles on a broad smeared mode instead of the narrow true one. The cause is stated as the most likely one; it was not tested by refitting.

One hypothesis was tested and dropped: fitting without exposure-time integration. On synthetic transits it changes T14 by at most 0.2 h at 30 min cadence and less at 10 min and 200 s, too little to explain +0.9 to +2.1 h.

**Coverage and bias with the mismatches left out** (same tests, same levels):

| Left out | Period | T0 | Radius ratio | T14 |
|---|---|---|---|---|
| none (as scored) | n 6; fails | n 17; fails | n 22; passes | n 22; fails (bias 3.8) |
| TOI-2095 c | n 5; fails (bias 10.8) | n 16; **passes** (bias 1.8) | n 21; passes | n 21; fails (bias 4.3) |
| and TOI-4504 c | n 5; fails | n 16; passes | n 20; fails (bias 3.4) | n 20; fails (bias 4.7) |
| and TOI-4994 b | n 4; fails (bias 4.1) | n 15; passes | n 19; fails (bias 3.3) | n 19; fails (bias 3.2) |

Removing the wrong match clears T0. Period and T14 keep failing on the periodic fits. The radius-ratio bias that appears is small in size (median fitted over archive 1.03) but the archive errors are 1–2 %.

Singles and the one fitted duo show no outlier: 15 fits, every |z| below 3.6 (the largest: radius ratio of TOI-1231 b, 3.5), and |z| of T0 at most 1.8 on the 11 where it is tested.

## 4. Classification and proposed fixes

### (a) Gate scoring or test design

| # | Finding | Evidence | Proposed fix |
|---|---|---|---|
| a1 | The duo denominator counts cases that cannot be recovered | 19 of 22 | Count a duo case only when exactly two epochs in different seasons are covered and both are expected-detectable. Fold 1 then has 3; state a minimum number of such cases below which the test is a limitation |
| a2 | `match` takes the nearest event of any kind, so a promoted duo loses to a single of the same event | TOI-4600 c | For a duo case, prefer a duo TCE whose two events fall on the two covered epochs. Fold 1: 1 of 3 instead of 0 of 3 |
| a3 | `match` accepts a periodic TCE with no test on its period | TOI-2095 c matched to planet b | Require the TCE period to agree with the archive period, or with a small-integer ratio of it reported as an alias, and two covered epochs matched when two exist. Fold 1: removes the −73,827 and −2,972 z-scores; T0 then passes |
| a4 | The expected SNR is about 1.45 times what the search finds | 581 epochs, median ratio 0.69 | Calibrate the estimator on the injections (synthetic, independent of the gate folds) and apply the factor to the detectability cut. In-sample here: 0.917 at 0.69 |
| a5 | The sample is dominated by multi-transit objects | 48 of 50 | Report detection separately for one, two and more covered epochs; decide which of them the gate's requirement binds |

### (b) Pipeline bugs

| # | Finding | Evidence | Proposed fix |
|---|---|---|---|
| b1 | Periodic fits converge on a wrong period with errors too small; T14 is smeared | TOI-4994 b, TOI-4940 b, TOI-707 b: drifts of 58–203 min, T14 +0.9 to +2.1 h | Refine the period before sampling from the per-epoch event times (a linear fit of the search's own events), and set the period prior from that. Validate on injections that span several seasons: the pilot validation had 18 periodic injections and passed, so it does not cover this case |
| b2 | The fold 1 chain took fold 0's search status for fold 1's | 2026-12-02T06:50Z | Fixed on the day (`45c9f11`); listed for completeness |
| b3 | The fold 1 fetch reused fold 0's TGLC lookup files (added 2026-12-02, after this report) | Sector 12-55 TGLC addresses were looked up for only the 38 stars shared with fold 0; the other 350 fold 1 stars have only the TGLC files the MAST API lists | Not examined: a possible contributor to the fold 1 result where a star has a sector between 12 and 55 with neither TESS-SPOC nor QLP. Fix required before fold 2: key the lookup files by star list and refuse a lookup that does not cover the stars (`open-questions.md`) |

Only the fitter is affected by b1. The search, the thresholds and the TCEs do not depend on it.

### (c) Real limitations

| # | Finding | Evidence |
|---|---|---|
| c1 | Multi-transit objects with single events at SNR 6–13 fall between the single-event threshold (11.2) and the periodic threshold (SDE 23.4) | 10 of the 11 misses (the eleventh, TIC 306401382, is not explained); e.g. TIC 337648770, three transits in one season at 6.7, 10.9, 10.5 |
| c2 | Uncotrended QLP costs detections: single events are not promoted, and the duo threshold is 57.3 | NGTS-30 b (51.9); TIC 371596277, 220400080, 306401382 |
| c3 | A badly measured event breaks a pair: the depth and duration tests reject it | TOI-791 c |
| c4 | The periodic search can return a period multiple in a system with large TTVs | TOI-4504 c, 3/2 |
| c5 | Long transits lose the most signal | found / expected SNR 0.58 for T14 above 8 h |
| c6 | A few stars carry most promoted TCEs | fold 1: 513 single, 1,493 duo, 59 periodic promoted TCEs on 388 stars; 280 stars have none, 19 have more than 20; ten stars hold 76 % of the duos (eclipsing binaries and multi-planet systems) |

## 5. Exploratory campaign: plan only

**Purpose.** TCEs for internal review while the validation is incomplete. Nothing here needs a gate pass, and nothing leaves the machine.

**Locks.**
- Every output carries the label "exploratory, validation incomplete" (a column in the TCE tables and a line in every report), as synthetic data is labelled now.
- Export stays locked: the export path already refuses without a passed gate (`gate.require_gate`, CONVENTIONS). No ExoFOP submission, no candidate list, no name beyond the TIC and the TCE id. No detection is called a planet.
- No fit result is reported from a periodic fit until b1 is fixed; singles and duos may be fitted.

**Field.** One compact field on a single CCD position, outside the continuous viewing zones, chosen so that:
- its stars share the same CCD-sectors, so each QLP CCD-sector can be cotrended from a basis drawn from the targets themselves and no basis star is downloaded apart from them (this needs at least the 600 basis stars the current bases use on each CCD-sector);
- it has sectors in at least two seasons, so that duos are possible, and about 4–8 sectors in all, which keeps the search at seconds per star (the open item on multi-sector CVZ stars does not arise);
- CCD-sectors that already have a basis are preferred: the bases adopted from the pilot and those built for the gate cost nothing.

  The pilot's non-CVZ fields (RA, Dec: 200, +40; 120, +20; 20, +50; 60, −30; 150, −45; 330, −40) are the natural candidates, widened from 0.2° to about 2° on the same CCD. Ranking them needs only the sector and CCD placement of each field, which is computed offline; I did not rank them here.

**Size and cost**, from measured fold 1 rates:

| | Estimate | Basis |
|---|---|---|
| Stars | 2,000, Tmag 10–14 | enough for bases from the targets; brighter than the pilot's faint bins, where the thresholds are best known |
| Star-sectors | about 12,000 (6 per star) | field choice |
| Fetch | about 16 h, network-bound | fold 1: 350 new stars, 3,020 star-sectors, in 4.0 h (4.8 s per star-sector) |
| Bases | 6–8 CCD-sectors, about 4–7 h; less where a basis exists | fold 1: 14–55 min per CCD-sector, with one MAST outage |
| Search | about 2–5 h at 2 workers | fold 1: median 5.3 s per star, 6.3 s at 5–10 sectors, mean 16.6 s |
| Total | about 1–1.5 days of wall time, unattended | |
| Disk | under 10 GB kept | 2.7 MB of light curves per star (gate: 2.1 GB for 782 stars), 0.2 MB of search output per star; raw files are released as now. 104 GB free |
| Review load | not predictable from fold 1 (its stars are known hosts); expect most TCEs on a few stars | c6. Plan a cap: a star with more than 20 promoted TCEs is set aside as a variable or binary, not reviewed TCE by TCE |

**Not decided here:** the field, the magnitude range, whether duo thresholds for uncotrended QLP apply (they would not be needed if every CCD-sector is cotrended).

## 6. Note for later

Fold 2 must be regrouped by host star before it is used (`open-questions.md`, open item of 2026-12-02). Fold 2 is untouched.

## What was not done

- No refit, no rerun, no change of code, configuration or threshold.
- Causes marked "not examined" or "inferred" above are exactly that.
- The 0.69 factor and every rescored number are in-sample and are not proposed for adoption as they stand.
