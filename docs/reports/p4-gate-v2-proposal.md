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

**Amendment, 2026-12-28 (author's decision): how the last 42 stars were fetched, and where the rest runs.** Made after fold 2's star list was read (2026-12-21T23:31Z) and before any fold 2 star was searched or scored. It was made during and after the fetch, while the bases were being built.

**What does not change.** The rules, thresholds, seeds, star list, configuration and gate code (`src` and `configs` as in `77da38f`), and the order of the steps. The exam is still run once.

**How the last 42 stars were fetched.** This changes the sentences "one request at a time, with the same retry waits" and "called unchanged" of the amendment of 2026-12-27. `archive.stsci.edu` answered most requests with HTTP 503 or not at all.

| Stars, in order of saving | Code | What was different |
|---|---|---|
| 1 to 291 | committed script | nothing |
| 292 to 304 | v2 | TGLC files from the AWS copy of MAST first (same path, ETag checked), else `archive.stsci.edu`; waits of 5 to 60 s within the same 2 h budget |
| 305 to 307 | v3 | as v2, and archive files asked for ahead, six at a time |
| 308 to 333 | v4 | as v3; MAST queries (3 at a time) and AWS files (8 at a time) asked for ahead; failed requests tried again later; stars saved in the order in which they were ready; MAST read timeout 90 s instead of 300 s |

- **AWS against the files already saved:** v1 found 186 the same, 0 different and 68 not on AWS, and stopped because it asked for at least 200 equal files. The threshold was kept and the sample enlarged: v2 found 314 the same, 0 different and 112 not on AWS (sectors 53, 54 and 55).
- **Interruptions:** the run was interrupted several times on 28 December (MAST errors, changes of code, two copying errors caught by a sha256 check) and resumed each time.
- **Times that are not real:** for stars saved by v3 and v4, `retrieved_utc` of a file requested ahead, `query_s` and `fetch_s` are not real times.
- **Result:** 2,313 lookups, 333 stars, 6,743 files, none unreadable, finished 2026-12-28 12:21:07Z. The expected number was 6,748. The 5 missing files are all TESS-SPOC, sector 69: TIC 198161914, 287139872, 320324079 and 356146869 (committed script) and TIC 1551345500 (v4). The stars are used without them.

**Where the rest runs.** Bases, search, injected duos and report move from the development machine to a Google Colab CPU machine (8 cores, 50 GB), with one worker per core. Where `evaluate` with its fits runs is decided by the test below. The stars with the most sectors are searched first. Waits between tries are 5 to 60 s within the same 2 h budget. This changes the sentence "Bases, search, fits and report stay on the development machine". The light-curve tables, too, are written on Colab from the checked raw files, by the same `write_tables`, and not on the development machine.

**Bases.**
- Only the CCD-sectors that a fold 2 star needs are built: 26. The original command also counts CCD-sectors of earlier star lists, and would stop at the first one without a star position.
- The lists of field stars come from MAST's TAP service instead of the portal. Both read the same table. Row counts are checked against the server's own count. Three checks rebuilt 6, 3 and 4 stored portal tiles of earlier folds (some may be the same tile): every one had the same rows, order and values. Those checks used the service's direct query. The final run sends the same query through the service's queue, because direct queries are cut off after 60 s; a check of the queued form is reported with the results. Rows outside the 2 deg field, which the command drops anyway, are not asked for.
- The product lists come from the AWS directory listing; MAST is asked where a directory does not hold exactly one light curve. In 8 sectors with 100 observations each, the lists equalled MAST's.
- The first basis (sector 54, camera 3, CCD 4) used portal product lists for part of its stars before a restart, and the listing after it.

**Line endings.** The frozen hashes of the folds were made on Windows from CSV text with CR LF. On Linux the text has LF, so `p4_fold_hash.py` writes CR LF before hashing. With it, folds 0, 1 and 2 equal the frozen hashes; without it, none does.

**Tests on fold 1, before the search.**
- **Search,** `scripts/p3_platform_equivalence.py` with the limits of `configs/equivalence.toml`: equivalent (10 stars). Only `detections.masked_trials` was outside, the known text artefact ([platform equivalence](p3-platform-equivalence.md), section 3).
- **Object table:** 407 rows, all scored columns equal within 1e-6. The stage-1 label `product`, and `threshold` and `expected_detectable` which follow from it, can differ between any two runs, because a tie is decided by Python's string hash. Version 2 reads none of the three. The gate code is not changed for this.
- **Fits, first test: failed.** All 17 fits had the same status, but 4 of 17 moved by more than the limit of 0.2 sigma set before the test (largest 0.481). The project assistant had set that limit without measuring how far a fit moves when only the sampler's seed changes. That was then measured on the same 17 fits:

| Compared | Fit pairs | rms shift | Median | Largest | Fits over 0.2 sigma |
|---|---|---|---|---|---|
| Development machine and Colab, same seed | 17 | 0.131 | 0.056 | 0.481 | 4 (24 %) |
| Two seeds, both on Colab | 51 | 0.119 | 0.044 | 0.522 | 12 (24 %) |
| Development machine and Colab, other seed | 34 | 0.126 | 0.035 | 0.628 | 6 (18 %) |

- The first test could therefore not tell a wrong machine from the sampler's own scatter. It is reported as failed and it is not used to accept the machine.

**Fits, second test, fixed here before it is run.** `p4_fold2_fit_check.py`, on the 87 synthetic injections of the pilot fitter validation, which no gate fold and neither test above has used for this question. Each is fitted on Colab with the configured seed and with seed 1, and compared with the development machine's fit of 2026-12-01. It passes if all five hold:

1. the same inputs: injected truth, start, number of points and noise values (relative 1e-6);
2. at most 2 of 87 fits with the configured seed do not converge (development machine: 0);
3. for T0, radius ratio and T14, the mean shift between the machines is within 0.05 sigma of zero;
4. over the three together, the machine adds at most 0.1 sigma to the seed's own scatter (difference in quadrature), and the rms shift between the machines is at most 0.2 sigma;
5. the median ratio of the error bars is within 5 % of 1 for each parameter.

In simulations of the test, it passed 97 % of the time with no machine effect, and at most 1 % of the time with an added error of 0.2 sigma or a shift of 0.1 sigma.

**Consequence, fixed with it.** If it passes, the fold 2 fits (step `evaluate`) run on Colab. If any part fails, they run on the development machine from the search results made on Colab. The test is run once and no limit is changed after it. The result is reported either way.

**After the exam.** The results come back to the development machine as files, and Part B of this report is written whatever the result.

**The code that runs,** kept byte for byte under `scripts/` and left out of lint, format and type checks; `exam.sh` holds the order of the steps on Colab. sha256:

| File | sha256 |
|---|---|
| `colab_fold2_aws/aws_first_v1.py` | `d16b965fa46f1ae286d6aaf54cfeff151c867416229967b67dbca9c3b77b507f` |
| `colab_fold2_aws/aws_first_v2.py` | `f0a72011a3f4de6dc39abcf452eab80f36429b1f74739252c8509dcdc4cde640` |
| `colab_fold2_aws/aws_first_v3.py` | `de0652baed4f905bc3e0f86cafe3801b585534db56bdd0915dc3ae496c798a66` |
| `colab_fold2_aws/aws_first_v4.py` | `05786bc903998d35030d292c71a1d0e1908234bd18caefeb0ec4686ddd7f4339` |
| `colab_fold2_aws/test_aws_first_v4.py` | `2c618ecea3e0975db111eee173ef0d20786abfe4274572fc33ebceac6100f987` |
| `colab_fold2_exam/count_files.py` | `36c7dd9d1bce1e98c40e8e6e612d5e659a42dd048cfe547ac0ef757ef29c224e` |
| `colab_fold2_exam/exam.sh` | `519ac45f42a1411a09773c29e7ca078b93840e6758e0c07e6c8621962fa9f6a3` |
| `colab_fold2_exam/p4_fold2_ahead.py` | `52678ee8d96fb738391607466bb83de130e08eec4e67201558c4a39169f1d88d` |
| `colab_fold2_exam/p4_fold2_colab_test.py` | `c76596dad88f6074bc01d10f1bf2ae80f0e03c1c731ce84b24fc2ac2309d8a10` |
| `colab_fold2_exam/p4_fold2_fit_check.py` | `39c7a1a975a0729f9cb767632391547fa31e934340894b4620102a7a8428bde4` |
| `colab_fold2_exam/p4_fold2_fit_scatter.py` | `431ecc44ec0d47c3d6025c39cbf54b20edb9767e3dcad716601c75e67ef15da5` |
| `colab_fold2_exam/p4_fold2_tiles.py` | `307cd8214eee6498ae98fc3e77f00d235456da9cf757011deb7b4010fd6a448d` |
| `colab_fold2_exam/p4_fold_hash.py` | `099e0116e69f87f2e0e29a54399497c9fa6c8ba5a0ce03c0f1ad9300de1c5e94` |
| `colab_fold2_exam/p4_gate_v2_fold2_colab.py` | `0d8cd346869af9bc3f1f4809efa5f7ca93442d4d21c460034aa5d7ff417e3831` |

**Second amendment, 2026-12-28 (author's decision): how the report is started.** Made after the search (389 of 389 stars, no failure), the second fit test and the step `evaluate` (14 fits), and before any statistic or verdict of fold 2 was computed or seen. The second fit test passed in all five parts: rms shift between the machines 0.0607 sigma, between seeds 0.0669, added scatter 0.0000, largest mean shift 0.0065, no fit without convergence.

- **What happened:** the step `report` stopped with `OverflowError: cannot convert float infinity to integer` in `propagated_t0`. To find the cause, the following was looked at and nothing else: the object list, which of the 14 fits have non-finite numbers, and for that one fit its kind, the kind in the scored table and the period error of its detection.
- **Cause:** one periodic fit has an infinite mid-time and period, because the search gave its detection an infinite period error and the period prior is set from it (fault b1).
- **What it touches:** section 6 reports periodic fits and does not score them, so this fit enters neither coverage, bias nor the convergence count.
- **What is done:** the report is run through `scripts/colab_fold2_exam/p4_gate_v2_fold2_report.py`, which gives that fit z = NaN ("no value") for the mid-time and the period. If a single or duo fit had no finite mid-time or period, the script would still stop. No rule, threshold, seed or gate code changes, and the fault itself is reported, not fixed. This departs from the letter of "A bug found after that is reported, not fixed" (section 7) only in how the report is started.
- **Check:** on made-up data, the verdict and every scored statistic were identical with NaN, 0 and 1,000,000 as the z of a periodic fit.
- **Injected duos:** the step `duos` may be run before the report instead of after its exit code 6. The injected duos use their own fixed seed, and the report uses them only if fewer than 10 real duo cases count, as section 4 says.
- **sha256 of the script:** `0961fdc6f30c127160d33d9a3ef7fb34aa2bfb3b056a502e75fc2835cfcf472a`.
