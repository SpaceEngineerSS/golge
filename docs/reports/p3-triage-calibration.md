# Calibration of three triage columns on the readings of campaigns 1 and 2 (2026-12-06)

**Label: exploratory, validation incomplete.** Report columns only: the search, its masks and its thresholds are as campaigns 1 and 2 ran. The levels are in `configs/exploratory.toml [triage]`. The calibration set is small and hand-read: 32 promoted TCEs of two fields, read from figures on 2026-12-02 (the ten of each first-look report and the twelve confirmed TCEs of campaign 2). It is not an injection test; a level that separates these readings is not shown to separate anything else.

## The readings

Classes as written in the reports: *astrophysical* (eclipsing binaries, and the dips of TIC 166832381 and TIC 63015614), *edge or gap systematic* (a ramp at a sector start, end or orbit gap, or an event placed in a gap), *other systematic* (the background artefact of TIC 168702787; the common dip of Sector 71), *broken light curve*, *no event*, *unclear*.

| Campaign | TIC | Kind | SNR | Reading | Edge distance (d) | Duration (d) | Distance minus half duration (d) | Bad cadence share | Other stars at the same time | Expected | Ratio | Same-time flag |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 168657955 | duo | 121.1 | astrophysical | 0.91 | 0.14 | 0.84 | 0.000 | 5 | 5.9 | 0.85 | no |
| 1 | 166834851 | duo | 144.9 | astrophysical | 1.13 | 0.07 | 1.10 | 0.000 | 8 | 5.8 | 1.39 | no |
| 1 | 166832381 | single | 98.2 | astrophysical | 3.17 | 0.25 | 3.04 | 0.000 | 9 | 6.9 | 1.31 | no |
| 1 | 44745328 | duo | 152.0 | astrophysical | 4.45 | 0.09 | 4.40 | 0.000 | 4 | 5.9 | 0.68 | no |
| 2 | 67289642 | duo | 162.5 | astrophysical | 0.59 | 0.10 | 0.54 | 0.000 | 61 | 34.8 | 1.75 | no |
| 2 | 408813171 | duo | 158.1 | astrophysical | 0.77 | 0.10 | 0.72 | 0.000 | 35 | 56.3 | 0.62 | no |
| 2 | 63015614 | single | 16.9 | astrophysical | 0.97 | 0.20 | 0.88 | 0.000 | 23 | 11.0 | 2.09 | no |
| 2 | 69294405 | duo | 47.5 | astrophysical | 1.40 | 0.18 | 1.31 | 0.000 | 6 | 33.3 | 0.18 | no |
| 2 | 67347207 | duo | 87.1 | astrophysical | 2.31 | 0.18 | 2.22 | 0.000 | 9 | 10.9 | 0.82 | no |
| 2 | 386881917 | single | 768.8 | astrophysical | 3.33 | 0.61 | 3.03 | 0.000 | 1 | 3.7 | 0.27 | no |
| 2 | 386838610 | single | 13.7 | astrophysical | 3.34 | 0.08 | 3.30 | 0.000 | 11 | 33.3 | 0.33 | no |
| 2 | 386881917 | single | 586.8 | astrophysical | 4.10 | 0.10 | 4.05 | 0.000 | 3 | 12.9 | 0.23 | no |
| 2 | 386881917 | single | 26.2 | astrophysical | 4.16 | 0.08 | 4.12 | 0.000 | 3 | 12.9 | 0.23 | no |
| 2 | 386838610 | single | 11.6 | astrophysical | 4.62 | 0.07 | 4.59 | 0.000 | 14 | 13.9 | 1.01 | no |
| 1 | 44795945 | periodic | 19.5 | edge or gap systematic | 0.00 | 0.27 | -0.14 | 0.000 | 0 | 6.0 | 0.00 | no |
| 1 | 168697223 | single | 199.9 | edge or gap systematic | 0.01 | 0.05 | -0.01 | 0.000 | 21 | 6.8 | 3.11 | yes |
| 1 | 89254733 | single | 45.5 | edge or gap systematic | 0.08 | 0.13 | 0.02 | 0.000 | 22 | 6.8 | 3.22 | yes |
| 1 | 168788915 | single | 29.2 | edge or gap systematic | 0.10 | 0.16 | 0.02 | 0.000 | 14 | 0.7 | 21.41 | yes |
| 2 | 82457557 | duo | 73.4 | edge or gap systematic | 0.00 | 0.20 | -0.10 | 0.000 | 399 | 33.3 | 11.97 | yes |
| 2 | 446007446 | duo | 65.9 | edge or gap systematic | 0.00 | 0.16 | -0.08 | 0.000 | 415 | 36.7 | 11.32 | yes |
| 2 | 293364007 | duo | 80.2 | edge or gap systematic | 0.00 | 0.13 | -0.06 | 0.000 | 383 | 56.2 | 6.81 | yes |
| 2 | 386881789 | duo | 54.0 | edge or gap systematic | 0.00 | 0.05 | -0.03 | 0.000 | 411 | 33.3 | 12.36 | yes |
| 2 | 63169335 | single | 24.2 | edge or gap systematic | 0.07 | 0.16 | -0.01 | 0.000 | 55 | 20.1 | 2.74 | yes |
| 2 | 293276238 | single | 16.1 | edge or gap systematic | 0.51 | 0.31 | 0.35 | 0.000 | 8 | 20.1 | 0.40 | no |
| 1 | 168702787 | single | 40.6 | other systematic | 5.39 | 0.25 | 5.26 | 0.000 | 5 | 6.0 | 0.84 | no |
| 2 | 408813027 | single | 11.9 | other systematic | 3.48 | 1.48 | 2.74 | 0.000 | 110 | 56.3 | 1.95 | no |
| 2 | 293277688 | single | 11.6 | other systematic | 3.61 | 1.18 | 3.02 | 0.000 | 204 | 56.3 | 3.62 | yes |
| 2 | 63082131 | single | 13.1 | other systematic | 3.71 | 0.61 | 3.41 | 0.000 | 217 | 56.3 | 3.85 | yes |
| 2 | 358115075 | duo | 64.0 | broken light curve | 0.06 | 0.13 | -0.01 | 0.120 | 7 | 13.7 | 0.51 | no |
| 2 | 54233891 | duo | 69.1 | broken light curve | 0.07 | 0.14 | -0.00 | 0.481 | 2 | 7.1 | 0.28 | no |
| 2 | 67394221 | periodic | 0.4 | no event | 0.46 | 0.34 | 0.29 | 0.000 | 137 | 14.0 | 9.79 | yes |
| 1 | 89255435 | duo | 20.4 | unclear | 3.24 | 0.08 | 3.19 | 0.000 | 5 | 6.8 | 0.74 | no |

## Edge

- The rule: the event's centre lies within `edge_days` plus half its duration of a sector start, a sector end or a gap. The column to calibrate is the distance minus half the duration.
- The 10 edge or gap systematics lie at -0.14 to 0.35 d; the 14 astrophysical events at 0.54 d and more.
- **`edge_days = 0.45`**, midway between 0.35 and 0.54: it sets the rule on 10 of the 10 systematics and on 0 of the 14 astrophysical events. The first value, 1.0 d, set it on 4 of the 14 astrophysical events.
- What this does not show: how many real events closer than 0.45 d to an edge the rule removes. No reading is in that range, and the injections were not used.

## Bad flux

- The rule: of the unflagged cadences of the event's segment, the share whose flux is not a number or at or below 0.1 is `max_fraction` or more.
- Measured on every segment of the two campaigns: 14581 QLP segments, of which 14322 have no such cadence, 45 have less than 2 %, 40 have 2 % to 99 %, and 174 are entirely not-a-number (no event can be found in those). 5573 TESS-SPOC segments: the largest share is 0.0001.
- 29 QLP segments of Sector 5 (campaign 1) share the same 15 not-a-number cadences of 852 (1.8 %): a common gap, not a broken light curve.
- The two light curves read as broken: TIC 358115075 has 2.9 %, 3.3 %, 4.0 % and 12.0 % in its four sectors; TIC 54233891 has 36 % to 48 % in four of five.
- **`max_fraction = 0.02`**: above the common gap, below the smallest share of a segment read as broken.
- The first form of the rule (the smallest flux at or below 0.1, whatever the number of such cadences) stays as the column `min_flux`; it is no longer a rule.

## Same time on other stars

- The count: the other stars of the same CCD-sector with a single-event detection (`search/observed/tic*_events.parquet`, promoted or not) within 0.25 d of the event. The expected number: what the same detections would give if they lay uniformly over the sector. A TCE with two events takes the one with the larger ratio.
- The case that motivated the rule, Sector 71, camera 4, CCD 3 of campaign 2: 909 stars have a detection in that CCD-sector; the median 0.2 d bin holds 4 of them; BTJD 3252.8 to 3253.2 holds about 280. The largest pile-ups of that CCD-sector are at BTJD 3246.8-3247.0 (about 380 stars, after the gap between the orbits) and 3259.4-3259.6 (about 270, the end of the sector).
- In the table the astrophysical events have ratios up to 2.09; the systematics above that have 2.74 and more (10 of 14).
- **`min_ratio = 2.4`, `min_other_stars = 5`**: the rule is set on 10 of the 14 events read as systematics and on 0 of the 14 astrophysical events.
- Not set, and why: TIC 408813027 (ratio 1.95: its time, BTJD 3252.73, lies 0.26 d before the centre of the pile-up, with a fitted duration of 35 h); TIC 293276238 (0.40: an orbit-end ramp that few other stars show at that time); TIC 44795945 (0: the event lies in a gap, where no star has a detection); TIC 168702787 (0.84: a background artefact of that star alone, as expected). The periodic TCE read as no event (TIC 67394221) is flagged at 9.79.
- The margin is thin (one astrophysical event at 2.09, one systematic at 2.74), and the expected number assumes detections uniform in time, which the ramps at the orbit starts violate. The level is a first calibration.
