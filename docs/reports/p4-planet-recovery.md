# How many planets the search of campaigns 21 to 108 would find

**Label: exploratory, validation incomplete; synthetic (made-up planets).** Approved by the author on 2026-12-31 (21:37, Istanbul). Part A is written before any made-up planet was put into a star of these campaigns. Part B will hold the results.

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
