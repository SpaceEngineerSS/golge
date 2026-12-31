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
| When the gate record of fold 2 carries over to campaigns 21 to 28 (written after the fold 2 result was known, before any data of campaign 21 on were read); addition of 2026-12-29: library versions fixed, `scripts/` not covered; second addition of 2026-12-29: `[mast] tic_box_budget_s`, after campaigns 21 to 27 had run | the commit that adds the amendment (`git log -S'carries over to campaigns 21' -- docs/decisions/0001-scope.md`) | 2026-12-28 | [ADR 0001, amendment of 2026-12-28](decisions/0001-scope.md) |
| Which campaigns run after 27: all 36 remaining fields of the ranking of 2026-12-18 as 29 to 64, and 28; when the run may stop; the rate limit over every campaign that ran (decided after the stage-1 triage of campaigns 21 to 27 had been read, before any data of campaign 28 on were read) | the commit that adds the note (`git log -S'campaigns 28 to 64' -- docs/reports/p4-campaign-plan.md`) | 2026-12-29 | [campaign plan, second note of 2026-12-29](reports/p4-campaign-plan.md) |
| The rest of the fields: campaigns 65 to 108 search every eligible star that campaigns 21 to 64 did not draw and no basis used (decided after the triage and the first verdicts of campaigns 21 to 64 had been read, before any light curve of these stars was read) | the commit that adds the note (`git log -S'campaigns 65 to 108' -- docs/reports/p4-campaign-plan.md`) | 2026-12-31 | [campaign plan, third note of 2026-12-31](reports/p4-campaign-plan.md) |
| A joint shape test (T3J) for stars whose dips share one period, and the test it must pass first (**written after the dips of TIC 63816784 and TIC 205825550 had been seen**, before any joint fit; **the test was not passed, so T3J is not used**) | the commit that adds the file (`git log -- docs/reports/p4-joint-fit.md`) | 2026-12-31 | [joint fit](reports/p4-joint-fit.md) |
| The second and last test of T3J (J6b), **written after its first test had not been passed**: only systems that can be fitted, all new, the same limits | the commit that adds the section (`git log -S'## J6b' -- docs/reports/p4-joint-fit.md`) | 2026-12-31 | [joint fit](reports/p4-joint-fit.md) |
| How many planets the search of campaigns 21 to 108 would find: one made-up planet in each of 6,000 of its stars, through the search and the stage-2 triage (written after the survivors of these campaigns were known) | the commit that adds the report (`git log --diff-filter=A -- docs/reports/p4-planet-recovery.md`) | 2026-12-31 | [planet recovery](reports/p4-planet-recovery.md) |
| The stars that only the repeating rule removed: a period, two checks against binaries and T3J (written after the planet recovery had shown how many planets that rule removes, before any of the stars was read) | the commit that adds the report (`git log --diff-filter=A -- docs/reports/p4-repeating-stars.md`) | 2026-12-31 | [repeating stars](reports/p4-repeating-stars.md) |
| What the Gaia DR4 epoch velocities say about a companion's mass, for every candidate and open star alike, and the test it must pass (**written after a first look at the velocities of these stars**; **the test was passed**) | the commit that adds the report (`git log --diff-filter=A -- docs/reports/p4-velocities.md`) | 2027-01-01 | [velocities](reports/p4-velocities.md) |
| Two corrections in `src/` for the 3,464 stars left unsearched, and the test they must pass first (written after campaigns 21 to 108 had been searched, before either correction was run) | `c891674` | 2026-12-31 | [ADR 0001](decisions/0001-scope.md), addition of 2026-12-31 |

**Note, 2026-12-29: the scripts that apply pre-registration 2.** The rule code (`src/golge/campaign/prereg2.py`) and the values (`configs/exploratory.toml`, `[prereg2.*]`) date from 2026-12-20 and are unchanged. The scripts that call them for a campaign, `scripts/p4_campaign_triage.py` (A1 to A3) and `scripts/p4_vetting.py` (A4 to A6), were written on 2026-12-29, **after the stage-1 triage of campaigns 21 to 27 had been run and its survivors and their figures had been read by the author**. All rules and values are those of 2026-12-20, as Part B adopted them (A1 the rule, A2 the fallback, A4 the factor 3, A5 with the RUWE condition). Every difference between the two triages is listed, TCE by TCE with its reason, in each campaign's `triage2/differences.csv`, and every stage-2 output repeats this note.

What pre-registration 2 leaves to the code, fixed before any stage-2 result of campaigns 21 to 27 was computed:

- **A2.** The list for reading, `repeating_candidates.csv`, holds the consistent stars only, known objects included; the other stars are counted by the condition they fail. No verdict changes.
- **A3.** The files are in `triage2/`, not `triage/`, so that stage 1's stay as they were. The match is the first look's own (its table list also holds Hawthorn et al. 2024). The vetting refuses a star that matches a known object.
- **The event vetted** is the star's surviving TCE of highest SNR, as in stage 1; its other survivors are named in the output and not vetted.
- **A5.** For a duo, the worst verdict over its two events. A star without a DR4 match is judged on DR3 alone, and the output says so.
- **A6.** The snapshot also holds the TIC and Gaia DR3 answers that T1 to T3 read. While it is incomplete, T7 is NOT RUN as well as T6, and the verdict is withheld even when another test fails. T1 to T5 are run and kept, so that a later run needs only a complete snapshot; it asks for the catalogues still missing and keeps the complete ones, each with its own retrieval time.
- **T5** stays with the stars of `[vetting] aperture_test_tics`, which holds none from campaign 21 on.

**Note, 2026-12-30: a second VizieR mirror for VSX (A6).** A6 asks VSX "through VizieR" and names no server. The vetting used one, the mirror at CfA (`configs/endpoints.toml`, `[vizier]`). On 2026-12-30 that mirror stopped answering at 13:58 UTC (from 15:11 UTC on it was seen to redirect every query to itself), and VizieR in Strasbourg answered 404, so no further verdict could be written. The author decided on the same day:

- `scripts/p4_vetting.py` asks the CfA mirror first, with the retries of A6. Only when they fail does it ask the mirror at IDIA (South Africa), which VizieR's own list of mirrors names, the same question with the same retries. The round after one hour does the same.
- The snapshot records, for each star, which server answered and the version line of the table it served.
- If neither answers, the verdict is withheld as before. The table (`B/vsx/vsx`), the columns, the radius, the eclipsing types and every threshold are unchanged. `configs/` and `src/` are unchanged; the address stands in the script because the carry-over rule (ADR 0001) fixes `configs/endpoints.toml`.
- **What was known when this was written:** the verdicts written until then, all with VSX answers from CfA, and the results of T1 to T4 of one star of campaign 41 whose verdict was withheld. No VSX answer for a star without a verdict had been read. The star's verdict rests on the unchanged rules.
- Verdicts written before this note stay as they are, under the code `2eb3109`. Later ones are written under the commit that adds this note.
