# Gate version 2 on fold 1: a check of the code (development data)

2026-12-21. Label: exploratory, validation incomplete. Fold 1 was used by gate attempt 2 and is development data: this check is reported, not scored, and logs no gate attempt. Fold 2 was not read. This is step 3 of [p4-gate-v2-proposal.md](p4-gate-v2-proposal.md).

Script: `scripts/p4_gate_v2_fold1.py` (`objects`, `fits`, `report`) and `golge gate-duo-injection --fold 1`. Outputs: `<gate>/v2_dev/fold1/` and `<gate>/gate_fold1_injected_duos.json`. Intervals are 95 % Clopper–Pearson.

## Result

| Test | Fold 1 under version 2 | Level | Passes |
|---|---|---|---|
| Detection (single and duo routes, calibration 0.75) | 39 of 45 (0.867; 0.732 to 0.949) | ≥ 0.8 | yes |
| Duo containment (injected fallback, section 4) | 187 of 187 (0.980 to 1.000) | ≥ 0.9 | yes |
| Coverage and bias, T0 | 11 fits; 0.73 within 1 σ, 1.00 within 2 σ; bias 0.30 σ | family-wise 0.05 | yes |
| Coverage and bias, k | 14 fits; 0.93, 0.93; bias 1.36 σ | family-wise 0.05 | yes |
| Coverage and bias, T14 | 14 fits; 0.86, 1.00; bias 1.14 σ | family-wise 0.05 | yes |
| Coverage and bias, period | not applicable (no scored fit has a period; amendment of 2026-12-21) | none | not judged |
| Convergence | 14 scored fits, none failed | ≤ 0.2 | yes |

**Verdict: passed** (reported, not scored), under the section 6 amendment of 2026-12-21. Before the amendment the code computed "failed", only because the period test had no case; see the last section.

## What the run shows the code does

- **Host overlap (section 5):** 43 of fold 1's 407 objects lie on stars that also host an object of fold 0; they are left out of every test and listed by name (TOI components by their TOI number). The count is made at run time from the folds' TIC columns, as the amended proposal says fold 2's will be.
- **Routes (section 2), among the 364 kept objects:** single 43, duo 2, periodic only 206 (reported, not scored), below threshold 73, not covered 40. Stage 1 counted 45 objects as detectable; version 2 counts 46 before the host exclusion and 45 after it.
- **Detection by covered epochs (information):** 1 epoch, 2 of 2; 2 epochs, 7 of 9; 3 or more, 30 of 34.
- **Detection at the information factors (information):** at calibration 1.0, 39 of 63 (0.62); at 0.69, 38 of 41 (0.93).
- **Duo test (section 4):** 22 objects are duo cases, of which 3 count under version 2 (1 contained). With fewer than 10, the fallback applies: 2 duos injected into each of the 301 fold-1 stars on which a duo with exactly two covered epochs in two seasons can be drawn (seed 20261221), 602 in all; 187 recovered by a promoted duo TCE on both epochs, 0 search failures. All 187 contain the injected period among their surviving aliases. Containment is not trivial: a recovered duo keeps a median of 4 of its 35 aliases (90th percentile 19).
- **Fits (section 6):** 17 fit jobs; 16 reuse attempt 2's fits (same TCE), 1 was fitted anew. 14 are scored (13 single, 1 duo); the 3 periodic fits are reported, not scored, with their period labelled "not validated". T0 has 11 cases because 3 objects carry a known TTV and skip T0, as before.

## Faults the check found, fixed before this report

1. **Objects without an archive name were listed as "None".** The TOI components (b and c) carry only a TOI number. Reports now name them `TOI-<n>` (`gate_run.object_label`). Labels only; no number changes.
2. **Detection at the information factors used the stage-1 match.** It counted the stage-1 `recovered` column instead of the version 2 match. Old (wrong) and new values: at 1.0, 43 of 63 → 39 of 63; at 0.69, 38 of 41 both times. Information only; the scored detection always used the version 2 match.

Both have tests (`tests/unit/test_gate_v2.py`).

## The period test had no case under section 6 (decided)

Section 6 keeps the four parameters' tests and scores them on single and duo fits only. Neither kind of fit has a period parameter: a single fit has one event, and a duo fit fits the two mid-times (`t0`, `t0_2`), because the period is one of the duo's aliases. Only periodic fits measure a period, and section 6 leaves them out. So the period test can never have a case under version 2, and `gate.evaluate` fails a test with no case. **As written, fold 2 would fail by construction.** This is a gap in the proposal, not a code fault.

The options put to the author:

- **A (recommended): the period test is not applicable in version 2.** It is reported as "not applicable: no scored fit kind has a period", and the gate is judged on T0, k and T14. The per-test level stays as computed for four parameters (alpha 0.00427), which is stricter than recomputing it for three; no level is relaxed. Period accuracy is tested by the duo containment test (the alias set) and the periodic fits are reported, as section 6 already says. On fold 1 this gives: passed.
- **B: a duo period.** Take P = (t0_2 − t0) / n, with n = round(separation / published period) and its error from the two mid-time errors. This uses the published period to pick n, so it tests timing more than period. It also adds a new rule with few cases: fold 1 has 1 scored duo fit, so a minimum number of cases would be needed as well.
- **C: keep the text as written.** Fold 2 then fails whatever the fits show.

**Decision (author, 2026-12-21; option A):** the period test is not applicable in version 2, and section 4's alias containment takes its place for duos (187 of 187 here). Periods from the periodic fitter are labelled "not validated" in stage 2 until its fault is fixed. It is written as a dated amendment to section 6 of the proposal, made after this check and before fold 2 was read. The per-test level is unchanged (alpha 0.00427 for each test). With it, the fold-1 report above was rerun: passed.
