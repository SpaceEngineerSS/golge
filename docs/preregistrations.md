# Pre-registrations

A rule that judges data is committed before those data are read. Each row gives the commit that fixed the rule, its date, and where the rule is written. The commits are on `main`; `git show <commit>` gives the text as it stood. A rule set after its results were seen is marked as such in its document.

## Cotrending and the search

| Rule | Commit | Date | Document |
|---|---|---|---|
| Stage 2 bases and their rules (ADR 0004) | `042effa` | 2026-11-04 | [ADR 0004](decisions/0004-ensemble-cotrending-qlp.md) |
| Extended minimum-N study and its outcome rules (ADR 0004, B) | `63a6505`, `11f51b9` | 2026-11-04 | [ADR 0004](decisions/0004-ensemble-cotrending-qlp.md) |
| 6 h background margin; time gaps as orbit boundaries | `4d093fa` | 2026-11-05 | [ADR 0004](decisions/0004-ensemble-cotrending-qlp.md) |
| Confirmatory test of ensemble cotrending and its field rule (ADR 0005) | `18522f7` | 2026-11-13 | [ADR 0005](decisions/0005-cotrending-confirmatory-test.md) |
| CCD-sectors whose retention cannot be measured (ADR 0005) | `9ffb40e` | 2026-11-13 | [ADR 0005](decisions/0005-cotrending-confirmatory-test.md) |
| Thresholds for QLP sectors left uncotrended | `5df65a0` | 2026-11-16 | [pipeline review](reports/p3-pipeline-final.md) |
| Cross-product alias pruning and product depth scales | `bcc736f`, `ce43adf` | 2026-11-16, 2026-11-21 | [product depths](reports/p3-product-depths.md) |

## Validation gate

| Rule | Commit | Date | Document |
|---|---|---|---|
| Gate statistics, sample, folds and export enforcement | `d6285d8` | 2026-11-14 | [gate code](../src/golge/validation/gate.py) |
| Gate pool and freeze into folds | `0a9638b` | 2026-11-15 | `configs/validation.toml` |
| Matching tolerances of gate objects | `1c786a4` | 2026-11-16 | `configs/validation.toml` |
| Fold 0 sealed after attempt 1 | `f75dd90`, `07ff7f9` | 2026-11-23 | [fold 1 report](reports/p3-gate-fold1.md) |
| Family-wise gate tolerance; fits with measured errors and the red-noise factor | `d61b6a4` | 2026-12-01 | [fold 1 report](reports/p3-gate-fold1.md) |
| Fold 1 cotrended-fraction measurement and freeze; sealed evaluation | `af11b8b`, `c837d11` | 2026-12-01 | [fold 1 report](reports/p3-gate-fold1.md), [post-mortem](reports/p3-gate-fold1-postmortem.md) |

## Triage, second look and side reports

| Rule | Commit | Date | Document |
|---|---|---|---|
| Triage recovery measurement; rules for kinds A, B and C | `b31f989` | 2026-12-11 | [triage recovery](reports/p3-triage-recovery.md) |
| Second proposal of the background and same-time excess rules | `5a41080` | 2026-12-12 | [triage recovery](reports/p3-triage-recovery.md) |
| Second look at what the triage removes | `74f38df` | 2026-12-17 | [second look](reports/p3-second-look.md) |
| Long-period eclipsing-binary candidates from the stellar-depth rule | `cabed93` | 2026-12-18 | [eclipsing binaries](reports/p3-eb-candidates.md) |

## Vetting and follow-up

| Rule | Commit | Date | Document |
|---|---|---|---|
| Vetting of the transit-like survivors of campaigns 17 to 20 (Part A) | `3e4993e` | 2026-12-19 | [vetting](reports/p3-vetting.md) |
| Follow-up of TIC 28245562 (Part D, D1 to D8) | `6601895` | 2026-12-19 | [vetting](reports/p3-vetting.md) |
| Archive cuts, outlier rule and check fold (D9; set after the trial run, before the record run) | `cc5aa24` | 2026-12-19 | [vetting](reports/p3-vetting.md) |

## Second stage (campaigns 21 on)

| Rule | Commit | Date | Document |
|---|---|---|---|
| Pre-registration 2: edge v2, repeating candidates, known-object list, T3 v2, T7 binarity, T6 snapshots, second limit bin | `c622efa` (Part A; Part B, the measurements, followed) | 2026-12-20 | [pre-registration 2](preregistration-2.md) |
| Validation gate version 2 (approved proposal; fixed values committed before fold 2 is unsealed) | `c622efa` (proposal); amendments of 2026-12-20 and 2026-12-21, config and code: the commit that adds the [fold-1 check](reports/p4-gate-v2-fold1-check.md) (`git log -- docs/reports/p4-gate-v2-fold1-check.md`); run rules of 2026-12-22 (`627c0c3`), of 2026-12-27 (where the fetch runs) and of 2026-12-28 (how the last stars were fetched, where the rest runs, and the test that decides where the fits run), all before any fold 2 search or score; second amendment of 2026-12-28 (how the report is started, `bd4883f`), after the search and fits and before any statistic or verdict. **Result, 2026-12-28: passed**, with the limits in Part B; it applies to campaigns run after it, not to campaigns 1 to 20 | 2026-12-20 | [gate v2 proposal](reports/p4-gate-v2-proposal.md) |
| When the gate record of fold 2 carries over to campaigns 21 to 28 (written after the fold 2 result was known, before any data of campaign 21 on were read); addition of 2026-12-29: library versions fixed, `scripts/` not covered | the commit that adds the amendment (`git log -S'carries over to campaigns 21' -- docs/decisions/0001-scope.md`) | 2026-12-28 | [ADR 0001, amendment of 2026-12-28](decisions/0001-scope.md) |
