# Where injected duos are lost (2026-12-01)

Development analysis on the finished injection jobs only. Every signal is synthetic. Nothing was changed. Fold 1 has not started.

- **Input:** the 1,917 duo injection jobs done at 2026-12-01 (Tmag 10–13.5 so far), read from their search outputs.
- **Table and scripts:** `<data>/campaigns/injection/interim/duo_stages_20261201/` (`duo_stages.parquet`, one row per injection).
- **Coverage definition:** an epoch is "covered" when good cadences fill at least 0.7 of its T14 (the gate's epoch coverage). The masks are the first-pass masks on the injected curve, without the cotrending re-mask.

## Result in one sentence

**The duo injection set does not test the duo search.** 91 % of the injected duos have no data at either epoch. Only 1 of 1,917 has both epochs covered in different seasons, which is what the duo search pairs. The 0.06 is the chance that one epoch lands in data, times the single-event detection rate.

## The denominator

`draw_grid` draws a duo so that exactly two epochs fall in the star's time span (first to last cadence), not in its data. These stars have 1–17 sectors over up to about 2,900 d, so an epoch seldom lands in data. Lone events are placed on a cadence, so they are always covered.

| Epochs covered | Injections | Counted "recovered" |
|---|---|---|
| neither | 1,745 (91.0 %) | 0.003 |
| one | 146 (7.6 %) | 0.548 |
| both | 26 (1.4 %) | 0.769 |

Uncovered epochs: 1,698 injections have both epochs in a gap; in 34 and 9 one epoch is masked, and 15 are partly covered.

For k of 0.1–0.2 at 500–1000 d (n = 993): 931 have neither epoch covered, 62 have one, and of those 62, 79 % are counted recovered. That is the single-event rate, as expected.

## The six stages, for the 26 injections with both epochs covered

| Stage | Passing | Note |
|---|---|---|
| 1. Both events detected (floor 11.2) | 20 | 19 of them also above the single thresholds |
| 2. Pair can form (different seasons) | **0** | all 20 are same-season pairs |
| 3. Depth and duration consistency | not reached | no pair was ever tested |
| 4. Duo threshold | not reached | 20 of 20 would pass on both events |
| 5. True period in the surviving aliases | not reached | no duo TCE exists |
| 6. Counted recovered by the rule | 20 | each by a single TCE |

- **Stage 2 is where every one stops, by construction of the injections.** The 26 both-covered cases have periods of 29–56 d (median 41 d), on stars whose data span one season: the only way both epochs of a two-epoch signal fall in data. The duo search pairs events of different seasons only, so these are two lone events to it.
- One injection (P = 741 d) has both epochs covered in different seasons. Its events were not both detected.
- **A promoted duo TCE matching both injected epochs: 0 of 1,917.**

By product pair (both epochs covered): TESS-SPOC + TESS-SPOC 14 of 14 both detected; QLP + QLP 6 of 11; QLP + TESS-SPOC 0 of 1. None is uncotrended on both epochs.

## Per-event detection at covered epochs

This is the part of stages 1 and 4 the data can measure: the fraction of covered epochs detected and above each threshold.

| Product and status | k | n | Detected | ≥ single threshold | ≥ duo threshold |
|---|---|---|---|---|---|
| TESS-SPOC | 0.1–0.2 | 62 | 1.00 | 1.00 | 1.00 |
| TESS-SPOC | 0.05–0.1 | 19 | 0.95 | 0.95 | 0.95 |
| TESS-SPOC | 0.02–0.05 | 9 | 0.22 | 0.22 | 0.22 |
| QLP cotrended | 0.1–0.2 | 35 | 0.80 | 0.54 | 0.66 |
| QLP cotrended | 0.05–0.1 | 8 | 0.50 | 0.13 | 0.25 |
| QLP cotrended | 0.02–0.05 | 10 | 0.00 | 0.00 | 0.00 |
| QLP uncotrended | 0.1–0.2 | 27 | 0.96 | 0.67 | **0.15** |
| QLP uncotrended | 0.05–0.1 | 17 | 0.18 | 0.00 | 0.00 |
| QLP uncotrended | 0.02–0.05 | 11 | 0.00 | 0.00 | 0.00 |

If the two events of a pair pass independently, the duo threshold alone allows about 1.00 (TESS-SPOC pairs), 0.43 (cotrended QLP pairs, 0.66²) and **0.02 (uncotrended QLP pairs, 0.15²)** at k of 0.1–0.2. The samples are small (27–62 epochs).

**This bears on the fast path for fold 1:** more star-sectors are uncotrended there, and the uncotrended duo threshold (50.6) passes 15 % of deep events.

## The matching rule

`recovered()` counts a duo injection as recovered when any single or duo TCE has an event near either injected epoch. All 106 "recovered" duos were matched by a single TCE:
- 74 by "single, promoted";
- 32 by a QLP single labelled "FAR target not met", which is not promoted;
- 6 with no covered epoch at all: a TCE within half a duration of an epoch that is in a gap or masked.

So the rule counts unpromoted rows, and it does not ask for a duo.

## The same flaw in the periodic injections

Periodic injections are drawn the same way: at least three epochs in the span, not in the data. The fall of periodic recovery with period in the interim map (0.80 at 20–50 d to 0.20 at 500–1000 d) is therefore at least partly the same denominator effect. It has not been broken down yet.

## Proposed fixes (nothing applied)

1. **Draw duos on the data.**
   - Pick two covered cadences in different seasons.
   - Set the period to their separation divided by an integer, within the configured period range and with no other epoch covered.
   - Then all 20 duo injections per star test stages 1–5. Stars with one season get no duo injection, counted.
   - Expected from the table above for k of 0.1–0.2: near 1.0 for TESS-SPOC pairs, about 0.4 for cotrended QLP pairs, about 0.02 for uncotrended QLP pairs, before consistency and alias losses, which are still unmeasured.
2. **Count a duo as recovered only by a promoted duo TCE matching both epochs.** Report apart: "true period in the surviving aliases" and "at least one event found". Match promoted TCE rows only, in every mode.
3. **Report completeness against covered epochs.**
   - Periodic: by the number of covered epochs (at least 2 or 3).
   - Injections with no covered epoch leave the denominator and are counted.
4. **Cost.**
   - The duo jobs must be rerun: 20 per star, about 5,300 jobs, at seconds each. That is a few hours.
   - Periodic and single jobs stand; only their report changes.
   - This changes `[injection]` in `configs/validation.toml`, hence the search hash. It needs your decision on how to keep the finished jobs: a rule in `run_overrides.toml`, or a rerun.
5. **Separate question:** whether the uncotrended duo threshold of 50.6 leaves the fast path with a usable duo search. The gate's duo containment test will show it on real objects.
