# Open questions for the operator

Raised during autonomous work; nothing here has been decided or applied.

## Validation gate (P3.1-P3.3 code, branch `p3-gate`), raised 2026-11-14

The gate code is written and tested on synthetic data only. `configs/validation.toml` has `provisional = true`, and the code refuses to freeze the gate sample or run the gate while it is set. These values are placeholders that need your decision before the freeze (after the pipeline-final review):

1. `[gate] min_detection_fraction = 0.8`: the minimum recovered fraction of expected-detectable gate objects.
2. `[gate] min_duo_containment = 0.9`: the minimum fraction of duo test cases whose literature period survives our alias pruning.
3. `[duo_cases] min_cases = 10`: below this many duo test cases, the duo test is reported as a limitation.
4. Limb-darkening priors for the minimal fits: the plan names the Claret (2017) TESS tables through the catalog adapter. The fit code takes the priors as input and does not read any table yet; the source and its verification are still to be added.
5. Injection model: the injections reuse the t0_err calibration's batman transit with its fixed limb darkening (u = 0.4, 0.2). Confirm, or name star-dependent coefficients.

## Background-coincidence flag (branch `p3-gate`), raised 2026-11-14

6. The flag uses k = 10 with the 6 h margin, the loosest candidate of the ADR 0004 mask rule, because a flag removes no cadence (rationale in `configs/search.toml [background_flag]`). This is a new vetting threshold, not a change to the pre-registered mask rule; confirm or set another.

## URGENT: the main repository was set to bare by my test (raised 2026-11-14T13:15Z)

At 11:27:49Z a new test in `tests/unit/test_validation.py` (branch `p3-gate`) ran `git init` in a temporary directory while pytest ran inside the pre-commit hook. The hook exports `GIT_DIR`, so `git init` re-initialised the main repository and set `core.bare = true` in `C:\Users\mehme\Desktop\golge\.git\config`. Since then git refuses to work in the main checkout ("this operation must be run in a work tree"). Nothing else in the config changed, and no commit, branch or file was lost; the worktrees still work.

I did not restore it: changing git configuration is yours (the auto-mode check refused it too). To restore, run in the main checkout:

    git config --file .git/config core.bare false

Until then, commits in the main checkout fail. That includes the chain's own commit in step a03 (adoption on an ADR 0005 pass), many hours away; everything before a03 needs no git. The supervision log and this file stay uncommitted until then.

The cause is fixed on `p3-gate`: the test and `golge.validation.gate.tree_hash` now drop every inherited `GIT_*` variable, with a regression test that sets `GIT_DIR` to another repository and checks it is untouched.

## Answers (operator, 2026-11-15)

- Main repository: `core.bare` restored to false by the operator; main takes commits again.
- 1 to 3 (gate values): minimum detection fraction 0.8, minimum duo containment 0.9, minimum duo test cases 10: approved. To be recorded with their rationale in `configs/validation.toml` before any gate sample is frozen.
- 4 (fit limb darkening): Claret (2017) TESS-band coefficients per star, from Teff, log g and [Fe/H] through the catalog adapter, as planned for P5. Required before the gate.
- 5 (injection limb darkening): not the fixed (0.4, 0.2); the same per-star Claret (2017) coefficients as the fits, so injection and recovery share one limb-darkening model.
- 6 (background flag): k = 10 with the 6 h margin approved; a vetting flag only, which removes no data, so inclusiveness is right. Its use is decided in P4.
- Merges: `p3-confirm` and `p3-gate` go into main only after the pipeline-final review report, through the gate.

## Limb darkening (raised 2026-11-15T00:30Z)

7. The Claret (2017) table cannot be fetched or verified yet: CDS (cdsarc.cds.unistra.fr and vizier.cds.unistra.fr) refused connections or served "Page unavailable" on 2026-11-15; the CfA VizieR mirror had no copy at the path tried. The reference and the VizieR identifier J/A+A/600/A30 are tagged UNVERIFIED in `configs/validation.toml [limb_darkening]`, and the table reader is not written (no column layout from memory). I retry CDS at each supervision check. Everything else is in place on `p3-gate`: a grid model, per-star coefficients in the injections through the fits' batman model, fit priors centred on the same coefficients, and the TIC's `logg`, `MH` (names checked on a TIC v8.2 row). `provisional` stays true until the reader is done.
8. Two values I proposed in `[limb_darkening]` need your decision: `prior_sigma = 0.1` (width of the Gaussian priors on u1, u2) and `teff_scale = 1000` K (interpolation axis scale). Also: [Fe/H] missing in the TIC (often) is taken as solar and marked as assumed.

## Cotrending bases for gate and injection stars (raised 2026-11-15T10:00Z; blocks P3.2 and P3.3 searches)

The final pipeline cotrends every QLP sector with a basis of its CCD-sector (ADR 0005 configuration: up to 600 confirmed stars, at least 200, per-CCD-sector retention with 60 stars). Bases exist for the 48 pilot and 23 test CCD-sectors only. The gate fold stars and the 300 injection stars lie on other CCD-sectors, likely several hundred; each basis costs about 800 light-curve downloads (header confirmation included), so hundreds of thousands of files: days of MAST/AWS traffic and more than the 56 GB free. Searching their QLP sectors uncotrended would not be the final pipeline (QLP duo thresholds were calibrated with cotrending on). Options, for your decision:

1. Build bases for every QLP CCD-sector of fold 1 and the injection stars as the ADR 0005 rule says (exact count and download volume reported once fold 1 is frozen).
2. Build them with the minimum 200 stars plus 60 retention stars (about a third of the cost), as a recorded deviation from the 600 cap.
3. Restrict the gate and injection stars' QLP sectors to CCD-sectors with a basis, and treat the others as "not cotrended, flagged" (the rule's existing path for CCD-sectors without a basis), reporting how many QLP sectors that covers.
4. Draw the injection stars on CCD-sectors that already have bases (pilot and test fields), which keeps the final pipeline for them, and decide 1-3 for the gate fold separately.

Until you decide, the chain freezes the gate sample (P3.1) and I prepare and test the injection and gate code without running any gate or injection search.

Update 2026-11-15T11:25Z: with fold 0 of the version 2 folds frozen and streaming in place, the counts and the measured costs of options (a), (b) and (c) are in `docs/reports/gate-cotrending-options.md`. The disk is no longer the limit: under streaming, raw files stay under the 20 GB budget, and 107 GB is free. Not decided; waiting for the operator.

## P5 open item: radii and product-specific depth scales (raised 2026-11-16)

Measured on development data (`docs/reports/p3-product-depths.md`), transit depths differ by product: QLP Sector 94+ / TESS-SPOC 0.748 (0.692-0.885, 4 stars), TGLC aperture_flux / TESS-SPOC 1.164 (1.141-1.193, 66 stars), QLP before Sector 94 / TESS-SPOC 1.014. Planet radii from a depth carry the scale of the product it came from. The P5 fits must model or correct product-specific depth scales and report which they do. The QLP Sector 94+ dilution correction itself is proposed, not applied, and awaits the operator's decision.

## QLP duo thresholds under the duo depth scales (raised 2026-11-21T02:00Z; holds the gate search rounds)

The duo consistency test now carries events of different depth-scale keys to the TESS-SPOC scale (operator decision of 2026-11-16, `ce43adf`). Two consequences:
- QLP before Sector 94 and QLP from Sector 94 count as different keys, so their pairs get the scale interval and the 0.1 term;
- TESS-SPOC with TGLC pairs, and TESS-SPOC with QLP Sector 94+ pairs, pair more easily.

The QLP duo thresholds were calibrated with the earlier pairing. Re-pairing the stored null detections (`scripts/p3_duo_rule_far.py`; no search rerun; the old rule reproduces both calibrated values exactly) gives, at the same per-product target 0.008990 and by the same procedure:

| Null run | QLP-QLP null pairs (shuffle / inverted) | Threshold, old rule | Threshold, new rule |
|---|---|---|---|
| Pilot, cotrended | 101 / 48 to 102 / 167 | 14.2 | 16.7 |
| ADR 0005 off arm, uncotrended | 2,553 / 1,583 to 4,538 / 3,044 | 34.0 | 50.6 |

On the off arm, null pairs at SNR >= 34 rise from 224 to 774. With the new rule and the current thresholds (14.2 and 34.0), the QLP duo false-alarm rate would exceed its target.

Options, for your decision:

1. **Recalibrate.** Take 16.7 (cotrended) and 50.6 (uncotrended) as the QLP duo thresholds: the same pre-registered procedure on the same null runs, now with the final pairing.
2. **Keep QLP eras together in the duo test.** Apply the scales only between different products, so QLP before and from Sector 94 count as one key (as before), and recompute the thresholds. Most of the new null pairs come from that era boundary; this keeps more sensitivity, but drops the measured QLP Sector 94+ scale for QLP-only duos (host 85's later epochs).
3. **Keep the rule and the thresholds as they are.** The duo false-alarm rate then exceeds the target.

Until you decide, the gate run chain holds its search rounds: `<data>/runs/p3_gate_run/HOLD_SEARCH` (delete it, or let me, after the decision). Bases, the gate fetch and the injection selection and fetch continue. The fold 0 gate cannot be written before this is settled.

## Gate fits: path A or path B (operator rule of 2026-11-23, fixed before the copy-fit result is known)

Attempt 1 on fold 0 (logged 2026-11-22T18:25Z) has 20 fit jobs. One finished in about 8 min; two (TOI-700 e, TOI-2525 c: southern CVZ, periodic, 5,370 and 3,948 points) had each run about 4.3 h at 22:55Z. A copy of the TOI-700 e fit runs in the scratchpad with the same data, priors, seed and settings to measure its total time and likelihood calls. No fit result or gate statistic has been read.

Changing any fit setting changes the gate state (src and configs tree hashes), and `gate.log_attempt` refuses a fold already used under another state, so a fit budget needs a new attempt on the next fold.

**Rule (operator, fixed now):**
- From the copy fit's total time, estimate the wall time of the remaining 19 fits at 4 workers (night mode allowed for this step).
- **36 h or less: path A.** Attempt 1 finishes unchanged. No code or config change touches it.
- **More than 36 h: path B.** Adopt the fit budget rule:
  - the data window stays at +-2 T14 around each event, moved into config;
  - dlogz stays at 0.1;
  - a maxcall budget per fit, set from the copy fit's call count with a written rationale, plus a wall-clock safety limit;
  - a fit that hits either limit is "not converged": excluded from z-coverage and bias, counted and reported by group;
  - the verdict is "inconclusive" if more than 20 % of fits do not converge.
  Commit it, seal fold 0 (its results are never read or reported), and run the gate on fold 1. All of it is recorded in the ADR.

**Estimate (2026-11-23T06:46Z, written before acting):** the copy fit had not ended. It started at 23:11:23Z (process creation 23:11:20Z), and at 06:46:16Z it had run 27,293 s and was still running: iteration 7,084, 9.50 million likelihood calls, sampling efficiency 0.0007, likelihood flat at -2928.4 for the last 5 hours. Its total time is therefore more than 27,293 s, and 19 x 27,293 s / 4 = 129,642 s = 36.01 h, a lower bound. **More than 36 h: path B.**

The bound only crossed 36 h at 06:46:07Z: at 06:43Z it was 35.75 h, which did not decide either way, because the total time of an unfinished fit is only bounded below. The decision rests on that lower bound together with the stall, which shows no sign of ending: efficiency fell from 0.04 to under 0.001.

**Path B is ready but not applied** (branch `fit-budget`, 71f3b49, not merged; tests pass): `[fit] window_durations = 2.0`, `maxcall = 2000000`, `wall_seconds = 10800`, `[gate] max_not_converged_fraction = 0.2`, with the rationale in the config. Tests show a fit within its budget gives the identical result (values, errors and call count) and one past either limit is "not converged".

**Two decisions path B needs before fold 1 runs (raised 2026-11-23T00:05Z):**

1. **QLP bases for fold 1.** The option (b) policy (ADR 0001, 2026-11-21) was frozen for fold 0 and the injection stars. Fold 1 has 388 other stars, mostly on other CCD-sectors. Proposal: the same rule for fold 1 (a CCD-sector is cotrended if it has a basis or at least 3 fold 1 stars fall on it; the rest uncotrended and flagged), its list frozen with its sha256 before any fold 1 QLP star is searched.
2. **The search hash.** `configs/validation.toml` is part of the search configuration hash, so the fit budget changes the hash of every search job. The injection process now running uses the frozen copy (old hash) and is not affected, but any later injection step started from the new code would redo the injection searches and recovery. Proposal: run the injection steps to the end on their frozen copy (`8f7493d`), and record in the ADR that injection-recovery ran under the pre-budget hash, which differs only in `[fit]` and `[gate]`, neither read by the injection steps.

Fold 0's gate run took from 2026-11-15 (prepare) to 2026-11-22 (all searched), with the bases and MAST outages included. Fold 1 needs its own prepare, fetch, bases and search.

## Injection-recovery: one star takes about two days (raised 2026-11-23T03:55Z)

Injection-recovery (`8f7493d`, 2 workers) has done 3,696 of 11,704 jobs; every star so far takes seconds per job (median 3 s) except TIC 35911383 (southern CVZ, many sectors). Its observed search took 2.4 h on the current code, and both workers have been on its periodic injections since 03:05Z. With 44 injection jobs at about 2.4 h each, that star alone is about 53 h at 2 workers (26 h at 4); everything else needs a few hours more.

The time goes to duo alias enumeration over a baseline of about 2,900 d: every alias n up to gap / p_min, each tested at every predicted epoch, so the work grows with the square of the baseline. Each alias's counts of constrained and partial epochs are outputs, so pruning cannot stop early without changing them.

Options, for your decision:
1. **Let it run** (no change). Injection-recovery ends in about two days.
2. **An output-identical speed-up** of the epoch tests (vectorised over the epochs of one alias), proved identical by test as `5b84e5e`, applied at a clean point from a new frozen copy. The search hash depends on the configs only, so it stays the same. Not written yet; it departs from "injection completes on 8f7493d", hence your decision.
3. **Leave TIC 35911383 out of injection-recovery**, counted and reported as dropped for run time. It is the one southern-CVZ star of this length among the 266, so the injection set would lose its longest baseline.

Until you decide, option 1 continues.

## Path B fitter: diagnosis (2026-11-23, development data: fold 0 inputs only, sealed results unopened)

- **Where the stall sits.** The live points of the old fitter (uniform sampling within MultiEllipsoid bounds, nlive 400) at iteration 7,000 show two structures:
  - **a thin P–T0 ridge.** T0 is sampled at the first epoch while the data span 164 epochs (TOI-700 e) and 53 (TOI-2525 c). The correlation is −0.86 and −0.93, and the smallest covariance direction has a width of about 1e-4 of the unit cube.
  - **a curved b–k–T14 grazing region.** In TOI-700 e the pairwise correlations are 0.63–0.76 and b piles above 0.9.

  dynesty warned that its bootstrap enlargement factor was very large, and sampling efficiency fell from 0.04 to under 0.001. Limb darkening is not involved: u1 and u2 stay near their Gaussian priors.
- **Ablation on TOI-700 e**, same data, priors, seed and dlogz:

  | Setting | Result | Run time | Calls |
  |---|---|---|---|
  | old | stopped, not converged | 27,293 s | 9.5e6 |
  | rslice only | converged | 518 s | 5.4e5 |
  | reference epoch only | converged | 1,346 s | 8.7e5 |
  | both | converged | 494 s | 5.3e5 |

  TOI-2525 c with both changes: 1,020 s and 1.25e6 calls (794 s in the development run). The sampler is the main cause.
- **Proposed change** (branch `fit-budget`, `4e4762a`, not merged):
  - `sample = "rslice"`;
  - `reference_epoch = true`: the mid-time of a periodic fit is sampled at the epoch nearest the mean epoch of its in-transit points, with the same width (±T14/2). The reported T0 is still at the start's epoch.

  The likelihood is unchanged. The prior moves: ±T14/2 now applies at the reference epoch instead of the first epoch, so at the first epoch T0 is free within that width plus n_ref times the period range. For TOI-2525 c, a known TTV system, the epoch-0 T0 moved about 0.8 d from the start and the fit improved. The gate already skips T0 for objects with a TTV flag.
- **Validation:** incomplete at the pause; see the resume note.

## Fit priors: T14 at the prior's edge (raised 2026-11-23, development data)

On both stalled development objects the T14 posterior sits against the edge of its prior. That prior is log-uniform within a factor 2 of the search's duration.
- TOI-700 e: the median is 0.060 d against a start of 0.105 d, at the lower edge (0.053 d).
- TOI-2525 c: the median is 0.559 d against a start of 0.283 d, at the upper edge (0.566 d), with a linear ephemeris over a TTV system.

A truncated posterior biases the duration and shrinks its error, which bears on the duration z-coverage. Options, for your decision:
1. Keep factor 2 (no change).
2. Widen it (for example to a factor 4), pre-registered with fold 1 and validated on the pilot injections.

Nothing is changed until you decide.

## Operator decisions of 2026-12-01 (answers to the questions above)

1. **Fold 1 by the fast path.** No new bases. A fold 1 QLP star-sector on a CCD-sector that already has a basis is cotrended; every other one is searched uncotrended, flagged, with the uncotrended thresholds (`configs/search.toml [uncotrended]`). This is pre-registered in ADR 0001 before fold 1 starts.
2. **TIC 35911383 is dropped from injection-recovery** for run time. It is counted and reported.
3. **The T14 prior is widened to a factor 4.** It is validated in the same pilot run as the fitter change (rslice, reference epoch, the budget rule). `fit-budget` is then merged into main, with the validation results in the ADR.
4. **A partial completeness map** from the finished injection jobs, labelled "partial, injection not complete", goes to `<data>/previews/`.

Work stops at the fold 1 gate report.

## Open item before any campaign planning: run time of multi-sector CVZ stars (raised 2026-12-01)

TIC 35911383 (southern CVZ, many sectors) took about 2.4 h for one search in the duo/alias step. The work grows with the square of the baseline (section of 2026-11-23T03:55Z above). The first campaign was planned as a CVZ sweep, where every star is like this one.

Before that campaign is planned, one of two things must happen:
- the alias step is measured and sped up, with output-identical tests (as `5b84e5e`);
- or the first campaign targets non-CVZ fields.

The measured run time per star against sector count is in `docs/reports/p3-injection-interim.md`.

## Correction and two findings from the interim injection report (2026-12-01)

Details are in `p3-injection-interim.md`.

- **Correction: TIC 35911383 has 7 sectors.** I called it a many-sector star above (2026-11-23T03:55Z and 2026-12-01). Other 7-sector stars search in about 5 s; this one took 2.4 h.
- **Run time is a heavy tail, not a function of sector count.** The median search is about 107 s even at 33–43 sectors. What drives the slow stars (events, pairs, aliases) has not been measured. The item above stands, reworded: measure the tail's cause and bound it before the first campaign, whatever fields it targets.
- **Duo recovery is low in the partial map.** At periods of 500–1000 d, 2–6 % of duo injections are recovered, while the same depths as lone events are recovered at 61–69 %. The loss is in the duo step, and which part of it is unmeasured. Question for you: should this be diagnosed before the fold 1 gate runs, or after its report? Until you decide, fold 1 proceeds as planned, since its duo containment test will show the same effect on real objects.

## One development fit unfinished with the wider window (2026-12-01T02:05Z)

Of the 20 fold 0 fit inputs refitted with the ±4 T14 window, 19 converged (64–1,755 s; 1.9e5–1.07e6 calls). The twentieth (`dev19`, periodic, TIC 230127302) has 39,455 points with this window and had run about 45 min when the session's background shells were stopped for low memory at about 02:00Z. I have not restarted it.

- `maxcall = 2000000` stays: it is about twice the largest measured count (1.07e6). It does not include `dev19`.
- A fit of that size may end at the wall budget (10,800 s) as "not converged". It would then be left out of the coverage tests and counted towards the inconclusive rule ([gate] max_not_converged_fraction).
- Question for you: rerun `dev19` alone (one process, up to 3 h) to measure it before the fold 1 evaluation, or let the budget rule handle such fits? Until you decide, the budget rule applies and nothing is rerun.

## Pilot fitter validation: not accepted (2026-12-01T08:45Z)

`scripts/p3_fit_validation.py` from `e77a1bb` ended at about 05:10Z: 87 synthetic injections on 40 pilot stars (35 duo, 18 periodic, 34 single), each fitted with the old and the new setting. `summary.json` says `accepted: false`. The criterion was written before the run and is not changed. **The fold 1 evaluation does not start until you decide**; bases, the duo diagnosis and the fold 1 search go on.

| Criterion | Result |
|---|---|
| 1. New passes every test the old passes, on the 75 jobs both fitted | fails on one test: period bias (15 periodic jobs; mean z −0.71, 2.7 σ; old −0.11) |
| 2. New passes every test on its own 87 fits | fails 9 of 12 tests |
| 3. New not-converged fraction at most 0.2 | passes: 0 of 87 (old: 12 of 87 at its 900 s limit) |

What the per-job numbers show (all synthetic):

- **The old setting fails the same absolute tests.** Fraction with |z| < 2 (target 0.954), old and new: T0 0.81 and 0.78; radius ratio 0.79 and 0.80; duration 0.88 and 0.89; period 0.80 and 0.78. So the missing coverage is not caused by the change (rslice, reference epoch, T14 factor 4). It was there before, and the gate would meet it on real objects with either setting.
- **On the jobs both fitted, the two settings give nearly the same values and errors.** The period test of criterion 1 turns on 2 of 15 jobs (TIC 36226619 and 36325482), where the two samplers settle on different modes.
- **The tail is a few badly wrong fits, not a general bias.** 7 of the 87 new fits have some |z| > 5 (the old setting: 8 of its 75). Without them: |z| < 2 is 0.84 (T0), 0.85 (radius ratio), 0.93 (duration); mean z 0.21, −0.04, 0.01.
  - The worst: TIC 36226876 duo, fitted duration 0.37 of the true one with a tiny error (z −73), on 6,709 points. A duration that short is inside the prior only since the factor 4.
  - Singles with few points (111–230) fitted at 1.5–2 times the true radius ratio: the grazing degeneracy of b and k.
  - Radius ratio by impact parameter: median fitted/true 1.02 at b < 0.3, 0.88 at b > 0.8.
- **Duration coverage and run time (your check of 2026-12-01):** |z| < 1 for duration 0.68, |z| < 2 0.89. Run time: median 113 s, at most 1,023 s (5,706 points); the largest input had 9,265 points. All inside the budget.
- Not measured: whether the tail comes from the sampler (400 live points on multimodal posteriors), from the symmetric error taken from a skewed posterior, or from the validation's own synthetic start values.

Question for you. Which of these?

1. **Accept the fitter change on the relative evidence** (same results as the old setting where both fit, and it converges on all 87) and run the fold 1 evaluation and report. The coverage tests of the gate are then likely to fail for the reason above; detection and duo containment do not depend on the fitter. This changes the acceptance criterion you approved, so it is yours to decide.
2. **Find the cause of the missing coverage first** (more live points, asymmetric errors, the T14 prior's lower edge), validate again (about 5 h per run), then evaluate.

My recommendation is 1 for the report and 2 as the follow-up, since the fold is spent either way only when the evaluation runs, and 2 can still be done before it if you prefer.

## Duo gap: the loss is the depth consistency test, a design choice (2026-12-01)

Your instruction 2 of 2026-12-01. From the 4,120 corrected duo injections (synthetic, development; both epochs covered, different seasons). Tables and scripts: `<data>/campaigns/injection/interim/duo_gap_20261201/`. **Nothing was changed**: the code does what `configs/search.toml [duo]` says, so this is a design and threshold question for you. Fold 1 goes on with the search as it is.

Duos left after each stage (each column also requires the ones before it):

| Pair, radius ratio | n | At least one event | Both detected | Depth z ≤ 3 | Duration z ≤ 3 | Duo threshold | Promoted | True period kept |
|---|---|---|---|---|---|---|---|---|
| TESS-SPOC + TESS-SPOC, all | 293 | 224 | 212 | 85 | 85 | 85 | 85 | 85 |
| 0.02–0.05 | 54 | 4 | 0 | 0 | 0 | 0 | 0 | 0 |
| 0.05–0.1 | 82 | 64 | 58 | 32 | 32 | 32 | 32 | 32 |
| 0.1–0.2 | 157 | 156 | 154 | 53 | 53 | 53 | 53 | 53 |
| QLP cotrended pairs, all | 944 | 548 | 454 | 274 | 230 | 165 | 165 | 163 |
| 0.02–0.05 | 163 | 3 | 0 | 0 | 0 | 0 | 0 | 0 |
| 0.05–0.1 | 261 | 89 | 54 | 38 | 36 | 13 | 13 | 13 |
| 0.1–0.2 | 520 | 456 | 400 | 236 | 194 | 152 | 152 | 150 |
| TGLC + TGLC, all | 1,980 | 266 | 163 | 114 | 105 | 105 | 105 | 105 |
| 0.02–0.05 | 324 | 1 | 0 | 0 | 0 | 0 | 0 | 0 |
| 0.05–0.1 | 560 | 7 | 0 | 0 | 0 | 0 | 0 | 0 |
| 0.1–0.2 | 1,096 | 258 | 163 | 114 | 105 | 105 | 105 | 105 |

"At least one event" here is a detection at an epoch, promoted or not. The recovery rule counts 87, 172 and 107 for the three pairs; my stage matching misses 2, 7 and 2 of them.

- **No loss in pairing, promotion or matching.** Every pair that passes the consistency tests and the threshold becomes a promoted duo TCE and is matched. Every detected event has its masked-pass measurement, and no pair is lost to the season rule.
- **TESS-SPOC + TESS-SPOC: the whole gap is the depth test.** Both events are detected for 212 of 293 (0.72), close to the 0.76 with one event. Of those 212, 127 fail `depth_z_max = 3`; the median depth z of two transits of the same injected planet is 4.6.
  - The two box depths differ by a median of 10 % (90th percentile 27 %), while the depth errors, which hold noise only, are about 1 % at these depths.
  - The difference comes mostly from the trial duration: 75 % pass when both events chose the same trial duration (73 pairs), 22 % when they chose different ones (139 pairs). A box wider than the transit measures a shallower depth, and the error does not include that.
  - So deeper transits do worse: 55 % of detected pairs pass at radius ratio 0.05–0.1, 34 % at 0.1–0.2.
- **QLP cotrended pairs: three losses.** Per-event detection (0.32 at 0.05–0.1, 0.82 at 0.1–0.2), then the depth test (454 to 274) and the duration test (to 230), then the QLP duo threshold of 16.7 (to 165).
- **TGLC + TGLC: detection.** An event is detected for 0.20 at radius ratio 0.1–0.2 and under 0.01 below it; 163 of 1,980 have both. The consistency tests then remove 58.
- **Detection of the two events is correlated**, as expected for one star: both are detected far more often than the product of the two rates (TGLC 0.1–0.2: 0.149 against 0.037).

What a fractional depth term for same-product pairs would pass (in quadrature with the errors, as the cross-product term is now; counted from the stored measurements, QLP approximate because of the Sector 94 scale):

| Term | TESS-SPOC + TESS-SPOC recovered | QLP + QLP | TGLC + TGLC |
|---|---|---|---|
| none (now) | 0.29 | 0.14 | 0.053 |
| 0.05 | 0.54 | 0.21 | 0.060 |
| 0.10 | 0.65 | 0.26 | 0.068 |
| 0.20 | 0.67 | 0.29 | 0.069 |

Options, none applied:

1. Add a depth term for same-product pairs (0.10 matches the cross-product term). It pairs more null events too, so the QLP duo threshold must be recalibrated on the pilot null runs by the same procedure as on 2026-11-21, and the gate fold searched after the change.
2. Compare the two depths at one common trial duration instead of each event's own. This removes the cause instead of widening the tolerance; it needs new code and the same recalibration.
3. Leave it. Duo completeness for bright, deep transits then stays near 0.3 and is reported as such.

The fold 1 duo containment test is not affected: it counts whether the true period survives in duos that were found.

**Decided 2026-12-01 (operator):** option 2 plus a measured same-product term, with the duo thresholds recalibrated, before the first fold 1 search. Recorded in ADR 0001, "pre-gate design correction of the duo depth test". TESS-SPOC + TESS-SPOC duo completeness on the injections goes from 0.297 to 0.652.

**Decided 2026-12-01 (operator), on the validation question above:** option 2, then the freeze. The error model and the family-wise tolerance are in ADR 0001, "final pre-gate decisions and the freeze". The question about `dev19` is closed: it was rerun alone and converged (521,605 calls, 3,270 s).

## Validation of the final fitter: not accepted by one test; `fit-budget` not merged (2026-12-01T11:45Z)

The rerun (code `d61b6a4`, 87 synthetic injections) fails the corrected, pre-registered criterion on one test of twelve: T14 at |z| < 1 on all 87 fits, 0.839 against 0.683 (p = 0.0012, per-test level 0.004265). It is over-coverage: the T14 errors are too wide in the core. Everything else passes: all 12 tests on the 75 injections both settings fitted, the other 11 on all 87, and 0 of 87 not converged. The table is in ADR 0001, "validation of the final fitter".

By the decision of 2026-12-01 nothing is iterated: the fold 1 gate runs with the fitter as it is, labelled "fitter not accepted by the pilot validation".

**For the operator:**

1. `fit-budget` is not merged into main, because the merge was conditional on a passing validation. The gate runs from a frozen copy of the branch. Merge it, or not?
2. A likely cause, not tested and not acted on (freeze): the factor β is applied to every point of a sector, while T14 is set by ingress and egress, over a time shorter than the duration at which β is measured; the error of T14 is then inflated more than its red noise warrants. Recorded as a known limitation.

**Decided 2026-12-01 (operator):** merge `fit-budget` into main as it is; main is the code the gate runs on. The validation stays recorded as not accepted on 1 of 12 tests, and the gate report carries that label. No further fitter change (ADR 0001).

## 38 stars are in both gate folds (found 2026-12-02; nothing changed)

Found while fixing the fold 1 chain (journal, 2026-12-02T07:15Z). Of the 388 fold 1 stars, 38 were also among the 394 stars searched for fold 0: stars hosting objects of both folds. The folds are frozen by object (`folds.json`), so this follows from the pre-registered split and is not changed.

Two consequences, for the record:

1. **Fold 0's search outputs for these 38 stars are replaced** by the fold 1 search (one search directory per campaign; the search configuration has changed since fold 0). Fold 0 is sealed and is not evaluated again, so nothing reads them; copies of the 228 files were kept, unread, in `<gate>/stages/fold0_inputs/search_observed_of_stars_also_in_fold1/` before the first fold 1 search.
2. **Fold 1 is not fully unseen at the star level.** The light curves of these 38 stars were searched, and some of their fold 0 objects fitted, during the fold 0 attempt and the fitter development on fold 0 inputs. No fold 1 object's result was read then. Whether the fold 1 statistics should also be reported without these 38 stars is the operator's decision; the report states the count.

**Decided 2026-12-02 (operator), on the 38 shared stars:** the fold 1 gate is computed on all objects (primary) and without the 43 objects on the 38 shared host stars (clean subset); it passes only if both pass, and is "inconclusive" if they differ. Only the report step changes (ADR 0001, "host stars shared between folds"). The saved fold 0 copies stay unread.

## Open item: fold 2 and any future split must be grouped by host star (2026-12-02)

The folds were split by object. 43 fold 1 objects sit on 38 host stars that are also in fold 0. Before fold 2 is used, or any new split is drawn:

1. Count the fold 2 objects whose host star is in fold 0 or fold 1 (from the frozen fold files; no result needed).
2. Decide how fold 2 is used: only its clean subset, or the same double computation as fold 1.
3. Any new split is drawn by host star, so that no star is in two folds; the rule goes into the ADR before the split is drawn.

Not done now: the freeze stands, and fold 2 is untouched.

## The fold 1 fetch reused fold 0's TGLC lookup (found 2026-12-02; nothing changed)

Found while measuring the fetch time. `gate-fetch` keeps the TGLC target-list check and the script lookup in `<gate>/tglc_target_lists.parquet` (written 2026-11-16) and `<gate>/tglc_bulk_urls.json` (written 2026-11-21) and skips both steps when the files exist. The fold 1 fetch of 2026-12-01 found fold 0's files and reused them. Counted from the files: they hold 387 and 385 stars, of which 38 are fold 1 stars (the stars in both folds). For the other 350 fold 1 stars no Sector 12-55 TGLC address was looked up, so they have only the TGLC files the MAST API lists (453 TGLC segments among fold 1's 5,613).

- **Effect on the fold 1 result: not examined.** TGLC is used only in a sector with neither a TESS-SPOC nor a QLP light curve (`[stitch] priority`), so the stars affected are those with such sectors between 12 and 55. A missing sector can remove a transit, so this is a possible contributor to the fold 1 misses and to the duo cases; how many objects it touches has not been counted.
- **Required before fold 2:** the two files must be keyed by the star list they were made for (or removed by `gate-prepare`), and a fetch must refuse a lookup that does not cover its stars. Fold 2 is untouched.
- The exploratory campaign does not fetch TGLC (Tmag 10-13.5 stars have QLP), so it is not affected.

## A background artefact promoted as a single event (found 2026-12-02; nothing changed)

Campaign 1 (exploratory, validation incomplete), TIC 168702787, Sector 31, BTJD 2151.05: a promoted single TCE (SNR 40.6, TESS-SPOC) that the follow-up shows is not a dimming of the star. The QLP light curve of the same sector brightens by 1.7 % at the same time, and the TESS-SPOC flux mirrors the product's own background, which rises by 5 % (correlation -0.97 within 0.4 d). Numbers and figure: `<data>/previews/campaign-1/followup/`.

- The background flag (`configs/search.toml [background_flag]`) was not set for this TCE: a 5 % rise is below its excursion rule.
- Two checks would have caught it and are not in the pipeline: the sign and depth of the event in the star's other product of the same sector (2,333 of campaign 2's 11,456 files are TESS-SPOC next to QLP), and the correlation of flux with background over the event.
- **Open for the operator:** whether either becomes a vetting flag (P4), and with what threshold. One case is not a calibration; nothing is changed now.


## b1 (period refinement) rejected; the periodic-fit period problem stays open (2026-12-02)

Operator decision of 2026-12-02: b1 of the fold 1 post-mortem (branch `gate-fixes`, commit `ce3738a`) is rejected as it stands and is not merged. `golge.validation.gate_run.fit_job` run end to end on three fold 1 objects (fold 1 is development data; the sealed fit jobs of attempt 2 were the inputs), each with `[fit] period_refine` false and true and everything else as committed on `gate-fixes`; one worker, idle priority, no fit beside a campaign search except the 17 minutes journaled on 2026-12-02. Drift: the search's recorded event times minus the fitted ephemeris, over the events within two durations of it. Archive values: the fold file.

| Object | Setting | Fitted period (d) | Archive (d) | Fit - archive (d) | in fit errors | T14 fit (h) | T14 archive (h) | Events within 2 T14 of the fitted ephemeris | Median drift (min) | Largest drift (min) |
|---|---|---|---|---|---|---|---|---|---|---|
| TOI-4994 b | without b1 | 21.493135 +- 0.000027 | 21.491984 | +0.001151 | +42.6 | 6.54 +- 0.30 | 4.45 | 15 | -33.2 | 451.4 |
| TOI-4994 b | with b1 | 21.548189 +- 0.000182 | 21.491984 | +0.056205 | +309.4 | 6.59 +- 0.86 | 4.45 | 4 | -58.0 | 118.2 |
| TOI-707 b | without b1 | 52.798042 +- 0.000186 | 52.799180 | -0.001138 | -6.1 | 7.45 +- 0.53 | 6.21 | 13 | +1.6 | 748.4 |
| TOI-707 b | with b1 | 52.803373 +- 0.000050 | 52.799180 | +0.004193 | +84.3 | 9.18 +- 0.86 | 6.21 | 12 | +6.3 | 732.6 |
| TOI-4940 b | without b1 | 25.867521 +- 0.000046 | 25.867811 | -0.000290 | -6.2 | 5.16 +- 0.23 | 4.29 | 17 | +20.8 | 572.6 |
| TOI-4940 b | with b1 | 25.741108 +- 0.001322 | 25.867811 | -0.126703 | -95.9 | 3.17 +- 4.28 | 4.29 | 7 | +215.1 | 664.9 |

- With b1 the fitted period is further from the archive value in all three cases; T14 is not improved.
- Why was not examined: the fitted periods with b1 lie outside the recorded refined prior half-widths around the search period, so the refinement replaced the period before the fit.
- The multi-season injection validation was not run (operator: skip). The record is in the branch report (`docs/reports/p3-gate-fixes-branch.md` on `gate-fixes`).
- **Open item:** the periodic fit's period. Without b1 it is 6 to 43 fit errors from the archive value on these three and T14 is 0.9 to 2.1 h long (post-mortem section b). No fix is proposed here.
- a1 to a4 on `gate-fixes` are not affected by this decision; a4's value and a1's minimum-cases threshold wait until fold 2 is planned.

## Found by the first triage of the two campaigns (2026-12-02; report level, nothing changed)

Exploratory, validation incomplete. The triage is `scripts/p3_campaign_triage.py` with `configs/exploratory.toml [triage]`: report columns only.

- **The non-positive-flux segment rule does not see QLP.** `configs/detrend.toml nonpositive_segment_limit` drops a segment when more than 0.5 % of its good cadences have flux <= 0. In QLP files such cadences are not numbers, so the fraction is 0 and the segment is kept: campaign 2, TIC 54233891 and TIC 358115075, flux down to 0.0001-0.003, 1-4 % of cadences below 0.1, 1-45 % not a number (33-45 % in four sectors of TIC 54233891); both were promoted as duos with depths of 707 and 767 ppt. The report rule `[triage.bad_flux]` (minimum flux at or below 0.1) catches them. **Open:** whether the mask rule should also count non-finite or near-zero cadences; that changes the search and is the operator's decision.
- **A sector numbered 1751.** 189 TESS-SPOC files of campaign 2 are named `...-s1751_tess_v1_lc.fits` in the official bulk-script index and cover BTJD 4055-4063 (about 4 days at 200 s). The pipeline reads them as Sector 1751 and searches them. Not examined: what these files are and whether the sector number should be mapped. No promoted TCE read by hand lies in them.
- **Events at the same time on several stars.** Campaign 2, Sector 71, BTJD 3252.7-3253.0: three stars (TIC 63082131, 408813027, 293277688) show the same long shallow dip before a short data gap, in both products; two of the four triage survivors are these. No rule looks at coincidence in time across stars.
- **An eclipsing binary passes the repeating-events rule** when the search promotes only two of its eclipses as singles (TIC 386838610, 13.77 d): the rule counts promoted event times, not the dips in the light curve.
- **The edge limit (1 day) is a first choice.** It removes the one event read as worth a closer look (TIC 63015614, Sector 46, 0.98 d before the orbit gap) and 14 others that fail no other rule in campaign 2.

## Open items for the next pipeline revision (operator decision of 2026-12-02; nothing changed now)

Recorded from the first triage of the two exploratory campaigns. None is implemented; each changes the search or the triage and waits for the next revision.

1. **The non-positive-flux mask rule must count not-a-number and near-zero cadences.** `configs/detrend.toml nonpositive_segment_limit` counts only cadences with flux <= 0 among the finite ones, so a QLP segment whose bad cadences are not numbers is kept (campaign 2: TIC 54233891, TIC 358115075). The revision has to define the fraction over all otherwise good cadences, including not-a-number ones, and a near-zero level, and re-measure what it removes on the pilot (the rule was set there: 6 of 111 TGLC segments, no QLP or TESS-SPOC segment).
2. **A same-time-across-stars rule for the triage.** Campaign 2, Sector 71, BTJD 3252.7-3253.0: three stars show the same dip in both products. A report column that counts the stars of the same CCD-sector with an event at the same time would mark them; the time tolerance and the count need a rationale.
3. **The edge rule needs calibration.** `[triage.edge] edge_days = 1.0` is a first choice; in campaign 2 it is the only rule set on 14 TCEs for review, among them TIC 63015614. To be calibrated on the injections (the recovered fraction against the distance to an edge) before it is used for anything but a report.

## Sector 1751 is a non-regular entry and is now excluded from the indexed path (2026-12-02)

Confirmed on the official sector table (https://heasarc.gsfc.nasa.gov/docs/tess/sector.html, read 2026-12-02T18:10Z): entry "s1751", pointing "Ecliptic", 2026 Jan 15 to 2026 Jan 22, comment "3I/ATLAS observations". It is the entry Phase 1b excluded from baselines (`configs/selection.toml [baseline] non_regular_sectors = [1751]`). The indexed path did not apply that list: TESScut returned 1751 for the field of campaign 2 and the TESS-SPOC bulk page has a script for it, so 189 TESS-SPOC files were fetched and searched.

- **Fixed for later campaigns:** `explore-select` drops the non-regular entries from the field's sectors (`golge.campaign.explore.regular_sectors`, with a test). Campaign 2 was not rerun: its outputs keep the 189 files.
- **Effect on campaign 2:** 3 of its 7,506 promoted TCEs have their event in Sector 1751, all singles: TIC 19067736 (SNR 60.2) and TIC 17814605 (SNR 18.9), both on stars set aside for more than 20 TCEs, and TIC 67394414 (SNR 11.8), left for review and removed by the triage. None is among the triage survivors, the twelve confirmed TCEs or the figures read by hand. Whether the 189 files changed any other TCE of those stars (the detrending is per sector, the periodic search is not) was not examined.
- Campaign 1's field has no such entry.


## The Gaia DR3 fallback is broken; Gaia DR4 is public: proposal, nothing implemented (2026-12-06)

**What was measured** (TAP_SCHEMA of the two documented services, `configs/endpoints.toml`, read 2026-12-06T00:35Z; on 2026-12-02 the ESA archive answered every query with HTTP 429):

| Service | `gaiadr3` tables | `gaiadr4` tables | Tables the adapter needs |
|---|---|---|---|
| ESA (`gaia_esa`) | 91 | 120 | `gaiadr3.gaia_source`, `gaiadr3.dr2_neighbourhood`, `gaiadr3.astrophysical_parameters`: present. `gaiadr4.gaia_source`, `gaiadr4.dr3_neighbourhood`: present |
| ARI (`gaia_ari`) | 0 | 58 | `gaiadr4.gaia_source` (123 columns), `gaiadr4.dr3_neighbourhood`: present. No DR3 table |

- **The fallback is broken.** `golge.catalog.gaia.GaiaDR3` names `gaiadr3.gaia_source` and `gaiadr3.dr2_neighbourhood` in its queries; `_validation_fetch` falls back to `gaia_ari` when the ESA archive fails, and ARI no longer has those tables. A fetch that needs the DR3 match while the ESA archive refuses now fails instead of falling back. The comment in `configs/catalogs.toml [gaia]` ("gaia_ari is the documented fallback") is no longer true for DR3.
- **Today the configured path works:** the ESA archive answered a DR3 cone query and a DR3 parameter query on 2026-12-06 (one of five metadata queries got HTTP 503, so it is still loaded).
- **DR4 at both services:** the ten columns of `[gaia] source_columns` (`source_id`, `ra`, `dec`, `parallax`, `parallax_error`, `pmra`, `pmdec`, `phot_g_mean_mag`, `bp_rp`, `ruwe`) exist under the same names in `gaiadr4.gaia_source` at ARI. `gaiadr4.dr3_neighbourhood` has `source_id`, `dr3_source_id`, `angular_distance`, `magnitude_difference`, `proper_motion_propagation`, `probable_match`. No table named `gaiadr4.astrophysical_parameters` was seen at either service, and no `dr2_neighbourhood` in `gaiadr4`. The DR4 documentation was not read: the meaning of the columns, the reference epoch and whether the definitions (RUWE, the photometry) match DR3 are UNVERIFIED.
- One star as an example of what a release change does (TIC 63015614): parallax 4.305 +/- 0.023 mas (DR3) against 4.2556 +/- 0.0076 mas (DR4), 2.0 of their combined uncertainty; RUWE 1.39 (DR3) against 1.07 (DR4), which lies on either side of a limit of 1.25 or 1.3 if one were used.

**Proposal for the `CatalogRelease` adapter (not implemented; needs the operator's decision):**

1. **One Gaia adapter, the release in the configuration.** `GaiaDR3` becomes a release-parameterised class (`release`, `schema`, the source table, the cross-match table with the names of its two identifier columns), with one table per release in `configs/catalogs.toml` (`[gaia.releases.DR3]`: `gaiadr3`, `dr2_neighbourhood`, `dr2_source_id` -> `dr3_source_id`; `[gaia.releases.DR4]`: `gaiadr4`, `dr3_neighbourhood`, `dr3_source_id` -> `source_id`). `[gaia] release` chooses one; `provenance_url` and `release` are recorded with every match as now. This keeps the promise of `CatalogRelease` ("a change of release is a configuration change only"), which the hard-coded schema breaks today.
2. **The identifier chain.** The TIC carries DR2 identifiers. To DR4 there are two hops, DR2 -> DR3 (`gaiadr3.dr2_neighbourhood`, ESA only) and DR3 -> DR4 (`gaiadr4.dr3_neighbourhood`, both services), or the stored `gaia_dr3_id` of a selection as the starting point (the pilot, gate and injection selections have it). The choice of the counterpart (today the smallest angular distance, `best_dr3_match`) would need its DR4 form decided: `probable_match` if the documentation defines it as the recommended counterpart, else the same smallest-distance rule. The selection columns stay named by release (`gaia_dr3_id`, new `gaia_dr4_id`); none is overwritten.
3. **The fallback per release.** A fallback endpoint is valid only if it serves the configured release: DR3 -> ESA only (no fallback; a refused ESA archive stops the step with a clear message instead of failing inside ARI); DR4 -> ESA, then ARI. The fallback list moves from the code (`_validation_fetch`) to `[gaia.releases.<release>] endpoints`.
4. **Which DR3 source remains for reproducing earlier results:**
   - the stored selections: the `selection.parquet` of the pilot, the gate and the injection campaign holds `gaia_dr3_id`, the match distance and `gaia_endpoint`, so those results are reproduced without any Gaia query (campaigns 1 and 2 never used Gaia);
   - the ESA archive, which still serves the whole `gaiadr3` schema (91 tables on 2026-12-06), as the one live DR3 source;
   - a third source would have to be added from a documentation page first (the VizieR mirror in `configs/endpoints.toml` was unreachable on 2026-12-02 and was never used for Gaia in the pipeline). Proposed only if the ESA archive drops DR3 or stays unreliable: then a local extract of the DR3 rows of every star ever selected (a few thousand rows, fetched once from ESA, kept under `<data>/catalogs/` with its query, date and checksum) is the simplest durable source.
5. **Before any switch to DR4:** a comparison on the stars already selected, as Phase 1b compared the two archives (`docs/reports/p1b-gaia-archives.md`): how many DR3 identifiers have no or several DR4 counterparts, and how the Gaia-based selection columns change, in units of their uncertainties. The gate's selection rules are pre-registered with DR3, so the folds stay on DR3; DR4 would start with a new pipeline revision or a new exploratory campaign, by decision.

Nothing was changed: `[gaia] release = "DR3"`, `endpoint = "gaia_esa"`. The exploratory campaigns are not affected: they draw their targets from the TIC and the product indexes and fetch through the indexed path, with no Gaia query (the selection of campaign 2 has no Gaia column). The match is used by the pilot, gate and injection fetches (`_validation_fetch`).

## Night of 2026-12-06: three open items now have report columns; three points for the operator

**Report-level forms of the open items of 2026-12-02** (`configs/exploratory.toml [triage]`, `docs/reports/p3-triage-calibration.md`). The pipeline itself is unchanged, so the items stay open for the next revision:

1. *Not-a-number and near-zero cadences.* The triage column `bad_flux_fraction` counts them among the unflagged cadences of the event's segment (2 % or more sets the rule). The mask rule `nonpositive_segment_limit` still does not see them: of the 14,581 QLP segments of campaigns 1 and 2, 40 have 2 % to 99 % such cadences and are searched; 174 are entirely not-a-number.
2. *Same time across stars.* The column counts the other stars of the CCD-sector with a single-event detection within 0.25 d and compares with the number expected for uniform times. It marks 886 of the 7,506 promoted TCEs of campaign 2 and 471 of the 2,677 of campaign 1. It misses a TCE whose fitted time lies off the centre of the pile-up (TIC 408813027, ratio 1.95 against the level of 2.4).
3. *Edge.* 0.45 d from the readings, not from injections.

**A finding of the same-time count, for the masks:** the largest pile-ups are not the systematic that motivated the rule but the orbit boundaries. In Sector 71, camera 4, CCD 3, about 380 of the 909 stars with a detection have one within 0.2 d after the gap between the orbits, and about 270 at the end of the sector. The 6 h the masks trim at an edge (`configs/detrend.toml edge_trim_hours`) do not remove these ramps in that CCD-sector. Not examined further; nothing changed.

**Points that need the operator's decision:**

- **"No deletion" and "the 20 GB raw budget" together.** The budget is enforced by the pipeline's own eviction of re-fetchable raw FITS (ADR 0006). Campaign 3 passes the budget, so the pipeline evicts during its fetch and bases. I took the instruction to mean that I delete nothing and the campaigns run as campaign 2 did. If no eviction at all was meant, the budget has to be raised for these campaigns (about 45 to 50 GiB of raw files for campaign 3).
- **Rule 4 of the field rule ranks by the most sectors.** The first fields therefore have 16, 13 and 10 sectors and no basis at all: each is a campaign of about a day, not of a night, and the bases dominate. If several campaigns a night are wanted, the rule needs a term for cost (for example the most sectors among fields with at most N sectors, or the fewest bases to build).
- **The same-time level** (2.4 times the expected count) separates the readings by a thin margin (2.09 against 2.74). It could be fixed more firmly on the injections, where the true events are known.

## `explore-bases` takes an empty TIC answer as "no candidates" (2026-12-06; pipeline unchanged)

**What happened.** In campaign 3 the one TIC query that `explore-bases` makes for the field (`_explore_field_tic`, a `tic.bright_cone` request to MAST) came back empty at 2026-12-06T05:35Z: a `NoResultsWarning` in the log, no error. The step went on with no candidate, recorded all 24 CCD-sectors of the addendum as "fewer than basis_min basis stars" with empty plans, and ended with exit 0; the search started without any basis. The same query repeated an hour later returned the 6,009 stars of the target draw. Details and the recovery are in the supervision log (2026-12-06T06:50Z).

**Why it matters beyond that night.** A "no basis" summary is a recorded decision: `status` reads it from `gate_bases/retention/` and the CCD-sector is never built again, for any campaign. One empty answer from a service therefore turns into permanent decisions that look like measurements.

**What was done (within the night's rules: tonight's scripts, nothing in the pipeline).** The false records were moved aside, not deleted, and the chain script now checks every `explore-bases` attempt (`scripts/p3_campaign_bases_check.py`): an attempt whose decisions all come from empty plans, or whose log holds the empty-answer warning, has those decisions withdrawn and is retried as a network failure.

**Proposed for the next pipeline revision, not implemented:**

1. `explore-bases` should stop with an error when the field's TIC query returns fewer stars than the campaign has selected stars (the selection was drawn from that same query, so fewer is impossible). The same test belongs wherever a catalogue answer is the denominator of a decision.
2. A "no basis" summary should record how many candidates were available and how many were looked up, so that "no star on this CCD" and "no answer from the catalogue" cannot be confused afterwards. The 24 withdrawn summaries hold neither number.
3. `gate-bases` uses a MAST cone query per CCD-sector instead of the field query; whether an empty cone answer can produce the same false decision there was not examined (the gate directory was not opened). It should be checked before the next `gate-bases` run. Whether any earlier "no basis" decision has an empty plan was not examined either.

**Question for the operator:** whether the earlier "no basis" decisions (the frozen policy and the fold 1 addendum) should be audited for empty plans. It is a read-only check of `gate_bases/retention/*_plan.parquet` row counts and touches no sealed file; I have not run it because it was not asked for and the directory serves the gate.
