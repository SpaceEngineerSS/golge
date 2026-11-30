# Injection-recovery: interim completeness and run time (2026-12-01)

**Partial, injection not complete.** Every signal here is synthetic (labelled injections). Nothing here is a gate statistic.

- Written 2026-11-30T23:32Z by `golge injection-interim` (commit `a4b58e4`), beside the running `injection-run`.
- Tables: `<data>/campaigns/injection/interim/20261130T233239Z/`.
- Figure: `<data>/previews/6_tamlik_kismi.png`, with its Turkish caption in `captions.json`.

## Coverage of this interim map

- 3,927 of 11,660 jobs done; 90 of 265 stars have done jobs; 5,892 injections.
- **Only the two brightest Tmag bins are in it** (10–12 and 12–13.5). The jobs run star by star in selection order, so the three fainter bins (13.5–16) have not run yet. The final fractions will be lower than these.
- Dropped stars: 26 without limb darkening, and 1 for run time (TIC 35911383, operator decision 2026-12-01).

## Recovered fractions so far (95 % Clopper-Pearson)

| Mode | n | Recovered | Fraction | Interval |
|---|---|---|---|---|
| periodic | 1,791 | 680 | 0.380 | 0.357–0.403 |
| single | 2,321 | 1,020 | 0.439 | 0.419–0.460 |
| duo | 1,780 | 103 | 0.058 | 0.047–0.070 |

By Tmag bin:

| Mode | Tmag 10–12 | Tmag 12–13.5 |
|---|---|---|
| periodic | 0.488 (n = 1,080) | 0.215 (n = 711) |
| single | 0.581 (n = 1,382) | 0.231 (n = 939) |
| duo | 0.080 (n = 1,080) | 0.024 (n = 700) |

What the period × radius-ratio map shows:
- **Radius ratio dominates.** Below k = 0.05 almost nothing is recovered in any mode (0–6 %). For k of 0.1–0.2, singles are recovered at 61–69 % at every period.
- **Periodic recovery falls with period**, from 0.80 at 20–50 d to 0.20 at 500–1000 d for k of 0.1–0.2. Fewer epochs fall in the data.
- **Duo recovery is low, and this needs explaining before the gate report is read.**
  - 1,662 of the 1,780 duo injections have periods of 500–1000 d, because a duo is drawn to have exactly two epochs in the data. There, 2–6 % are recovered even at k of 0.1–0.2.
  - The same depths as lone events are recovered at 61–69 %.
  - So the loss is not in detecting the events. It is in the duo step: pairing, the consistency test, alias pruning or promotion. Which one has not been measured.
  - This is raised as an open question; nothing is changed.

## Run time per star against sector count

From the job manifests (seconds per done job). The gate rows are the observed searches of the 394 fold 0 stars: run times only, no result.

Observed search, injection stars (292 stars, FFI-only, at most 17 sectors):

| Sectors | Stars | Median s | Largest s |
|---|---|---|---|
| 1–2 | 124 | 0.5 | 1.1 |
| 3–4 | 70 | 1.4 | 4.7 |
| 5–8 | 78 | 3.5 | 8,760 |
| 9–16 | 19 | 5.9 | 12.9 |
| 17–32 | 1 | 11.9 | 11.9 |

Observed search, gate fold 0 stars (394 stars):

| Sectors | Stars | Median s | 90 % s | Largest s |
|---|---|---|---|---|
| 1–2 | 17 | 1.1 | 2.8 | 3.6 |
| 3–4 | 30 | 2.2 | 4.0 | 5.2 |
| 5–8 | 134 | 4.6 | 6.8 | 434 |
| 9–16 | 173 | 7.3 | 12.5 | 449 |
| 17–32 | 7 | 22.9 | 44.9 | 74 |
| 33–43 | 33 | 107 | 142 | 21,928 |

Findings:
- **The typical run time grows slowly with sector count:** about 1 s for 1–2 sectors, about 107 s for 33–43 sectors (CVZ).
  - At that median, 10,000 CVZ stars are about 12 days on one worker and 3 days on four.
- **The problem is a heavy tail, not the sector count.**
  - TIC 35911383 has **7 sectors** and took 8,760 s; other 7-sector stars take about 5 s.
  - TIC 177033137 (43 sectors) took 21,928 s, partly on the alias code before `5b84e5e`.
  - Several stars with 6–16 sectors took 230–450 s.
- **Correction.** I described TIC 35911383 as a many-sector star in the journal, in `open-questions.md` and in the ADR (2026-11-23 and 2026-12-01). It has 7 sectors. Its time goes to duo alias enumeration, so the driver is probably the number of single events and event pairs, and the baseline between them. That has not been measured.
- **For the campaign plan.** A CVZ sweep is feasible at the median, but a few stars like these two would each hold a worker for hours. Before the first campaign, one of two things is needed:
  - measure what drives the tail (events per star, pairs, aliases per pair) and bound or speed up the alias step, with output-identical tests;
  - or use a per-star time limit that counts and reports the stars it stops.
