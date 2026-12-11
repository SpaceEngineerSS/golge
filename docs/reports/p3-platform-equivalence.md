# Platform equivalence, first comparison: the three columns outside the limits (2026-12-09)

**Label: exploratory, validation incomplete.** Analysis only, on the development machine. Nothing was run on TIKE, the search code and the limits (`configs/equivalence.toml`) are unchanged, and no fix is implemented. No detection here is called a planet.

**What this rests on.** The operator's report of the comparison on TIKE (kit `f2aafea`; Linux 6.12 x86_64, python 3.12.14, against Windows 11 AMD64, python 3.12.15; the same numpy, scipy and pandas), the code, and the Windows reference (`<data>/equivalence/reference`, ten stars of campaign 2) with the stored outputs of campaigns 1 and 2. **The Linux tables themselves were not available here**: where a statement about the Linux side is an inference from the reported numbers, it says so, and section 6 names the files that would settle it.

## 1. Outcome in short

| Column | What produces the difference | Kind | Read by a decision? |
|---|---|---|---|
| `periodic.bls_period_days` | the largest of many near-equal BLS powers; which one is largest is decided by rounding | (a) tie | **No.** Nothing reads it |
| `detections.masked_trials` | numbers stored as JSON text and compared as text: a difference in the last digit counts as unequal ("inf") | (a) rule of the comparison, inferred | Yes (duo depth test), at rounding level like every other number |
| `detections.masked_t0_err_days` | the mid-time error of the trapezoid fit, from the inverse of a near-singular matrix when the ingress and egress are not sampled | (a) degenerate value, **but it is used** | **Yes:** the `t0_err_days` of single TCEs and the alias pruning of duos |

The verdict EQUIVALENT stands for what it compared: on the ten stars the TCE tables, the events, the duo candidates and every column of the detections and periodic tables except these three agree within the limits, and the number and order of rows are identical. The third column, however, exposes **a defect that is already in the Windows results of campaigns 1 and 2** (section 4); the platform only decides on which side a marginal case falls.

## 2. `periodic.bls_period_days`: a tie, read by nothing

- **Code:** `golge.search.periodic.search_season` runs the BLS cross-check on the TLS period grid and stores `period[nanargmax(power)]`.
- **Reference:** the two stars that differ (TIC 19029621, TIC 386838610) each have a season in which the periodic signal has two transits and the BLS period is not the TLS period (38.417 against 38.725 d; 12.957 against 19.891 d). With two events in a season, every trial period that puts both in the box gives the same in-transit points and so the same power up to rounding; `argmax` then picks among equals. `bls_power` agrees within 1e-6 on both platforms while the period moves by 0.1 d or more (largest excess 2.74e4 times the limit, that is 0.12 d or 1.05 d depending on the season; inferred from the reported ratio). That is the signature of a tie. Not shown directly: the Linux value.
- **Trace:** `bls_period_days` and `bls_power` are written to the periodic table and read by no module, script or configuration (search of `src/`, `scripts/`, `configs/`). The periodic TCE takes its period, epoch, SDE and SNR from TLS, and those columns agree.
- **Conclusion:** platform noise in a stored cross-check; no effect on any result.

## 3. `detections.masked_trials`: text compared as text

- **Code:** `pipeline.trials_json` stores each detection's per-duration boxes (duration, depth, depth error, SNR) as JSON text. The comparison treats a text cell as text: equal or "inf" (`golge.validation.equivalence.nested_difference`).
- **Reference:** in all 44 reference detections with a masked pass, the masked depth and SNR are, bit for bit, one of the detection's own trials (the masked pass chooses its best box from the same list). The report says `masked_depth` and `masked_snr` differ on Linux by non-zero amounts far inside the limits (1e-7 of the limit or less). A float that differs in its last bit prints as another text. **Inferred, not shown:** that every number inside the Linux texts is within the general rule.
- **Trace:** the trials are read by the duo depth test at a common duration (`golge.search.duo.pair_events`) and by the null pairing (`golge.search.far`). Both are threshold tests on numbers that differ at rounding level, as every other compared column does; a decision changes only for a value within about 1e-9 of its threshold. On the one star of the ten with duos (TIC 17814605) the 36 duo candidates agree in every column.
- **Conclusion:** an artifact of the comparison rule, to be confirmed with the Linux file (section 6).

## 4. `detections.masked_t0_err_days`: a degenerate error estimate that is used

- **Code:** `golge.search.single.fit_t0` fits a trapezoid (ramps of 0.1 x duration) and takes the mid-time variance from `inv(J^T J)`. `refine` uses that error unless it is not finite, and floors it at 0.125 x duration. A matrix that is singular gives NaN (then the floor); a matrix that is singular up to rounding gives a finite number of any size, which passes the "is finite" test.
- **When it happens:** short events on few points. A 1-hour box at the 10-minute cadence has 6 points and ramps of 0.6 of a cadence; when no point, or a point on one ramp only, falls on the ramps, a shift of the mid-time is not distinguishable (or not from a change of duration) and `J^T J` loses rank.
- **Reference (Windows):** three of the 44 detections carry errors of 216,315, 217,222 and 289,413 **days** (TIC 19067735 twice, TIC 54234699); the rest are at the floor or within a duration. The reported largest excess, 3.28e13 on TIC 19067735, equals a detection at the floor here (0.0052 d) and near 2.0e5 d on Linux (inferred from the ratio).
- **Synthetic demonstration here** (`<data>/runs/session_scripts_20261209/degenerate_t0.py`; synthetic data, 400 one-hour events of depth 0.65 at the 10-minute cadence): 158 fits give NaN, 175 an error below the floor, 66 an error above 1,000 durations (median 5,079 d), 1 an ordinary one. After multiplying the flux by (1 + 1e-15), **226 of the 400 change class**, and a value that is huge in both changes by its own size; an ordinary value changes by 1e-8 at most. The estimate is ill-conditioned: any rounding difference (another C library, another BLAS kernel, another processor) can move a marginal case between "floor" and "hundreds of thousands of days".
- **It is in the Windows campaigns already** (read-only scan, `scan_t0err.py`, same folder):

| | campaign 1 | campaign 2 |
|---|---|---|
| detections with a masked pass | 443 | 3,807 |
| mid-time error above 10 durations | 40 (12 stars) | 136 (67 stars) |
| at the floor | 391 | 2,450 |
| single TCEs with `t0_err_days` above 10 durations | 31 of 358 (11 stars) | 81 of 2,006 (35 stars) |
| of those, promoted | 21 | 49 |
| duo TCEs with such an event | 370 of 2,411 (6 stars) | 1,049 of 6,989 (6 stars) |

  The degenerate values run from 0.85 d to 2.1e10 d (medians 2.0e5 d in campaign 1 and 2.6e5 d in campaign 2). Example in the reference: the single TCE of TIC 54234699 has `t0_err_days` = 289,412.6 d.

### What it feeds

1. **The `t0_err_days` of a single TCE** (`pipeline._single_row`: inflation x the masked error when finite). A reported value; no threshold reads it in the campaign chain. The triage and the first-look report do not use it for a decision (the first look lists the column).
2. **The alias pruning of duos** (`pipeline._duo_rows` to `aliases.epoch_outcomes`): the window of each predicted epoch is its centre +/- 3 sigma. With a sigma of 1e5 days the window spans the whole light curve many times over, its coverage is below `prune_min_coverage`, and every epoch is "partial": **no alias of that pair is pruned**. The error is on the cautious side (nothing is wrongly excluded), but the pair's alias list and `n_aliases_surviving` are then not constrained by the data, and whether that happens depends on rounding.
3. **Through 2, the validation gate's duo containment and the injection recovery of duos** (`validation.evaluate`, `validation.injection`: "the true period is among the surviving aliases"): a pair whose pruning is switched off contains every period. Stated from the code only; no gate file was opened.

**Not fed:** which events exist, their SNR, the thresholds, the vetoes, which pairs form a duo (depth and duration tests), promotion, and the order of the triage (by kind and SNR).

- **Conclusion:** the difference between the platforms is platform noise in a degenerate value, kind (a). The value should never have been used; that it is makes this the one finding here with consequences, on both platforms.

## 5. Can campaign 4 on TIKE be treated as the same instrument as campaigns 1 and 2?

**Yes for the results the campaigns are read for, with one caveat that applies to all three campaigns alike.**

- **Same instrument:** the list of events and TCEs, their epochs, durations, depths, SNR and SDE, the thresholds and vetoes applied, promotion, and the triage. On ten stars every such column agrees within a hundredth of its uncertainty or 1e-6 relative.
- **Caveat (every campaign, not only TIKE):** (i) a single TCE's `t0_err_days` above about one duration is not a measurement and must not be quoted; (ii) for a duo with such an event the alias list is unpruned, so its surviving periods and their count carry no information from the data. Which marginal detections are affected can differ between platforms, and between processors: TIKE's servers are not one fixed machine, so the same can happen between two server starts of one campaign.
- **Limits of the evidence:** ten stars; one of them has duos and none of its events is degenerate, so the pruning path under a degenerate error was **not** compared across platforms; the three inferences marked above rest on the reported ratios, not on the Linux tables.

## 6. Proposed, not implemented

1. **Report a degenerate mid-time error as missing** (search code; changes the configuration hash and the stored values, so a versioned change after campaign 4, never during it). In `fit_t0`, return NaN when the estimate carries no information: the condition number of `J^T J` above a limit set in `configs/search.toml`, or an error larger than the fit's own bound on the mid-time (+/- one duration). `refine` then applies the existing rule for a missing error. Open for the operator: whether the floor (0.125 x duration) is the right substitute when the ramps are unsampled, or a cadence-based value.
   - **Tests that would prove it:** (a) the synthetic set of section 4: no error above one duration, and no change of class under the 1e-15 scaling; (b) the 2,841 detections of campaigns 1 and 2 at the floor and the ordinary ones keep their stored value bit for bit when remeasured; (c) the pairs of section 4's table are pruned again and their surviving alias counts are reported before and after; (d) the equivalence check passes with `masked_t0_err_days` inside the limits.
2. **Compare `masked_trials` as numbers** (comparison code only, `golge.validation.equivalence`; neither search code nor limits): parse a text cell that is JSON and compare it as nested values under the general rule. **Test:** two texts that differ in the last digit of one number are equal; a number changed by 1e-3 relative, another length, or text that is not JSON are not.
3. **`bls_period_days`:** nothing reads it. Either leave it out of the comparison with this section as the reason, or break the tie in the search (the shortest period among powers within 1e-9 of the largest; **test:** a two-transit synthetic season gives the same period after the 1e-15 scaling). The first is enough.
4. **To settle the inferences without any run on TIKE:** copy back `equivalence_report.json` and the ten `tic*_detections.parquet` and `tic*_periodic.parquet` of the equivalence campaign directory; they are compared here with the reference.
5. **Until item 1 is decided:** reports of any campaign should flag single TCEs with `t0_err_days` above one duration and duos with such an event (a reporting rule, no change to the search).

---

## 7. The degenerate mid-time uncertainty: fixed (2026-12-11)

**Label: exploratory, validation incomplete.** The operator's decision of 2026-12-11, campaigns 4 to 6 being finished: item 1 of section 6 goes in as a versioned change of the search code, in a commit of its own.

- **The change** (`golge.search.single.fit_t0`): an uncertainty larger than the bound the fit itself puts on the mid-time, one duration, is returned as missing, exactly as a failed inverse already was. `refine` then applies its existing rule for a missing uncertainty, half the box step (0.125 of the duration). No new number: the bound is the fit's own, and the substitute is the one already in force for the same case when the matrix happened to be exactly singular.
- **What it changes:** `masked_t0_err_days` of the detections with a degenerate value (40 of 443 in campaign 1 and 136 of 3,807 in campaign 2 were above ten durations), the `t0_err_days` of their single TCEs, and the alias pruning of a duo with such an event, which is no longer switched off. Nothing else: no event, SNR, depth, duration or threshold reads this value.
- **Open with the operator, unchanged:** whether half the box step is the right uncertainty when the ramps are not sampled, or a value from the cadence. It is the value the search has always used for this case.
- **The stored outputs of campaigns 1 to 6 hold the earlier values.** They are not rewritten. A report of those campaigns should still flag a single TCE with `t0_err_days` above one duration and a duo with such an event (item 5 of section 6).
- **Tests** (`tests/unit/test_t0_degenerate.py`, synthetic events): of 300 one-hour events at the 10-minute cadence none returns an uncertainty above one duration (before, one in six returned thousands of days); the same events with the flux changed in its last digits stay within the bound; a well-sampled event keeps its uncertainty.
- **The equivalence reference.** The package of 2026-12-09 is campaign 2's stored outputs, made by the earlier code: compared with it, the new code would show this change as a difference. `configs/equivalence.toml [reference] tag = "20261211"` therefore names a new package, `<data>/equivalence/reference-20261211`, which `p3_platform_equivalence.py reference` makes by searching the ten stars on the reference platform with the code as it is; a platform compares into `campaigns/equivalence-20261211`. The earlier package and comparison stay where they are.
