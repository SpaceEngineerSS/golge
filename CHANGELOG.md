# Changelog

All notable changes to GÖLGE are recorded here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses [Semantic Versioning](https://semver.org/spec/v2.0.0.html). A change to a rule that judges data is also recorded in [docs/preregistrations.md](docs/preregistrations.md) with its commit.

## [Unreleased]

### Validation

- Version 2 of the validation gate passed on fold 2, its last fresh fold, on 2026-12-28 ([report, Part B](docs/reports/p4-gate-v2-proposal.md)): 48 of 52 expected-detectable objects detected (92.3 %), the true period among the aliases of all 183 recovered injected duos, coverage and bias passed for T0, radius ratio and T14.
- Its limits: coverage rests on 7 to 11 single-event fits, and the errors of the radius ratio and T14 may be too small; no real duo was tested; detection would be 48 of 61 (78.7 %) under the uncalibrated model; periods from the periodic fitter stay not validated (fault b1).
- It applies to campaigns run after that date. Campaigns 1 to 20 and the published paper stay "exploratory, validation incomplete".
- The gate record of fold 2 carries over to campaigns 21 to 28 only under a rule written after its result was known ([ADR 0001](docs/decisions/0001-scope.md), amendment of 2026-12-28). `golge.validation.carryover` checks the rule: it lists every difference in `configs/` (by parsed value) and `src/` from the state the gate tested, and refuses all but the few the rule names. `uv.lock` must be the file the gate run was installed from (addition of 2026-12-29). A second addition of the same day allows `[mast] tic_box_budget_s`, a wait that had been changed on the machine of campaigns 21 to 27 before the rule allowed it, without effect on them. `scripts/` is not covered, so the verdict says nothing about triage and vetting.
- `golge export-candidates` tries the exact match first, then the carry-over rule, and says which one held. It now reads the gate record where `gate-report` writes it, and compares the hash that `gate-report` records; before, it looked in another folder and could not have accepted any record.
- The code that ran fold 2 on Google Colab is in `scripts/colab_fold2_aws/` and `scripts/colab_fold2_exam/`.
- The fields of campaigns 21 to 28 are in `configs/exploratory.toml`, as approved in the [campaign plan](docs/reports/p4-campaign-plan.md).
- Campaigns 21 to 27 were searched on Google Colab on 2026-12-29 ([report](docs/reports/p4-campaign-21-27-run.md)): 14,000 stars, triaged with the stage-1 rules only.
- Campaigns 29 to 64, the other 36 fields that pass the field rule, are in `configs/exploratory.toml` ([plan](docs/reports/p4-campaign-plan.md), second note of 2026-12-29). The queue stays disabled. Campaigns 28 to 36 and 38 to 64 were searched on Google Colab on 2026-12-29 and 2026-12-30 (72,000 stars).
- Campaigns 65 to 108 search the rest of the same fields, 29,646 stars that were not drawn and that no cotrending basis used ([plan](docs/reports/p4-campaign-plan.md), third note of 2026-12-31). `scripts/p4_rest_select.py` selects them.
- A joint shape test for stars whose dips share one period is pre-registered ([T3J](docs/reports/p4-joint-fit.md)), after two such stars had been seen and before any joint fit. It must pass a test on made-up systems before it is used. `scripts/p4_joint_fit.py` runs both. The first version of the rule took the longest period that fits, which can be twice the true one; corrected before any run. The test was not passed (104 of 120 intervals hold the true radius, 108 needed), so T3J is not used. A second and last test (J6b) is pre-registered, with only systems that can be fitted, all new, and the same limits. It was passed (110 of 120 intervals, no stellar companion passed), so T3J may be used, for stars that meet J1 only.
- How many planets the search of campaigns 21 to 108 would find was measured with one made-up planet in each of 6,000 stars, through the search and the stage-2 triage ([rule and result](docs/reports/p4-planet-recovery.md), `scripts/p4_planet_recovery.py`): 22 % found and 11 % kept over all sizes, 47 % and 21 % for 1.2 to 2 RJ. The triage removes half of the found planets, mostly by the repeating rule.
- Stars that only the repeating rule of the triage removed are read again under a rule of their own ([repeating stars](docs/reports/p4-repeating-stars.md), `scripts/p4_repeating_stars.py`). Of 73 such stars, 17 have a period without a sign of a binary, and 3 pass the joint shape test. Of the made-up planets lost to the repeating rule, 68 % come back, and 42 of 60 of those pass the fit. In the vetting, two of the 3 stars are eclipsing binaries whose deeper eclipse the rule did not see, and one stays inconclusive.
- A limit on a companion's mass from the Gaia DR4 epoch velocities is pre-registered, after a first look at them, and passed its test ([velocities](docs/reports/p4-velocities.md), `scripts/p4_velocities.py`).

### Fixed

- `explore-bases` no longer stops at the one QLP file that is broken in the archive, and the periodic search no longer stops at a star for which no transit is fitted. Both kept 3,464 stars unsearched. `golge.validation.carryover` allows exactly these two changes ([ADR 0001](docs/decisions/0001-scope.md), addition of 2026-12-31).
- The README and the research note (`paper/rnaas.tex`) no longer call TIC 28245562 a single-transit candidate. Both follow version 2 of the survey paper: a 95.0-day spectroscopic binary in Gaia DR4, whose event is most likely an eclipse of it. The note cites version 2 (`paper/refs.bib`).
- The survey paper's test of a conjunction of TIC 28245562 at its TESS event used the epoch-velocity fit's coarse grid, whose periods near 95 d are 0.6 d apart and move a conjunction by about 17 d over the orbits to the event. A fine grid refined from its best points (`paper/scripts/occultation.py`) replaces it: a primary conjunction at the event costs Δχ² = 2.9 (was 5.9, quoted as 2.4 sigma) but only at the bound e = 0.97, with a companion of at least 1.3 Msun; a secondary conjunction costs 0.8 (the coarse grid gave 67) with an orbit within DR4's errors ([fourth review](docs/reports/p3-review-4-2026-12-20.md)).
- The survey paper no longer says that the masked-pass defect cannot remove a real dip: the triage measures at the masked pass's time, so it can.
- The survey paper's duration factor for an eccentric orbit is √(1 − e²)/(1 + e sin ω); it was printed inverted. The period range it gives is unchanged ([second review](docs/reports/p3-review-2-2026-12-20.md)).
- The follow-up's covered time (F1 `covered_days`) is the union of the light curves' covered intervals; before, it summed them, so a day covered by TESS-SPOC and QLP of one sector counted twice (TIC 28245562: 66.4 d, now 37.2 d). The period exclusions were not affected ([report](docs/reports/p3-review-2026-12-19.md)).
- The paper's rate limit (`paper/scripts/rate_limit.py`) applies the triage's keep rate only to companions of at most 2 Jupiter radii for each star, counts only sectors with a TESS-SPOC light curve and stars with at most two transits in their data, and counts an injected single event as recovered only by a single TCE. Before, it gave N_eff 79 and limits of 3.8 % (no detection) and 6.0 % (one); now N_eff 22 and limits of 13.6 % (no detection) and 28.7 % (two, both stars the rules keep as candidates counted) ([report](docs/reports/p3-review-2026-12-19.md)).
- Figure 3 of the paper counts an injected single event as recovered only by a promoted single TCE. The injection campaign put up to ten single events on a star in one search, and two could be found together as one duo TCE (290 of 686 recovered singles).

### Added

- The scripts that apply [pre-registration 2](docs/preregistration-2.md) to campaigns from 21 on: `scripts/p4_campaign_triage.py` (A1 to A3, into `triage2/`, with a table of every TCE that differs from stage 1) and `scripts/p4_vetting.py` (A4 to A6: T3 v2, T7, and T6 against a catalogue snapshot, fail-closed). The rules and values are unchanged; the scripts were written after the stage-1 triage of campaigns 21 to 27 had been read ([note of 2026-12-29](docs/preregistrations.md)).
- `scripts/p3_vetting.py`: the title of a duo's period figure names the duo's own separation; it always said 680.80 d, the first target's.
- After the final checks before the paper's second Zenodo version ([report](docs/reports/p3-review-5-2026-12-20.md)), the survey paper adds:
  - TIC 207363637 (CTOI 207363637.01, Salinas et al. 2025), a community candidate in the limit's range that the triage set aside as a known object: three events found by the search, a period of 69.509 d derived from their separations (not validated), and why the limits stand; with the lesson that the repeating rule removes three-transit candidates;
  - in Figure 3's caption, that periodic injections above 200 d are recovered only by single and duo TCEs at an injected epoch (0 of 332 by a periodic TCE);
  - the exceptions to rules written before their data were seen (Section 3.5), and the tensions of the occultation reading of TIC 28245562 (duration, depth, shape).
- After the fourth review ([report](docs/reports/p3-review-4-2026-12-20.md)), the survey paper adds:
  - the occultation test of TIC 28245562 (`paper/scripts/occultation.py`, `paper/occultation.json`, with the TESS response function `paper/tess-response-function-v2.0.csv`): the epoch velocities with either conjunction at the event, the duration, depth and geometric probability of each eclipse for a 0.30 Msun, 0.30 Rsun, 3300 K companion, and the TESS coverage of the primary conjunction; its event now reads most likely as the companion's secondary eclipse, the verdict unchanged;
  - the equation for N_eff, what the radius-ratio range means (Jupiter around a 1.2 Rsun star is k = 0.086, below it) and that the limit does not constrain long-period giants beyond radial velocities (about 4 % at 50 to 500 d from Cumming et al. 2008);
  - the names of the other stars that Gaia DR4 gives an orbit or an acceleration;
  - the T6 lesson in `docs/lessons.md`: a verdict that depended on SIMBAD's availability.
- After the third review ([report](docs/reports/p3-review-3-2026-12-20.md)), the survey paper adds:
  - a limit counting three detections (TIC 171516986 as well): 35.3 %, or 47.1 % without campaigns 1, 2 and 4 to 6;
  - the reconciliation of TIC 28245562's minimum companion mass (0.30 Msun; DR4's 0.22 is the 16th percentile);
  - the significance of a conjunction at its event (2.4 sigma, 2.1 scaled);
  - the decomposition of the gate's SNR ratio against injected singles (`paper/scripts/injection_depth.py`, `paper/injection_depth.json`);
  - campaigns 1, 2 and 4 to 6 as a development set and campaigns 7 to 20 as the blind set;
  - a table of the triage's rules with every level (`tab_rules.tex`);
  - the shares of searched star-sectors by product and cotrending state;
  - the T3 lesson in `docs/lessons.md`.
- `paper/scripts/dr4_extra.py`: Gaia DR4 for every star the rules keep open or as a candidate (`paper/dr4_extra.json`). It covers TIC 28245562's SB1 orbit (95.0 d, e = 0.76), a fit of its 35 epoch velocities (`paper/dr4_epoch_rv_299142174359616256.csv`), the conjunction and eclipse duration that orbit predicts, and the photocentre motion of its minimum companion masses; TIC 284992028's 3.219-d SB1 orbit; and for TIC 171516986 the velocity an eclipsing M dwarf would cause, with DR4 photometry and TESS sectors at its predicted epochs. Added after the second review, not pre-registered; no verdict depends on it.
- T6 run again for the five stars SIMBAD had not answered for; it now passes for TIC 171516986, 63015614 and 386838610. No verdict changed. `paperlib.first_vetting` applies a re-run to the stars vetted first.
- The paper's limit is also given without campaigns 1, 2 and 4 to 6, whose data informed the triage's rules (`paper/limit.toml` `rule_campaigns`): 18.2 % (no detection) and 38.2 % (two). Figure 3 adds the recovery of single events in TESS-SPOC sectors. The gate's post-mortem counts are quoted from `paper/gate_postmortem.toml`.
- `paper/scripts/cand_extra.py`: the Gaia DR3 astrometry and radial velocities of TIC 28245562, the companion mass they imply, and the PRF chi-square of the target and the neighbour alone (`paper/cand_extra.json`).
- The vetting tests T1 to T6 ran on every other survivor star of the triage, with the pre-registered rules unchanged (run `vetting@7bcf3e1`); Table 2 of the paper gives each verdict.
- `scripts/p3_vetting_t6.py` runs T6 again on stars already vetted, with the same rules, and writes `t6_rerun.json` beside `vetting.json` with the old and new T6 and verdict. The survivor vetting read a data copy without the known-object tables, which T6 skipped without counting them as not reached, and SIMBAD timed out for most stars; with the tables in place and SIMBAD answering, the verdict of TIC 284992028 changed from "TCE, vetting inconclusive" to "candidate". No other verdict changed.
- `paper/scripts/inconclusive_extra.py`: the Gaia DR3 checks of TIC 28245562 (astrometry, non-single-star solutions and their orbits, radial-velocity variability by Katz et al. 2023 and the companion mass it implies, FLAME and GSP-Phot radii), for every star the rules keep open or as a candidate (`paper/inconclusive_extra.json`); added after the review, not pre-registered.
- `paper/scripts/gap_extra.py` and `fig_gap.py`: TIC 284992028's event at a 0.21-d data gap, its 3.31-d variability and the T3 fit without data before ingress (`paper/gap_extra.json`, `figures/gap_event.pdf`).
- The survey paper names its two most-examined stars by their verdicts: TIC 284992028 is the one candidate under the vetting rule, and TIC 28245562 a TCE whose vetting is inconclusive, followed up. Section 8 says that the no-detection limit treats the 18 other inconclusive stars and the 2 not vetted as non-detections on the strength of readings and added checks, and that counting all 22 stars the vetting did not rule out gives no bound (143 %). Figure 8 shows every survivor with its verdict class. The introduction cites the first version and the review report.
- `docs/RELEASE.md`: the research note (`paper/rnaas.tex`) is not built or shipped.
- `docs/lessons.md`: weaknesses of the rules shown by results, for the next pre-registration (the edge rule's 0.5-d gap length; T3 without data before ingress). The rules in force are unchanged.

## [1.0.0] - unreleased

The first public release: the code and records of the exploratory survey of TESS full-frame-image light curves for long-period single and duo transits. Every result is labelled "exploratory, validation incomplete"; the validation gate has not passed.

### Added

- Star selection: FFI-only stars with 10 ≤ Tmag ≤ 13.5 (campaigns; the general selection allows 10 to 16) and a multi-year baseline, per sky field (`golge select`, `explore-select`).
- Light-curve fetch and normalisation of QLP and TESS-SPOC high-level science products, with an indexed fast path and a capped raw-file cache (ADR 0006).
- Cotrending of QLP light curves with SysRem bases per CCD-sector, adopted after the confirmatory test of ADR 0005, and biweight detrending.
- The search for single events, duo pairs and periodic signals, with promotion by false-alarm rates from null realisations.
- Campaigns that run resumably in a chain, from selection to the reports, on Windows and Linux, including STScI's TIKE (`scripts/p3_campaign_continue.sh`, `scripts/p3_campaign_series.sh`).
- The triage with ordered, pre-registered rules, its calibration, and its sensitivity measured by injection and recovery (`scripts/p3_triage_recovery.sh`).
- The second look at events the triage removes, and the report of eclipsing-binary candidates no catalogue knows.
- Pixel-level vetting of survivors, tests T1 to T6 (`scripts/p3_vetting.sh`), and the follow-up of one single event, steps F1 to F6, with a PRF fit and ground and space archives (`scripts/p3_followup.sh`).
- The validation gate on sealed folds of known objects, which export requires (`golge export-candidates`). An install unpacked from a `git archive` now hashes like a checkout of the same commit, so the gate can run on TIKE.
- Documentation: reproducibility, pre-registrations, glossary, TIKE, release steps; community files, issue forms and CI on pull requests and manual runs.
- The survey paper (AASTeX v7) and a research note in `paper/`, built with `make` from a generated numbers table and one script per figure; every number and figure is read from the pipeline's files.

### Changed

- Development Status is "4 - Beta" (it was "3 - Alpha").
- A kit made from a detached checkout names a branch that holds its commit (main first) and says `detached=yes` in `ARCHIVE_COMMIT`; before, the branch field was empty.
- The licence is MIT (it was BSD-3-Clause before the release). Third-party terms are in `NOTICE`.

### Fixed

- A masked pass that finds no dip near a single event (best box with SNR ≤ 0) is reported as a failed measurement; the TCE keeps its search-pass values. Before, the least negative box was kept as the measurement ([report](docs/reports/p3-masked-pass-sign.md)).

### Removed

- Work-in-progress fitter diagnosis tools (`scripts/wip_fit_dev/`); they remain in the git history.

### Known limitations

- The validation gate failed on fold 1 ([report](docs/reports/p3-gate-fold1.md), [post-mortem](docs/reports/p3-gate-fold1-postmortem.md)), so no candidate can be exported.
- Campaigns 1 to 20 ran before the masked-pass fix and were not run again: their tables keep six single events and at least two duos whose masked pass found no dip, among them one triage survivor ([report](docs/reports/p3-masked-pass-sign.md)).
- batman-package and leo-vetter are GPL-3.0 dependencies, installed separately (`NOTICE`).

[Unreleased]: https://github.com/SpaceEngineerSS/golge/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/SpaceEngineerSS/golge/releases/tag/v1.0.0
