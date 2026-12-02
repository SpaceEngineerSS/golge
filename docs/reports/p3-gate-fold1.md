# Validation gate, fold 1: report (2026-12-02)

**Verdict: failed.** The primary computation and the clean subset both fail, so the joint verdict is "failed" (ADR 0001, "host stars shared between folds").

**Label: fitter not accepted by the pilot validation (T14 over-covered at |z| < 1).** The fitter was merged as it is; its pilot validation was not accepted on 1 of 12 tests (ADR 0001, "validation of the final fitter").

No candidate may be exported: the gate has not passed on the current code and configuration. By the operator's instruction the work stops at this report; nothing below was investigated further, and no cause is claimed.

## What was run

- **Fold 1** of the frozen folds (sha256 `29a1e0ab…`): 407 archive objects on 388 host stars. All 388 stars were searched (0 failed).
- **Attempt 2** in `gate_attempts.jsonl` (attempt 1 is the stopped fold 0 attempt), sealed in `<gate>/sealed/fold1_attempt2`. State: search configuration `280a2c16…`, source tree `2cc9dd07…`, configuration tree `112dbe3d…`. Code: main at `81cc34a`.
- **Sealed procedure kept.** `gate-evaluate --fold 1` wrote only into the sealed directory; `gate-report --fold 1` was its only reader. The evaluation was interrupted once by an accidental shutdown of the machine (12 of 22 fits done) and resumed under the same state as the same attempt.
- **Source of the numbers:** `<gate>/gate_fold1_report.json` (sha256 `4a7a13be05882f76…`), with `gate_fold1_report_label.txt` beside it.

## Counts

| | Primary (all objects) | Clean subset |
|---|---|---|
| Objects | 407 | 364 (43 objects on the 38 host stars also in fold 0 left out) |
| Expected detectable | 50 | 48 |
| Recovered | 39 | 38 |
| Duo cases | 22 | 21 |
| Fit jobs | 22 | 20 |
| Fitted | 22 | 20 |
| Not converged | 0 | 0 |
| Fit failures | 0 | 0 |

Two fit jobs used no limb-darkening model (no coefficients for the star).

## The three gate tests

Per-test level of the coverage and bias tests: 0.004265 (12 tests as one family at 0.05); bias limit 2.858 standard errors.

| Test | Requirement | Primary | Clean subset |
|---|---|---|---|
| Detection | at least 0.80 of the expected-detectable objects | **0.780** (39 of 50; 95 % interval 0.640–0.885): fails | **0.792** (38 of 48; 0.650–0.895): fails |
| Duo containment | true period among the aliases in at least 0.90 of the duo cases | **0.000** (0 of 22; upper limit 0.154): fails | **0.000** (0 of 21; upper limit 0.161): fails |
| Coverage and bias | every test of every parameter | fails: period, T0 and T14 | fails: all four parameters |

### Coverage and bias by parameter

A z-score exists only where the archive gives an error, hence the smaller n for period and T0.

**Primary**

| Parameter | n | \|z\| < 1 (0.683) | p | \|z\| < 2 (0.954) | p | Mean z | Bias, standard errors | Result |
|---|---|---|---|---|---|---|---|---|
| Period | 6 | 0.333 | 0.085 | 0.333 | 6.2e-5 | −12,301 | 30,130 | fails |
| T0 | 17 | 0.529 | 0.19 | 0.706 | 8.0e-4 | −175 | 723 | fails |
| Radius ratio | 22 | 0.682 | 1.0 | 0.818 | 0.017 | 0.08 | 0.39 | passes |
| T14 | 22 | 0.591 | 0.36 | 0.818 | 0.017 | 0.82 | 3.83 | fails (bias) |

**Clean subset**

| Parameter | n | \|z\| < 1 (0.683) | p | \|z\| < 2 (0.954) | p | Mean z | Bias, standard errors | Result |
|---|---|---|---|---|---|---|---|---|
| Period | 6 | 0.333 | 0.085 | 0.333 | 6.2e-5 | −12,301 | 30,130 | fails |
| T0 | 17 | 0.529 | 0.19 | 0.706 | 8.0e-4 | −175 | 723 | fails |
| Radius ratio | 20 | 0.700 | 1.0 | 0.850 | 0.062 | 0.72 | 3.24 | fails (bias) |
| T14 | 20 | 0.650 | 0.81 | 0.850 | 0.062 | 0.87 | 3.87 | fails (bias) |

The period and T0 means are dominated by a few objects whose fitted value is thousands of archive errors away from the archive value (one "no QLP" object alone has a period z of −73,827). The T14 failure is a positive bias, not the over-coverage the label describes: |z| < 1 is at 0.59–0.65 here.

## Split by QLP cotrending category (information only)

The verdict comes from the whole fold. Small n: most intervals below are wide.

### Primary

| Category | Objects | Detectable | Recovered | Fraction | Duo cases | Contained | Fitted |
|---|---|---|---|---|---|---|---|
| No QLP | 263 | 26 | 21 | 0.808 | 17 | 0 | 10 |
| QLP cotrended | 27 | 1 | 0 | 0.000 | 1 | 0 | 2 |
| QLP uncotrended | 56 | 15 | 12 | 0.800 | 4 | 0 | 6 |
| QLP mixed | 61 | 8 | 6 | 0.750 | 0 | – | 4 |

Coverage and bias, per category (n; fraction with |z| < 1; with |z| < 2; bias in standard errors; **F** marks a failed test set):

| Category | Period | T0 | Radius ratio | T14 |
|---|---|---|---|---|
| No QLP | 1; 0.00; 0.00; 73,827 **F** | 8; 0.63; 0.88; 1,051 **F** | 10; 1.00; 1.00; 0.45 | 10; 0.80; 1.00; 0.17 |
| QLP cotrended | 2; 0.00; 0.00; 5.85 **F** | 2; 0.00; 0.00; 4.30 **F** | 2; 0.00; 1.00; 2.07 | 2; 0.00; 0.00; 4.14 **F** |
| QLP uncotrended | 1; 0.00; 0.00; 32.4 **F** | 5; 0.60; 0.80; 1.54 | 6; 0.67; 0.83; 2.26 | 6; 0.67; 0.83; 3.72 **F** |
| QLP mixed | 2; 1.00; 1.00; 0.01 | 2; 0.50; 0.50; 1.97 | 4; 0.25; 0.25; 4.01 **F** | 4; 0.25; 0.75; 1.22 |

### Clean subset

| Category | Objects | Detectable | Recovered | Fraction | Duo cases | Contained | Fitted |
|---|---|---|---|---|---|---|---|
| No QLP | 234 | 25 | 21 | 0.840 | 17 | 0 | 10 |
| QLP cotrended | 22 | 1 | 0 | 0.000 | 1 | 0 | 2 |
| QLP uncotrended | 53 | 15 | 12 | 0.800 | 3 | 0 | 6 |
| QLP mixed | 55 | 7 | 5 | 0.714 | 0 | – | 2 |

Coverage and bias are the same as in the primary for "no QLP", "QLP cotrended" and "QLP uncotrended" (no fitted object of theirs is on a shared host). "QLP mixed", with 2 fitted objects left: period 2; 1.00; 1.00; 0.01 — T0 2; 0.50; 0.50; 1.97 — radius ratio 2; 0.00; 0.00; 3.24 **F** — T14 2; 0.50; 1.00; 1.28.

### Fits not converged, by category

None: 0 of 22 (no QLP 10, QLP uncotrended 6, QLP mixed 4, QLP cotrended 2). The convergence rule (at most 0.20 not converged) does not make the gate inconclusive.

## What the result says, and what it does not

- **The gate fails on all three tests, on both computations.** The shared host stars do not change the outcome.
- **Detection misses the threshold narrowly** (0.78 and 0.79 against 0.80); the interval includes 0.80, so this statistic alone does not separate a pipeline at 0.80 from one below it at n = 50.
- **Duo containment is 0 of 22.** This is not a marginal failure: in none of the duo cases is the archive period among the reported aliases. The injection run had it in all but 2 of its 490 recovered duos (synthetic), so the two disagree completely; the reason is not known and was not examined.
- **Period and T0 fail by orders of magnitude** on a few objects. Whether that is a wrong match, a wrong alias carried into the fit, or archive errors too small for the comparison is not known.
- **The fitter's label stands apart from these failures.** The validation's one failed test was T14 over-coverage; the gate's T14 failure is a bias.

No cause above is established. By the freeze, nothing is changed or rerun: fold 1 is used under this state and cannot be evaluated again under another (a changed parameter must move to the next fold).

## Open items carried forward

- Fold 2, and any future split, must be grouped by host star (`open-questions.md`).
- The first campaign is not planned: the gate has not passed.
- `fit-budget` is merged; main holds the code this gate ran on.
