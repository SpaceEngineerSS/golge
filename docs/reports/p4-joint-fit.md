# A joint shape test for stars whose dips share one period (T3J)

**Label: exploratory.** An amendment to [pre-registration 2](../preregistration-2.md), approved by the author on 2026-12-31 (11:24, Istanbul). Every rule and value below is fixed by the commit that adds this file. It was written **after** the two stars it is for had been seen (J0), and before a joint fit of any star, real or made up, had been run. Part A of pre-registration 2 is not edited.

## J0. What was known when this was written
- **It is written after seeing the stars it is for.** Pre-registration 2 vets the surviving event, or a pair, each dip fitted alone with the period free. Two stars show more dips than that:
  - TIC 63816784: T3 inconclusive (0.95 +1.72/-0.09 RJ, interval wider than a factor 3), all other needed tests PASS. Four dips seen by hand, about 18.916 d apart.
  - TIC 205825550: not yet vetted. Five dips seen by hand, 13.5198 d apart. A trapezoid fit suggests a pass close to the star's edge (b about 0.96, circular orbit).
- So a candidate that this rule makes is **post hoc for these two stars**, and every table says so. The verdict of the original rules stays on record and is printed beside it.
- The rule is applied to every star that meets J1, not only to these two.
- **No threshold of T1, T2, T3, T6 or T7 is changed.** Only the data that T3 is given change.

## J1. Which stars
A star whose surviving event (or pair) has been vetted, with T1, T6 and T7 PASS and T3 the only test that stops it.

## J2. Establishing the period
1. Box depth of width T14 (the triage's, of the vetted event) along every sector, on the product searched there (TESS-SPOC, else QLP), quality-0 cadences only, measured as T4's windows are (`golge.vetting.aliases.window`). Error of a depth: the larger of that window's own error and 1.4826 x MAD of the sector's box depths, so that slow noise and scattered light count.
2. Trial periods from 1 d to the length of the data, in steps that move no epoch by more than 0.25 T14. The depth of an epoch is the largest within 0.25 T14 of it. The period and first epoch are then fitted by least squares to the times of the dips found, and the conditions below are judged at the fitted period.
3. An epoch is covered when it has at least 0.7 of its expected good cadences (the gate's value) and an error below a third of the vetted event's depth. An epoch that cannot tell counts neither for nor against. (Known when this was written: the epoch of TIC 205825550 at BTJD 2805.54 lies in scattered light.)
4. A period is accepted when all hold:
   - every vetted event falls on an epoch, and there are at least three dips in all;
   - every added dip is at least 4 sigma, and the added ones together at least 7 sigma;
   - no covered epoch is shallower than the vetted event's depth by more than 3 of its errors (`alias_sigma`);
   - every dip's depth agrees with the weighted mean within 3 combined errors (`agree_sigma`).
5. The accepted period with the most dips is taken, and the longest of those with equally many. If another period with as many dips is not a whole fraction of it, the test is INCONCLUSIVE. (**Corrected on 2026-12-31, before the rule was run on any star, real or made up.** The first version, commit `b9c327b`, took the longest accepted period outright. A unit test showed the mistake: twice the true period is accepted too, with every other dip left unexplained.)
6. T1 is run on every added dip, with its own rule. A FAIL on any of them fails the star. A dip whose T1 is INCONCLUSIVE is left out of the fit.

## J3. The fit
- One batman model for all dips: one radius ratio k, impact parameter b, stellar density, limb darkening, first epoch and period. Priors of k, b, density and limb darkening, the sampler, live points, stopping rule and seed as in T3. A quadratic baseline and an error per dip, a window of 4 T14 on each side and the exposure time of each sector, as in T3.
- Period prior: uniform, wide enough to move the last dip by half a T14 against the first.
- **Eccentricity is free**: e from the Beta distribution of Kipping (2013; 0.867, 3.03), argument of periastron uniform, orbits that touch the star refused. With a known period a circular orbit would turn a wrong speed into a wrong radius.
- A dip without flux on both sides (A4's coverage) is left out; at least three must remain.

## J4. Two checks against eclipsing binaries
- **Odd and even dips:** mean depths that differ by more than 3 combined errors: FAIL. Fewer than two of either kind: reported, not judged.
- **Secondary eclipse** at half a period after the dips, above 3 sigma (`secondary_sigma`): FAIL. This does not exclude an eccentric binary; T7 has to.

## J5. The verdict
- T3's own levels on the joint posterior: FAIL when the 2.5th percentile of the radius is above 2 RJ; INCONCLUSIVE when P(grazing) is above 0.5, the median T12/T14 above 0.4, or the 95 % radius interval wider than a factor 3; otherwise PASS.
- T3J then takes the place of T3 in the verdict. T7 is judged again with every dip used.
- The result is called **"candidate (joint fit, post hoc)"**, never just "candidate". A star that is still grazing stays "TCE, vetting inconclusive". The rule is not changed again to let it through.

## J6. Test of the method before any real star is fitted
- **120 made-up systems**: 60 planets (0.5 to 1.5 RJ) and 60 stellar companions (2.5 to 6 RJ, k at most 0.5, T3's own limit), seed 20261231.
  - Each is put into the light curve of a star of campaigns 21 to 108 that has no surviving event; the stars are drawn at random without repeats.
  - Period log-uniform from 10 to 60 d, impact parameter uniform from 0 to 1 + k, eccentricity from the prior of J3. The star's true density, radius and limb darkening are drawn from the same errors that the fit is given.
  - Kept only when it could reach the test: three to five covered dips; a depth that the triage would not call stellar (k-equivalent radius at most 2 RJ, `max_radius_rjup`); every dip at least 4 sigma; and the true period accepted by J2 from the strongest dip, whose time and duration are given with errors of 0.1 T14 and 10 %. Drawing goes on until there are 60 of each kind. The number drawn and the reasons for refusal are reported.
- **T3J is used only if both hold:**
  - the 95 % radius interval holds the true radius in at least 90 % of the 120;
  - at most 3 of the 60 stellar companions PASS.
- Also reported: how many planets PASS, how often J2 takes a wrong period, and the same numbers for grazing and non-grazing systems.
- T1, T6 and T7 are not tested here.
- If a programming error is found, it is corrected, named here, and the whole test is run again. No value above is changed.
- If the test fails, T3J is not used and both stars keep their verdicts.

## J7. What it cannot show
- A PASS bounds the size, not the mass. A brown dwarf has the size of Jupiter.
- The stellar radius is the TIC's.
- For the two stars the period was first seen by hand, so J2 confirms it; it does not discover it.

## Result of the test of J6 (2026-12-31): not passed, T3J is not used

Run with the code `a4eb17e` on Google Colab; output `<data>/previews/joint_fit/test/` (`draws.jsonl`, `systems.jsonl`, `result.json`). 13,918 systems were drawn to reach 60 of each kind.

| | Made up | PASS | INCONCLUSIVE | FAIL | Fitted | 95 % interval holds the true radius |
|---|---|---|---|---|---|---|
| Planets | 60 | 43 | 17 | 0 | 54 | 52 |
| of them not grazing | 55 | 43 | 12 | 0 | 49 | 48 |
| Stellar companions (all grazing) | 60 | 0 | 39 | 21 | 56 | 52 |
| All | 120 | 43 | 56 | 21 | 110 | 104 |

- **Limit 1, the interval holds the true radius in at least 90 % of the 120: 104 of 120, 86.7 %. Not met.**
- Limit 2, at most 3 of the 60 stellar companions PASS: 0 of 60. Met.
- **So T3J is not used, as J6 says. TIC 63816784 and TIC 205825550 keep their verdicts, "TCE, vetting inconclusive".** No joint fit of either star has been run.
- **Why.** Ten systems were never fitted, because fewer than three of their dips have flux on both sides (J3). They have no interval and count as misses under the text of the rule. Of the 110 that were fitted, 104 hold the truth (94.5 %, for a nominal 95 %). The draw should have left out systems that J3 cannot fit; J6 as written did not.
- **The rule is not rewritten after its result.** Counting only the fitted systems would pass it, but that choice would be made with the answer known. This was seen after 23 systems and left as it was. A second version would need a new text, new made-up systems and its own commit, and would have to state this result.

## J6b. A second and last test (approved by the author on 2026-12-31, 17:07, Istanbul)

**Written after the result above was known**, and before any system of this test was drawn. J1 to J5 and both limits of J6 are unchanged. The first test stays on record as not passed, and every report of T3J names both tests.
- **What was wrong with the first one.** J6 meant to make systems "that could reach the test", but it also kept systems that J3 refuses to fit. For a real star that refusal gives INCONCLUSIVE and no radius; it is not a wrong radius.
- **The only change of the draw:** a system is refused when fewer than three of its dips have flux on both sides, by the same function that J3 uses. The number of such refusals is reported.
- **Everything is new:** seed 20270101 in place of 20261231, 60 planets and 60 stellar companions, and none of the 120 stars of the first test.
- **T3J is used only if both hold, as before:** the 95 % radius interval holds the true radius in at least 90 % of the 120, and at most 3 of the 60 stellar companions PASS. A system that is not fitted for any other reason still counts as a miss.
- **There is no third test.** If this one is not passed, T3J is dropped.
- **What it can change:** of the stars known now only TIC 63816784 meets J1. A PASS makes it a "candidate (joint fit, post hoc)", and nothing more.

### Result of the second test (2026-12-31, 18:20 UTC): passed

Code `9ba25a2`, Colab; `previews/joint_fit/test2/result.json`, sha256 `aae5655202bcfcdf…`. 11,118 systems drawn; 58 of the refusals (54 planets, 4 companions) are the new one, fewer than three dips with flux on both sides. All 120 chosen systems were fitted.

| | Limit | Found |
|---|---|---|
| 95 % interval holds the true radius | at least 90 % of 120 (108) | **110 (91.7 %)** |
| Stellar companions that PASS | at most 3 of 60 | **0** |

- Planets: 54 PASS, 6 INCONCLUSIVE, 0 FAIL; 54 of 60 intervals hold the truth. Companions: 0 PASS, 39 INCONCLUSIVE, 21 FAIL; 56 of 60.
- **T3J may be used** for stars that meet J1, with both tests named. The intervals are a little narrow: 91.7 % hold the truth, not 95 %.

