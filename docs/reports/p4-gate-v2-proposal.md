# Validation gate, version 2: a proposal

**Label: exploratory, validation incomplete.** Approved by the author on 2026-12-20, section 6 included. It proposes a corrected gate design from the [fold-1 post-mortem](p3-gate-fold1-postmortem.md), to be run once on gate fold 2, which is sealed: never drawn on, searched or read. Once approved, the parts marked **fixed** go into `configs/validation.toml` and the code. They are committed before fold 2 is unsealed, and its row goes into [preregistrations.md](../preregistrations.md).

## 1. Where the gate stands

- **Folds:** the pool of 1,221 objects was split by object into three folds (410, 407 and 404 objects, with 20, 22 and 22 duo cases).
  - Fold 0: sealed after attempt 1 was stopped; its outputs were never opened.
  - Fold 1: used by attempt 2, which failed all three tests; it is development data now.
  - Fold 2: untouched. **It is the last fresh fold.**
- **What failed:**
  - Detection: 39 of 50 expected-detectable objects (0.78; 38/50 after TOI-2095 c's false match).
  - Duo containment: 0 of 22 cases.
  - Coverage and bias: the period, mid-time and duration fits failed.
- **The post-mortem's causes:**
  - The expected-SNR model is too high: found / expected = 0.69, with depth 0.82, noise 1.20 times white and best trial duration 0.81 of T14.
  - The duo cases were mostly unrecoverable by construction: 7 had no transit in our data, 6 had one, 1 had three, and of the 8 with two, only 3 were detectable.
  - Two scoring faults: a2, the nearest event of any kind was taken, so a single beat the duo; a3, a periodic match had no period test.
  - A periodic fitter fault (b1): a period prior about 10,000 times the posterior width; its refinement was rejected.
  - The TGLC lookup files were reused from fold 0 (b3).
- **The fixes a1 to a4 are not on `main`.** They were written on branch `gate-fixes` (commits `804f858` a4, `d1ad449` a1, `865eb64` a2, `7ecafa1` a3; report `0586d02`). That branch no longer exists as a ref. The commits survive in this clone as unreachable objects, which git may prune. **First step if this proposal is approved:** give them a branch name so they are not lost, then bring them onto `main` by cherry-pick, with their tests.

## 2. What "detectable" means (fixed)

The gate tests what the pipeline is built to find: single events and duos. An object enters the detection denominator through one of these routes, judged on our own light curves and the frozen sample:

1. **Single-detectable:** at least one covered epoch (at least 0.7 of the expected in-transit cadences, unchanged) in a sector with a TESS-SPOC (or TGLC) light curve, whose calibrated expected SNR (section 3) reaches that product's single-event threshold (11.2 TESS-SPOC, 30.4 TGLC). QLP singles are not promoted, so a QLP-only epoch does not make an object single-detectable.
2. **Duo-detectable:** exactly two covered epochs, in two different seasons, whose combined calibrated SNR (the two per-epoch SNRs in quadrature) reaches the duo threshold of the products that cover them (15.4 cotrended QLP, 57.3 uncotrended QLP, the TESS-SPOC duo threshold of `configs/search.toml`).
3. **Periodic only if the search can find it:** an object detectable only as a periodic signal, with no single- or duo-detectable route, is left out of the denominator. The periodic search runs per season and needs two transits within one, and its SDE threshold has no expected-SNR model to set against. Such objects are reported, not scored.

An object is **detected** when a promoted TCE has an event at one of its detectable epochs within 0.5 × the published T14 (unchanged). If that TCE is periodic, its period must also match the published one or a ratio of small integers of it within 0.01 (a3). Detection is also reported separately for objects with 1, 2 and 3 or more covered epochs (a5); the test is the total.

## 3. The expected-SNR model (fixed)

SNR_exp = depth / (β σ) × sqrt(f_T × T14 / cadence), with σ the point-to-point scatter within 3.4 d of the epoch, as now, and:

- **β = 1.20:** the post-mortem's ratio of the noise the search meets to the white noise the model assumes;
- **f_T = 0.81:** the post-mortem's best trial duration as a share of T14;
- **no depth term (1.0).**

Both factors were measured on fold 1, which is development data, and both appear in injections too. On the injected single events of campaigns 1 and 2, the search's trial duration is 0.77 of T14 and its noise is the light curve's own (`paper/injection_depth.json`), so they are properties of the search, not of real planets. The depth term (0.82 on real planets, 0.90 to 0.94 on injections) is left out because the post-mortem cannot say whether it is the pipeline's or comes from archive depths measured with other instruments. Leaving it out keeps the test strict. The combined factor is 0.75 (= sqrt(0.81) / 1.20). It goes into a4's `snr_calibration` as these two named terms, not as one fitted number.

For information only, the run also reports detection with the uncalibrated model (factor 1.0) and with the full empirical ratio (0.69); neither decides the gate.

## 4. The duo test, built from what our light curves cover (fixed)

- **Case selection:** a duo case counts only if it is duo-detectable by route 2 of section 2, judged on our own light curves after the fetch: two covered epochs in two seasons and a combined calibrated SNR above the threshold. Cases that our data cannot recover (no epoch, one epoch, three epochs, or two below threshold) are reported with their reason and are not scored (a1).
- **Minimum:** the test is scored only if at least **10** cases qualify (`duo_min_cases = 10`, read by the code this time). Fold 1 had 3.
- **If fewer than 10 qualify:** the duo test is scored on **injected duos into fold 2's own stars**:
  - two per star, with periods drawn so that exactly two epochs fall in covered data in two seasons, and radius ratios from the injection grid (k 0.02 to 0.2), from the random stream `[20261221, TIC]` (seed fixed by the author on 2026-12-20, before fold 2 is unsealed; `[gate] injected_duo_seed`);
  - each injection is searched alone, as the injection campaign does;
  - the test is containment of the injected period among the surviving aliases, within 0.01, for at least **0.9** of the recovered injected duos (the level is unchanged);
  - the real duo cases are reported beside it.

## 5. The scoring fixes (fixed)

- **a2:** a duo case is matched first to a promoted duo whose two events fall on its two epochs; only if there is none is it matched to the nearest event.
- **a3:** a periodic match needs a period match (above).
- **b3:** the TGLC lookup files are rebuilt for fold 2's stars, not reused.
- **Fold hygiene:** the run lists fold 2's objects whose host star also hosts an object of fold 0 or fold 1 (the split was by object, not by star). Those objects are left out of fold 2's scoring and reported (`[gate] host_overlap = "exclude"`).
  - *Amended 2026-12-20, before fold 2 is unsealed (author's decision):* `folds.json` holds no membership lists, only each fold's hash, size and counts, so the count cannot be made from it in advance. The rule is fixed, so the count is not needed beforehand: the gate run itself counts the shared hosts from the TIC column of `fold2.parquet` at run time and reports the number. Nothing of fold 2 is read before the run.

## 6. Coverage and bias (fixed)

The four parameters (period, T0, k, T14) keep their tests and family-wise level (alpha 0.05, Šidák per test). The tests are scored on single and duo fits, the pipeline's products. Periodic fits are reported but not scored until the b1 fault (the period prior) is fixed by a change tested on development data; that change would need its own pre-registration.

**Amendment, 2026-12-21 (author's decision).** Made after the fold-1 check on development data ([p4-gate-v2-fold1-check.md](p4-gate-v2-fold1-check.md)) and before fold 2 was read. The check showed that no fit scored under this section has a period parameter: a single fit has one event, and a duo fit fits its two mid-times, because its period is one of its aliases. As first written, the period test could never have a case, and the gate would fail by construction. Therefore:
- the period's coverage and bias tests are **not applicable** in version 2 and are reported as such (`[gate] not_applicable = ["period_days"]`); the gate is judged on T0, k and T14;
- the per-test level stays as computed for the four parameters (alpha 0.00427), so no level is relaxed;
- a duo's period is tested by section 4's alias-containment test, which takes the period test's place;
- in stage 2, any period from the periodic fitter is labelled **"not validated"** until that fitter's fault (b1) is fixed; the fit files and the gate report carry the label.

## 7. Pass, fail and what follows

The levels are unchanged:
- detection ≥ 0.8 (Clopper–Pearson interval reported);
- duo containment ≥ 0.9;
- coverage and bias at family-wise 0.05;
- more than 0.2 non-converged fits makes the verdict inconclusive.

Fold 2 is the last fresh fold. If version 2 fails, the survey's results stay exploratory: no candidate is exported, the campaigns go on under that label, and a gate version 3 would need a new, independent sample (for example, objects confirmed after the pool's freeze date). That is not proposed here.

**Amendment, 2026-12-22 (author's decision), made before fold 2 was read:**
- **If fold 2 fails, the result is reported as it is.** Fold 2 is never rerun, and stage-2 results carry the label "validation incomplete".
- **An interrupted run is resumed, not rerun.** If the run stops (memory, crash, restart), it goes on from its saved outputs with the same code and configuration. That is not a second attempt: `log_attempt` refuses fold 2 under any other state.
- **Nothing changes once fold 2 has been read:** no rule, threshold, seed or gate code. A bug found after that is reported, not fixed.

## 8. Where and how long

The gate runs on the development machine, not on TIKE, as fold 1 did. Fold 1 took:

| Step | Time |
|---|---|
| Fetch (388 stars, 3,020 star-sectors) | 4.0 h |
| Bases (17 CCD-sectors) | about 1 to 2 h |
| Search | 41 min |
| Evaluation and fits | about 1.3 h |

Expect about 7 to 9 h for fold 2, plus about 1 h for the injected duos if section 4's fallback applies. Nothing is needed on TIKE.

*Amended 2026-12-27:* the fetch runs on Google Colab (section 9, last amendment); everything else stays on the development machine.

## 9. Steps, in order

1. Approved (2026-12-20). The fix commits are kept on branch `gate-fixes` on origin (`7ecafa1`).
2. Recover a1 to a4 onto `main` and fix b3, each with tests. Add the calibration terms, the detectability routes, the duo-case rule and its injected fallback, and the scoring scope of section 6.
3. Run these on fold 1 (development) to check that the code does what this file says. The fold-1 result is reported, not scored. Done 2026-12-21: [p4-gate-v2-fold1-check.md](p4-gate-v2-fold1-check.md), which found the period test without a case; decided by the amendment to section 6 (2026-12-21).
4. Commit the proposal (with the amendments above), the config and the code: the pre-registration commit. `log_attempt` records the state hash. The host-overlap count is made by the run (section 5).
5. Unseal fold 2 and run it once. Report in a Part B of this file whatever the result.

**How step 5 is run (2026-12-22, written before fold 2 was read).** `scripts/p4_gate_v2_fold2.py` runs the `golge` commands unchanged, with one worker (one fit at a time) and a wait for 3 GiB of free memory; `src` and `configs` stay as in `77da38f`. Section 8 lists the bases as a step but no rule for them, so fold 2 takes fold 1's rule (ADR 0001, amendment of 2026-12-01), applied after the fetch and before any search:
- if at least half of fold 2's QLP star-sectors lie on a CCD-sector with a basis, no basis is built for fold 2;
- otherwise bases are built for the never-drawn CCD-sectors with at least 3 fold 2 stars, and the list is frozen first (`policy_fold2.json`);
- a CCD-sector left undecided on an earlier build list (9 exist today) is decided in either case if a fold 2 star needs it, because the search waits for it;
- every other QLP star-sector is searched uncotrended, with the uncotrended thresholds.

Stars that fold 2 shares with an earlier fold keep the light curves fetched then. Their objects are not scored (section 5), but the injected duos of section 4 use every fold 2 star, as on fold 1.

**Amendment, 2026-12-27 (author's decision): where the fetch runs and how it saves.** Made after fold 2's star list was read (2026-12-21T23:31Z) and before any fold 2 star was searched or scored. No fold 2 light curve had been downloaded either; the 56 stars that fold 2 shares with an earlier fold have theirs from then.

- **Why:** the fetch of 2026-12-22 was stopped from outside when the development machine ran low on memory, 9 h in. The TGLC address lookup is written only when it is complete, so its finished lookups (at least 1,013 of 2,313) were lost.
- **What moves:** only step `fetch`: the TGLC address lookup and the download of the raw light-curve files, to a Google Colab CPU session (`notebooks/colab_fold2_fetch.ipynb`, `scripts/p4_fold2_colab_fetch.py`). Bases, search, fits and report stay on the development machine.
- **What does not change:** the rules, thresholds, seeds and gate code. `src` and `configs` stay as in `77da38f`, and the notebook checks this before it runs. The lookup (`tglc_bulk_urls`) and the download (`fetch_star`) are called unchanged, one request at a time, with the same retry waits. The star list and the target-list check are those already made here.
- **What changes:** when the work is saved. The lookup is called for one star-sector at a time and saved every two minutes, and each star's raw files are saved as soon as they are fetched, so that a stopped session is resumed. Each sector script's size and order are checked once per session instead of once per unbroken lookup. The assembled lookup file is the one that an unbroken lookup would write.
- **What comes back:** the raw files with their sha256 and the order in which they were read, not processed tables. After every file has been checked, they go into the download cache here, and the light-curve tables are written on this machine by `write_tables`, the function `fetch_star` itself ends with, in the same order and without a network. The unchanged step `fetch` then runs once more and must find nothing left to fetch.
- **Test first, on fold 1 only:** the notebook refuses fold 2 until it has repeated 25 fold 1 lookups and the download of 3 fold 1 stars (24 files), with one forced stop inside a sector and one inside a star, and found every address and every file's sha256 equal to this machine's records of November 2026.
