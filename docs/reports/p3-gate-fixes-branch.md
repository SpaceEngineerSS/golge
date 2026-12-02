# Gate fixes branch `gate-fixes` (2026-12-02)

Proposals a1-a4 and b1 of the fold 1 post-mortem (`docs/reports/p3-gate-fold1-postmortem.md`, section 4), each as its own commit with its own tests. Nothing here is adopted: every change is the operator's to accept, change or drop. The branch is not merged.

No data was read for this work: no light curve, no search output, no sealed fold output, and nothing of fold 2. Every test input is a small synthetic array or table, labelled synthetic. No fold was re-scored with these changes, so no number below is a gate result.

Every commit changes `src/` or `configs/`, so the gate state (configuration hash and tree hashes) changes with each; a gate attempt under this code is a new state and, by the attempt rule, needs an unused fold.

## Commits

| Fix | Commit | Subject |
|---|---|---|
| a4 | `804f858` | Add a configurable calibration factor to the gate's expected SNR, default none |
| a1 | `d1ad449` | Count a gate duo case only when two detectable epochs in two seasons are covered |
| a2 | `865eb64` | Match a gate duo case to a promoted duo on both epochs before the nearest event |
| a3 | `7ecafa1` | Require a periodic TCE's period to match the archive period or a small ratio of it |
| b1 | `ce3738a` | Refine a periodic fit's period on the search's per-epoch events before sampling |

Every commit went through the pre-commit hook (ruff, ruff format, mypy, pytest): all passed. Test count at the head of this report: 484 tests collected (3 deselected by the default markers), 17 of them added on this branch; the hook ran the whole default suite at each commit.

## a1. Duo denominator and the minimum number of cases

**What changed.** `golge.validation.gate_run.object_row` now records, per object, the season of each covered epoch (`evaluate.epoch_seasons`, sectors grouped as the gate pool groups them, `[duo_cases] season_gap_days`), whether each covered epoch is expected-detectable on its own (`gate_run.epoch_detectable`: the epoch's own noise and cadence, the threshold of its own sector's product, uncotrended when that sector was left uncotrended), and `duo_recoverable`: a flagged duo case with exactly two covered epochs, in different seasons, both expected-detectable. `gate_run.duo_rows` selects the cases that count, used by `_statistics` (so `subset_gate` and `split_gate`) and by `gate-report`. `gate.duo_containment` now reports `status` "passed", "failed" or "limitation"; below the minimum the test is a limitation and `gate.evaluate` leaves it out of the verdict. `gate-report` counts add `duo_cases_counted` and `duo_denominator`.

**Config.** `[gate] duo_denominator = "recoverable"` ("flagged" is the pre-registered rule); `[gate] duo_min_cases = 10`, moved from `[duo_cases] min_cases`, value and rationale unchanged.

**Tests** (`tests/unit/test_gate_run.py`). A two-season, detectable synthetic duo counts; it does not when too shallow, with one covered epoch, with both epochs in one season, or when not flagged. The denominator switch selects 1 or 3 of a synthetic table, and refuses an object table without the new column. Three cases give "limitation" and the gate can pass; with `duo_min_cases = 0` the same cases fail, as the code did before.

**For the operator.**
- `min_cases = 10` was in `configs/validation.toml` since 2026-11-15 but no code read it: before this branch the duo test passed or failed on any number of cases, including 0. Implementing the rule as written changes the verdict computation. `duo_min_cases = 0` restores the old code's behaviour.
- With the recoverable denominator and a minimum of 10, a fold like fold 1 (3 recoverable cases) reports the duo test as a limitation, so the gate's duo requirement is not tested by the gate folds at all. Whether that is acceptable, or whether the duo test should come from the injections, is the operator's decision.
- A two-epoch QLP duo is judged per epoch against the QLP duo threshold, as the object-level rule already does; that compares a single-event SNR with a pair threshold. Kept for consistency, not re-derived.
- Sealed object tables written before this branch lack `duo_recoverable`; `gate-report` with the recoverable denominator refuses them (it does not silently fall back).

## a2. Duo match prefers a promoted duo on both epochs

**What changed.** New `evaluate.match_duo`: the promoted duo TCE whose two events lie, within the existing tolerance (`match_duration_fraction` x duration), on the two covered epochs, one each; among several, the one whose larger offset is smallest. `gate_run.match_object` uses it first for a flagged duo case and falls back to `evaluate.match`.

**Config.** `[gate] duo_match_prefers_pair = true` (false: the pre-registered nearest-event rule).

**Tests.** A synthetic TOI-4600 c layout (a promoted duo and a promoted single on its first event, a hair nearer): the duo is matched and the case contained; with the switch off the single is matched and the case is not contained, as on fold 1; a non-duo object still takes the nearest event. `match_duo` needs one event on each epoch, two epochs, a duo TCE, and promotion.

**For the operator.** Whether to adopt it. The rule applies only to flagged duo cases.

## a3. Periodic TCEs must agree in period

**What changed.** `evaluate.match` takes an optional `PeriodRule`. With it, a periodic TCE matches only if its period over the archive period is one of the allowed ratios within the tolerance (`evaluate.period_ratio`), and its events fall on at least two covered epochs (on the one, when one is covered). Without it the rule is unchanged. `gate_run.periodic_rule` builds the rule from the configuration; the object row records `matched_period_ratio` ("1/1", or the alias ratio such as "3/2").

**Config.** `[gate] periodic_match_by_period = true` (false: pre-registered rule); `periodic_period_ratios = [[1, 1], [1, 2], [2, 1], [1, 3], [3, 1], [2, 3], [3, 2]]`; `periodic_period_rel_tolerance = 0.01` (the benchmark's period tolerance, as `alias_period_rel_tolerance`).

**Tests** (`tests/unit/test_gate_evaluate.py`, `test_gate_run.py`). A synthetic TOI-2095 c layout: a 17.66 d TCE landing on one covered epoch of a 28.17 d object matches under the old rule and not under the new one (ratio 0.627, 6 % from 2/3). A TCE at the period, and one at 3/2 of it, match on three epochs; the right period on only one of two covered epochs does not. TOI-4504 c's fold 1 ratio, 1.497, is recorded as "3/2".

**For the operator.**
- Alias matches (ratio other than 1/1) still count as recovered and are still fitted, so their period and radius-ratio z-scores enter the coverage tests (TOI-4504 c gave a radius-ratio z of -13.5 on fold 1). Whether an alias match counts as a detection, and whether its fit enters coverage, is not decided here.
- The ratio list and tolerance are a proposal.

## a4. Calibration factor of the expected SNR

**What changed.** `evaluate.expected_snr` takes a calibration factor; `object_row` passes `[expected_snr] snr_calibration` and records it per object (`snr_calibration`). The factor scales the expected SNR before the detectability cut (and, since a1, before each epoch's cut).

**Config.** `[expected_snr] snr_calibration = 1.0`, the pre-registered behaviour. The comment says that the fold 1 value 0.69 is in-sample and must not be adopted, and that any other value must be measured on the injections (synthetic, independent of the gate folds) and is the operator's decision.

**Tests.** The default is 1.0; a factor of 0.5 halves the expected SNR and turns a synthetic object from detectable (about 24 against 15.4) to not detectable.

**For the operator.** The value. No calibration was measured on this branch: that needs the injection outputs, which were not read.

## b1. Period refinement before a periodic fit

**What changed.**
- `golge.validation.fits.refine_ephemeris`: from the search's recorded single events (time, time error, SNR), it assigns events to epochs of the current ephemeris within `period_refine_window_durations` x T14 + `period_refine_window_sigmas` x |epoch| x sigma_P (at most half a period), keeps the highest-SNR event per epoch, fits time = T0 + epoch x P by weighted least squares (`linear_ephemeris`; the covariance scaled up by the reduced chi-square when there are more than two epochs), drops the worst event while it lies more than `period_refine_clip_sigmas` of its error from the line (keeping at least two), and repeats the selection on the new ephemeris until it is stable. The prior half-width is `period_prior_sigmas` x sigma_P, floored at `period_refine_floor_steps` search grid steps (`step_fraction` x T14) over the epoch span. Fewer than two epochs: None, and the present prior is kept.
- `fits.Start` has `period_half_width`; `prior_transform` uses it when set, otherwise the old +-5 search errors.
- `gate_run.refine_tce` reads the star's `tic<ID>_events.parquet` rows, gives each event its time error (search-pass events record none; theirs is then `step_fraction` x duration / sqrt(12), the standard deviation of a uniform error over one box-centre step), and returns the TCE with the refined T0 and period plus a record. `fit_job` calls it before computing the fit windows and the start, and writes the record into the fit output (`period_refinement`).

**Config** (`[fit]`): `period_refine = true` (false: the present prior), `period_refine_window_durations = 1.0`, `period_refine_window_sigmas = 3.0`, `period_refine_clip_sigmas = 5.0`, `period_prior_sigmas = 5.0`, `period_refine_floor_steps = 1.0`, each with its rationale.

**Tests** (`tests/unit/test_period_refinement.py`; all inputs synthetic and labelled). A synthetic periodic transit (P = 21.49 d, k = 0.035, about 9 SNR per transit) seen around epochs 0, 1, 59, 60, 117 and 118 (three seasons about 1,250 days apart), and a start as a one-season search would give it (period 0.004 d long, error 0.07 d):
- with the present prior the fit settles on a wrong mode (period z beyond 5 or T0 z beyond 5; on the development run, period z = -10.1 with T0 0.67 d off);
- with the refined prior (from six synthetic event times with 0.01 d scatter plus two stray events, which are dropped) the period and T0 are within 3 sigma and T14 within 0.03 d of the injected 0.2 d (development run: period z 0.2, T0 z 1.0);
- the refinement drops the strays, needs two distinct epochs, and the floor gives a non-zero width for a two-epoch fit with negligible errors;
- the prior uses the refined half-width when set and the old one otherwise; the refinement is skipped when switched off, for non-periodic TCEs, and without events.
Each of the two fit tests runs in about 20-30 s (nlive 60, dlogz 2).

**For the operator, and what was not verified.**
- The demonstration is one synthetic configuration and one noise seed; the walk of the present prior depends on the sampler's path, so that test documents the failure on this case rather than proving it in general. A validation on injections spanning several seasons (the post-mortem's requirement) was not run: it needs data and run time.
- `fit_job` itself was not run (it needs a star's light curve and search outputs); its new lines are covered only through `refine_tce`.
- It was not checked that fold 1's periodic TCEs have enough recorded events (SNR above 5) per epoch for the refinement; the post-mortem's tables suggest they do (11-16 events), but that was not re-read.
- The tolerances and multiples are proposals with rationale, not tuned.

## b1 rejected (operator decision, 2026-12-02)

**b1 is rejected as it stands and is not merged.** `golge.validation.gate_run.fit_job` run end to end on three fold 1 objects (fold 1 is development data; the sealed fit jobs of attempt 2 were the inputs), each with `[fit] period_refine` false and true and everything else as committed on `gate-fixes`; one worker, idle priority, no fit beside a campaign search except the 17 minutes journaled on 2026-12-02. Drift: the search's recorded event times minus the fitted ephemeris, over the events within two durations of it. Archive values: the fold file.

| Object | Setting | Fitted period (d) | Archive (d) | Fit - archive (d) | in fit errors | T14 fit (h) | T14 archive (h) | Events within 2 T14 of the fitted ephemeris | Median drift (min) | Largest drift (min) |
|---|---|---|---|---|---|---|---|---|---|---|
| TOI-4994 b | without b1 | 21.493135 +- 0.000027 | 21.491984 | +0.001151 | +42.6 | 6.54 +- 0.30 | 4.45 | 15 | -33.2 | 451.4 |
| TOI-4994 b | with b1 | 21.548189 +- 0.000182 | 21.491984 | +0.056205 | +309.4 | 6.59 +- 0.86 | 4.45 | 4 | -58.0 | 118.2 |
| TOI-707 b | without b1 | 52.798042 +- 0.000186 | 52.799180 | -0.001138 | -6.1 | 7.45 +- 0.53 | 6.21 | 13 | +1.6 | 748.4 |
| TOI-707 b | with b1 | 52.803373 +- 0.000050 | 52.799180 | +0.004193 | +84.3 | 9.18 +- 0.86 | 6.21 | 12 | +6.3 | 732.6 |
| TOI-4940 b | without b1 | 25.867521 +- 0.000046 | 25.867811 | -0.000290 | -6.2 | 5.16 +- 0.23 | 4.29 | 17 | +20.8 | 572.6 |
| TOI-4940 b | with b1 | 25.741108 +- 0.001322 | 25.867811 | -0.126703 | -95.9 | 3.17 +- 4.28 | 4.29 | 7 | +215.1 | 664.9 |

- With b1 the fitted period is further from the archive value in all three cases, by 0.056, 0.004 and 0.127 d against 0.0012, 0.0011 and 0.0003 d without it. T14 is not improved (worse in two, with an error of 4.3 h in the third).
- Without b1 the period is still 6 to 43 fit errors from the archive value and T14 is 0.9 to 2.1 h long: the periodic-fit period problem of the post-mortem stays open.
- Why b1 moves the period was not examined. The fitted periods with b1 lie well outside the refined prior half-widths recorded with them (0.0010, 0.0035 and 0.0030 d) around the search period, so the refinement itself replaced the period before the fit; which events it kept was not read.
- The multi-season injection validation was not run (operator: skip). `scripts/p3_b1_validation.py` is committed as written and has never been run.
- The synthetic test of the b1 commit passes on its one configuration and seed; these three real cases contradict it.

## Not done

- No fold was re-scored and no fit was rerun; the post-mortem's in-sample numbers were not reproduced with this code.
- Fix a5 (detection reported by number of covered epochs) and b3 (TGLC lookup files) are outside this branch.
- Nothing was merged or pushed.
