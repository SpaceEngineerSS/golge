# What the Gaia velocities say about a companion's mass

**Label: exploratory, validation incomplete.** Approved by the author on 2027-01-01 (00:41, Istanbul). Part A is written before the calculation below was run on any star. Part B will hold the results. No star is named here; the stars are reported with the paper.

**What was known when this was written:** a first look had been taken at the epoch velocities of the candidates, of the stars left "vetting inconclusive", and of a few repeating stars, with a circular orbit and the period and transit time fixed. Its results were known: some stars showed no motion and one showed the motion of a small star. **So this check is post hoc for those stars.** It is written down so that it treats every star alike, allows for eccentric orbits, and is tested on made-up companions first.

## Part A. The rule

### V1. Data
- Gaia DR4 epoch radial velocities (`EPOCH_PARAMETERS_RVS_SINGLE`) of the star's DR4 source, as T7 matches it. At least 8 epochs, otherwise the check says nothing.
- An epoch further from the median than the larger of 30 km/s and 5 x 1.4826 x MAD is left out and counted: at faint magnitudes some epochs are off by hundreds of km/s.

### V2. The model
- One Keplerian orbit whose transit falls at the time measured by TESS. Mass of the companion uniform from 0 to 400 MJ; eccentricity from the Beta distribution of Kipping (2013), argument of periastron uniform; orbit seen edge-on; stellar mass from the TIC with its error (10 % when it has none). The mean velocity is free. An extra scatter, log-uniform from 0.05 to 20 km/s, is added to the errors: they are too small for some stars.
- **Known period** (a star whose dips share one): that period. **Unknown period**: 40 periods, log-spaced from 10 to 1,000 d, each on its own.

### V3. What it can say
- **Not a star:** the 99.7 % upper limit of the mass is under 80 MJ. **Mass of a planet:** the 95 % upper limit is under 13 MJ as well.
- **A star:** the 0.3 % lower limit is over 80 MJ, and the orbit fits better than a constant velocity by a factor of at least 1,000 in the evidence. The star is then "not a candidate (velocities)".
- **Anything else: open.**
- With an unknown period: the longest period up to which "not a star" holds without a break. A star is never removed on an unknown period.
- Only "a star" changes a verdict. "Not a star" makes no candidate: it is reported beside the verdict, which stays what T1 to T7 made it.
- It speaks of the star whose velocity Gaia measured. A dip on a fainter star in the same pixels is T1's matter.

### V4. The test before it is used
300 made-up systems: the times, errors and scatter of the real epochs of stars that show no motion (their own velocities about the mean, in random order), plus the motion of a companion on an orbit drawn as in V2, with a period of 10 to 60 d. 150 have a mass of 0.5 to 13 MJ, 150 of 80 to 400 MJ. Seed 20270105. The check is used only if all hold:
- the 95 % upper limit is above the true mass in at least 90 % of the 300;
- at most 3 of the 150 planets are called "a star";
- at most 3 of the 150 stars are called "not a star".

If one fails, the check is not used, and the first look is reported as what it is.
