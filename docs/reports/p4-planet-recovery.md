# How many planets the search of campaigns 21 to 108 would find

**Label: exploratory, validation incomplete; synthetic (made-up planets).** Approved by the author on 2026-12-31 (21:37, Istanbul). Part A is written before any made-up planet was put into a star of these campaigns. Part B holds the results.

**What was known when this was written:** the survivors of campaigns 21 to 108 and their vetting so far. The radius bins and the lower end of the periods below were chosen with that knowledge. No star is named here; the stars are reported with the paper. The result decides nothing about any star.

## Part A. The rule

### R1. Why
- The recovery used so far was measured on stars of campaigns 1 and 2 and of the injection campaign, with up to ten events on a star in one search, and joined to the share of events that the stage-1 triage keeps. Campaigns 21 to 108 have other stars, more sectors and the stage-2 triage.
- Here **one whole planet** is put into each star, with all its transits, and goes through the search and the stage-2 triage as a real star does.

### R2. The stars
- The pool: every star of campaigns 21 to 108 with a light curve and a finished search, without an event that survived the stage-2 triage. A star of two campaigns counts once, in the first.
- **6,000 stars** in a random order (seed 20270102). A star takes no part, and is counted with its reason, when the TIC has no radius or no mass, when limb darkening cannot be computed, when its search took more than 600 s, when the search job of today has other bases than the finished search, or when no draw of R3 is covered.

### R3. The planet
- Radius log-uniform from 0.3 to 2.0 RJ; period log-uniform from 10 to 500 d; impact parameter uniform from 0 to 1; circular orbit; a random phase. Limb darkening of the star, as in the earlier injections.
- 500 draws per star. A draw is *covered* when at least one transit has good cadences over at least 70 % of its duration (`duo_epoch_coverage`). `f` is the covered share of the 500; the first covered draw is the planet of this star.
- The transits are multiplied into the raw flux before any cleaning, as in the earlier injections.

### R4. Search and triage
- The campaign's own search job for the star, with the present code, unchanged, plus the planet. Then the stage-1 rules and A1 to A3 of pre-registration 2 on every promoted TCE of that search, with the planet's transits in every product. The other stars of a CCD-sector are those of the campaign's own search.
- **Found:** a promoted TCE of any kind has an event within half a transit duration of a covered transit, and the finished search of the star had none there.
- **Kept:** at least one of those TCEs survives the stage-2 triage. A star that A2 only lists as "repeating, consistent" is counted apart and is not kept. A star on a known object is not kept.
- **Not measured:** the look at the pixels by hand, T1 and the other vetting tests. A real planet can still be lost there, so "kept" is not "called a candidate".

### R5. First a check of the machinery
40 stars of the pool (seed 20270103) are searched again without a planet. Their TCE tables must be the same as those of the finished search, apart from the columns that name the run. If one differs, nothing is run until the reason is found and written here.

### R6. What is reported
- The share found and the share kept, with 95 % Clopper-Pearson intervals: by radius (0.3 to 0.6, 0.6 to 1.2, 1.2 to 2.0 RJ), by period (10 to 20, 20 to 50, 50 to 150, 150 to 500 d), by covered transits (1, 2, 3 or more) and by TESS magnitude; the rules that remove found planets.
- **The number of stars the search is worth**, `N_eff` = (stars of the pool / stars drawn) x the sum over the drawn stars of `f` x (R_star / a) x kept, over the share of the draws' distribution that the bin takes. Stars that took no part add nothing. Its 95 % interval: 10,000 bootstrap draws of the stars.
- **Upper limits** (95 %, Poisson, as in `paper/scripts/rate_limit.py`) on the number of planets per star, for 0.3 to 0.6, 0.6 to 1.2, 1.2 to 2.0 and 0.6 to 2.0 RJ, each for 10 to 500 d and for 50 to 500 d. Two counts are used for each: every star called a candidate by any rule, and these plus every star left "vetting inconclusive". A star counts in the bin of its fitted median radius; one of unknown period counts in both period ranges.
- These limits are the main ones for campaigns 21 to 108. The one by the earlier method is given beside them, as the campaign plan says.
- There is no pass or fail, and no rule of the search, the triage or the vetting is changed by what comes out.

## Part B. The results (2026-12-31, 20:25 UTC)

Code `e8de9e9`, Colab; `previews/planet_recovery/result.json`, sha256 `d098a36067bb2483…`.

- **R5 passed:** 39 of the 40 stars were searched again (one has no radius or mass); all 64 TCEs are the same as in the finished search.
- Pool 118,895 stars; 6,000 drawn; none failed. 355 took no part: 339 without radius or mass, 10 with other bases today, 4 without limb darkening, 2 with a search over 600 s. So **5,645 planets**. Ten of them fell on an event that the finished search already had, and count as not found.

### B1. Found and kept

| | Planets | Found | Kept (95 % interval) |
|---|---|---|---|
| **All** | 5,645 | 21.9 % | **11.1 %** (10.2 to 11.9) |
| Radius 0.3 to 0.6 RJ | 2,098 | 2.3 % | 1.3 % (0.9 to 1.9) |
| 0.6 to 1.2 RJ | 2,061 | 24.1 % | 13.4 % (12.0 to 15.0) |
| 1.2 to 2.0 RJ | 1,486 | 46.5 % | 21.5 % (19.4 to 23.6) |
| Period 10 to 20 d | 1,647 | 23.8 % | 5.2 % (4.1 to 6.3) |
| 20 to 50 d | 1,980 | 21.7 % | 11.3 % (10.0 to 12.8) |
| 50 to 150 d | 1,410 | 20.6 % | 15.4 % (13.5 to 17.4) |
| 150 to 500 d | 608 | 20.2 % | 16.1 % (13.3 to 19.3) |
| 1 covered transit | 2,334 | 16.4 % | 12.9 % (11.6 to 14.4) |
| 2 | 1,378 | 22.5 % | 17.0 % (15.0 to 19.1) |
| 3 or more | 1,933 | 28.1 % | 4.6 % (3.7 to 5.6) |
| Tmag 10 to 11 | 293 | 51.9 % | 26.3 % (21.3 to 31.7) |
| 11 to 12 | 929 | 39.8 % | 20.5 % (17.9 to 23.2) |
| 12 to 13 | 2,320 | 22.8 % | 11.7 % (10.4 to 13.1) |
| 13 and fainter | 2,103 | 8.8 % | 4.0 % (3.2 to 5.0) |

- **The triage removes about half of the planets that the search finds** (612 of 1,236). The rules set most often on them: repeating events 493, edge 339, same time on other stars 196, same-time excess 116 (a planet can have several).
- The repeating rule is the largest loss: of the planets with three or more covered transits it leaves about one in six. That is what it was made for (this search is for one or two transits), and A2 lists only 39 of the removed planets for reading.
- These shares are over every star and size of the pool. They are not to be compared with the recovery of the earlier limit, which was for radius ratios of 0.1 to 0.2 and for single transits in TESS-SPOC sectors.

### B2. The number of stars the search is worth, and the limits

| Radius | Period | `N_eff` (95 % interval) | Upper limit if no star is counted |
|---|---|---|---|
| 0.3 to 0.6 RJ | 10 to 500 d | 17.5 (10.5 to 25.8) | 17.1 % |
| | 50 to 500 d | 6.5 (2.8 to 11.3) | 46.1 % |
| 0.6 to 1.2 RJ | 10 to 500 d | 201.7 (174.7 to 230.6) | 1.49 % |
| | 50 to 500 d | 100.9 (83.1 to 118.9) | 2.97 % |
| 1.2 to 2.0 RJ | 10 to 500 d | 354.9 (309.9 to 402.7) | 0.84 % |
| | 50 to 500 d | 177.0 (147.9 to 206.9) | 1.69 % |
| 0.6 to 2.0 RJ | 10 to 500 d | 266.7 (242.3 to 292.4) | 1.12 % |
| | 50 to 500 d | 133.2 (117.2 to 149.3) | 2.25 % |

- The last column is the best the search could say. The limits with the two counts of R6 are given with the stars, in the paper.
- **Known planets are not in these numbers.** A star on a known object is never kept, so the limits are for planets that no table listed yet, and are too low as limits on all planets. The known planets of these campaigns have to be counted beside them before the limit is compared with other work.
- The other limits of the method: circular orbits only; the losses at the pixels and in the vetting are not measured (R4), so the true limits are somewhat higher.

### B3. Two additions (2027-01-01, after the results above)
- **Known planets in the range: none to add.** The search of campaigns 21 to 108 has events on 17 stars that the tables of known objects list. Setting the known-object rule aside, the triage keeps one of them, and its period is under 10 d. So no known planet of 10 to 500 d was found and kept, and the counts of R6 need no addition. The warning in B2 is answered for these campaigns; the limits stay limits on what this search could find and keep.
- **With the stars that the repeating rule removed.** The [rule for those stars](p4-repeating-stars.md) brings back 68 % of the made-up planets that the repeating rule took part in removing. `N_eff` with it is given there (B2): 305.5 for 0.6 to 1.2 RJ and 650.2 for 1.2 to 2.0 RJ, each for 10 to 500 d. Both sets are quoted in the paper; the numbers of B2 above stay the ones of the pre-registered measurement.
