# The stars that only the repeating rule removed

**Label: exploratory, validation incomplete.** Approved by the author on 2026-12-31 (23:29, Istanbul). Part A is written before any of these stars was read by the rule or by eye for it. Part B will hold the results. No star is named here; the stars are reported with the paper.

**What was known when this was written:** the [planet recovery](p4-planet-recovery.md): the repeating rule is set on 493 of the 612 made-up planets that the search finds and the triage removes, and 406 of the 493 have a TCE on which it is the only rule set. In campaigns 21 to 108, 73 stars without a known object have such a TCE (counted, not looked at). The joint shape test T3J had passed its second test ([J6b](p4-joint-fit.md)). A2 of pre-registration 2 was meant for these stars and catches few of them, for the reasons in its Part B (B2); this rule does not change it.

## Part A. The rule

### P1. Which stars
A star of campaigns 21 to 108 on no known object, with at least one promoted TCE on which "repeating events" is the only triage rule set (a **clean** TCE). Its other TCEs are not used.

### P2. The period
- J2 of the joint-fit rule, unchanged. The first event is that of the clean single TCE with the highest SNR; without a single, the two events of the best clean duo; without a duo, the first epoch of the best clean periodic TCE. T14 is that TCE's duration.
- **Unexplained dips:** when an event of a clean single or duo TCE lies more than one T14 from every epoch of the accepted period, the star stops here. It may be a binary on an eccentric orbit, whose second eclipse is not at half a period.

### P3. Signs of a binary
J4, unchanged: odd and even dips that differ, or a dip at half a period, stop the star.

### P4. The fit
J3 and J5 (T3J), unchanged. Only PASS goes on. J6b tested T3J for periods of 10 to 60 d. **A star with a period under 10 d is listed with its numbers and goes no further here**, whatever its fit.

### P5. What a PASS leads to
The figures and pixels are looked at as for every survivor, then the vetting: T1 on every dip of the fit, T6 and T7, unchanged. A star that passes all is a **"candidate (repeating, joint fit)"**, named so everywhere. Its number is counted with the candidates in the limits of the planet recovery, and those that stay open with the inconclusive ones.

### P6. What the rule brings back, measured on made-up planets
- The 493 made-up planets of the recovery that the repeating rule took part in removing are searched again (the same planets) and go through P1 to P3. The share that passes, and the share with the right period (no dip off by more than half a T14), are reported.
- 60 of those that pass, drawn with seed 20270104, are fitted (P4). Reported: the share that PASSes.
- `N_eff` of the recovery is given again with these planets as kept, weighted by the PASS share of the 60.
- There is no pass or fail for the rule itself: it can only bring stars back to the vetting, and how T3J treats stellar companions was tested before. The real stars are not held back for this measurement, and nothing of P1 to P5 is changed by it.

## Part B. The results (2026-12-31, 23:50 UTC)

Code `dfaa702`, Colab; `previews/repeating_stars/result.json`, sha256 `b8f22839617ab6e3…`.

### B1. The real stars

| | Stars |
|---|---|
| Read (P1) | 73 |
| Stopped: no period fits (P2) | 36 |
| Stopped: unexplained dips (P2) | 12 |
| Stopped: a dip at half a period (P3) | 8 |
| **Passed P1 to P3** | **17** |
| T3J FAIL | 3 |
| T3J INCONCLUSIVE | 11 (7 grazing or V-shaped, 4 without stellar parameters) |
| **T3J PASS** | **3** |

- Four of the 17 have a period under 10 d; none of them is among the three that passed T3J.
- The three that passed T3J go to the pixels and the vetting (P5); the result is added in B3.

### B2. What the rule brings back, on made-up planets (P6)
- All 493 planets were searched again. **336 pass P1 to P3 (68.2 %)**, 310 of them with the right period (62.9 % of the 493). The others: no clean TCE 89, no period 59, unexplained dips 7, a dip at half a period 2.
- Of the 60 drawn for the fit, **42 PASS (70 %)**, none FAILs, 18 are INCONCLUSIVE: 9 without the stellar parameters the fit needs, 6 with fewer than three dips with flux on both sides, 3 grazing.
- In all 45 that could be fitted the 95 % interval holds the true radius.

| Radius | Period | `N_eff` before | with this rule | Upper limit if no star is counted |
|---|---|---|---|---|
| 0.3 to 0.6 RJ | 10 to 500 d | 17.5 | 26.5 | 11.3 % |
| | 50 to 500 d | 6.5 | 7.1 | 42.2 % |
| 0.6 to 1.2 RJ | 10 to 500 d | 201.7 | 305.5 | 0.98 % |
| | 50 to 500 d | 100.9 | 104.7 | 2.86 % |
| 1.2 to 2.0 RJ | 10 to 500 d | 354.9 | 650.2 | 0.46 % |
| | 50 to 500 d | 177.0 | 183.7 | 1.63 % |
| 0.6 to 2.0 RJ | 10 to 500 d | 266.7 | 451.7 | 0.66 % |
| | 50 to 500 d | 133.2 | 138.2 | 2.17 % |

- The gain is at periods under 50 d, where a star shows three or more transits; above 50 d it is under 10 %.
- **Limits of this measurement.** The PASS share comes from 60 fits, so it is known to about 12 percentage points either way, and it is used as one number for every radius and period. T3J was tested for 10 to 60 d only. The losses at the pixels and in T1, T6 and T7 are not measured, as in the recovery.

### B3. The three stars that passed T3J, in the vetting (P5)
Vetting code `c2773c5`, 2027-01-01. All three have their verdict.

- **One is "not a candidate (binary)"** (T7): Gaia has a spectroscopic orbit with the period found here and a conjunction at the dip. T3 FAILs as well, but on other dips than those of the joint fit.
  - **This shows a gap in P2, found afterwards.** The star has a second set of dips with the same period, about 6 % deep, at phase 0.13: the two eclipses of a binary on an eccentric orbit. The joint fit had taken the shallow set (0.8 %). P2 stops a star for dips off its period, but it reads clean TCEs only, and the deep dips carry other triage rules. J4 looks for a second eclipse at half a period only.
  - The rule is not changed after its results. What it lacks (every dip of the star, at every phase) was looked at by hand for the candidates and open stars of campaigns 21 to 108: in those with a known period no set of dips at another phase reaches 4 sigma, and no other star shows a second eclipse of this kind. A later version of the rule should include this check.
- **One is "not a candidate"** (T3, T4). The same gap: besides the dips of the joint fit (3 %) it has eclipses of 32 % with the same period, at phase 0.53, just outside the window that J4 looks at. The light is lost 13 to 16 arcsec from the star, where a brighter neighbour stands.
- **One stays "TCE, vetting inconclusive"** (T1). Its difference image is below the significance that T1 asks for, although the dip is 3.7 % deep. A look by hand at the same images, not part of the rules, shows about 3.5 % of the light lost on the star's own pixels and a much larger scatter from a bright source at the edge of the image. The verdict is not changed by this. Its radius is 2.06 RJ (95 %: 1.80 to 2.32), so a very small star is as possible as a planet, and it lies just outside the radius bins of B2.
- **No star becomes "candidate (repeating, joint fit)".** Two of the three stars that T3J passed are eclipsing binaries whose deeper eclipse the rule did not see. T3J judges the shape of one set of dips; it does not replace a look at every dip of the star.
