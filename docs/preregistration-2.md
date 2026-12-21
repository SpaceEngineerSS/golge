# Pre-registration 2: the survey's second stage

**Label: exploratory, validation incomplete.** Approved by the author on 2026-12-20. This document turns the lessons of the first stage ([lessons.md](lessons.md)) into rules for the campaigns from 21 on. It changes nothing already run: campaigns 1 to 20, their triage and their vetting keep the rules they were judged by, and the published paper (Zenodo 10.5281/zenodo.25448886) stands as it is.

The file has two parts. **Part A is the pre-registration**: every rule and every value below is fixed when this file is committed, before any data of campaign 21 on, or of gate fold 2, are read. **Part B will hold the measurements** of each rule's cost on injected transits and on known planets, made on development data only (campaigns 1 and 2, the injection campaign, gate fold 1). A rule is adopted, or replaced by its pre-written fallback, by the acceptance level written here; Part B records which, and Part A is not edited afterwards.

## Part A. Pre-registration (2026-12-20, written before any data it judges are read)

### A0. What was known when this was written

- The 20 campaigns of stage 1, their survivors, vettings and the five lessons in [lessons.md](lessons.md).
- The triage's cost on 2,597 recovered and promoted injected events of campaigns 1 and 2 ([triage recovery](reports/p3-triage-recovery.md)): the edge rule set on 16.1 %, alone on 6.2 %; the repeating rule on 4.4 %. Those injections hold one or two events per star, so the repeating rule's cost on a planet with three transits was never measured.
- The gate's fold-1 post-mortem ([post-mortem](reports/p3-gate-fold1-postmortem.md)). Gate fold 2 is sealed: never drawn on, searched or read.
- Gaia DR4 (published 2026-12) and its tables as `paper/scripts/dr4_extra.py` reads them; Katz et al. (2023) for radial-velocity variability.

### A1. Edge rule, version 2 (triage)

**Why.** TIC 284992028's event lies 0.035 d after a 0.21-d gap inside an orbit; the rule ends a stretch only at gaps over `gap_days` = 0.5 d, so it measured the event 4.4 d from an edge.

**Rule.** A stretch of data also ends at any **short gap**: a step between consecutive quality-0 cadences of the searched product longer than `short_gap_days` = **0.1 d** (4.8 TESS-SPOC 30-min cadences; 43 cadences at 200 s). An event whose distance to the nearest stretch edge, of either kind, is less than `edge_days` + 0.5 × its duration (unchanged: 0.45 d) is set, as now. The column records which kind of edge set it.

**Fallback, if A1 fails its acceptance level (A8).** Short gaps get their own, smaller margin: an event is set when its in-transit window (mid-time ± 0.5 × duration) reaches within `short_gap_margin_days` = **0.1 d** of a short gap. The orbit-edge part is unchanged.

### A2. Repeating rule, version 2 (triage)

**Why.** TIC 207363637 (CTOI 207363637.01) has three events of 8.0 to 8.3 ppt whose separations give one period, 69.509 d; the rule, which removes a star with more than two distinct events, would have removed it.

**Rule.** For a star with three or more distinct events (as now: further apart than the longest duration of its promoted TCEs) and no periodic TCE, the events are **consistent** when all of these hold:

1. **Depths agree:** every event's depth lies within 3 σ of the weighted mean depth, and the largest depth is at most 1.5 times the smallest.
2. **Durations agree:** the longest duration is at most 1.5 times the shortest.
3. **One period:** with s_min the shortest separation, there is an integer m from 1 to **30** such that P = s_min / m puts every event within max(0.5 × median duration, 3 σ_t0) of an epoch t0 + nP. The largest such P is taken.
4. **No missed epoch:** no epoch of that ephemeris falls in data of the searched product with at least **0.7** of its expected in-transit cadences (the gate's `epoch_min_coverage`) without one of the star's events.

A consistent star becomes a **repeating candidate**: a class of its own, kept from removal and passed to the vetting with its derived period. A star whose repeats fail any condition is set as now (variability). A periodic TCE still sets the rule, as now.

**Fallback.** None needed for adoption: the rule only keeps stars the old rule removed. Its acceptance (A8) decides whether the class goes to vetting automatically (rule as written) or is reported in a list for reading (fallback).

### A3. Known objects (triage)

**Why.** 76 TCEs on four CTOI stars were set aside before the rules and appear in no list; one, TIC 207363637, is inside the limit's range.

**Rule.** A TCE matching a known object (the five tables of `golge.catalog.known`, as matched now: ExoFOP by TIC, the others by TIC or within 42 arcsec) is no longer set aside before the rules. It passes through every rule like any other TCE, and every campaign writes `triage/known_tces.csv`: each known-object TCE with its match (table, name, by TIC or by position, separation), the catalogue's period and radius where given, and every rule column. Survivors that match a known object are listed separately from new survivors and are not vetted as new candidates. In the rate limit, a known object that survives the rules and lies in the limit's range counts as a detection.

No fallback; no acceptance level (A3 changes what is reported, not what is found).

### A4. T3, version 2 (vetting)

**Why.** TIC 284992028's fit had no flux before ingress and passed on the 2.5th percentile of an unconstrained radius.

**Rule.** T3's fit window stays ± 4 × the TCE's duration d. Two conditions are added before a PASS:

1. **Coverage on both sides:** the window holds at least **10** quality-0 cadences, and at least **25 %** of its expected cadences, in each of [t0 − 4d, t0 − d] and [t0 + d, t0 + 4d]. Otherwise T3 is INCONCLUSIVE (no fit is judged).
2. **A constrained radius:** PASS needs, besides the 2.5th percentile below 2 R_Jup (unchanged), a 95 % interval no wider than a factor **3**: radius(97.5 %) / radius(2.5 %) ≤ 3. A wider posterior gives INCONCLUSIVE.

FAIL is unchanged (2.5th percentile above 2 R_Jup), as are the grazing and V-shape conditions for INCONCLUSIVE.

**Fallback, if the width condition fails its acceptance level (A8):** the factor is **4**.

### A5. T7: binarity from Gaia (vetting, new)

**Why.** For both stars that stage 1 left open, Gaia showed a stellar companion (TIC 28245562, DR4 SB1 of 95.0 d; TIC 284992028, DR4 SB1 of 3.219 d), but no rule could say so.

**Data.** For the target's Gaia DR3 source and its DR4 match (DR4's `dr3_neighbourhood`, nearest probable match): DR3 and DR4 `gaia_source` (RUWE, radial-velocity statistics), DR3 and DR4 non-single-star tables (two-body orbits, accelerations, DR4 `nss_masses`), read from the archive snapshot of A6.

**Verdicts.**

- **FAIL:** a DR3 or DR4 two-body orbit (any solution type) with a minimum companion mass above **0.08 M_sun** (from its mass function, or its astrometric mass, and the TIC mass), whose primary or secondary conjunction, propagated to the event, is consistent with it. Consistent means that the event lies within **2 σ** of the nearest predicted conjunction, σ from 20,000 draws of the elements from their published errors (as `paper/scripts/occultation.py` does), and that σ is below a quarter of the period. An SB2 orbit, or a DR4 eclipsing-binary entry on the target, also fails.
- **INCONCLUSIVE:**
  - a two-body orbit whose conjunctions are inconsistent with the event, or whose σ exceeds a quarter of the period;
  - an orbit whose minimum mass is below 0.08 M_sun;
  - an astrometric acceleration solution;
  - radial-velocity variability by Katz et al. (2023): at least 10 transits, `rv_chisq_pvalue` ≤ 0.01 and `rv_renormalised_gof` > 4;
  - RUWE above 1.4.
- **PASS:** none of the above. A star without radial-velocity statistics passes on astrometry alone, and the verdict records "astrometry only".

**Verdict logic.** A candidate needs T7 PASS, added to the stage-1 condition (T1, T3 and T6 pass, T2 passes or is inconclusive). T7 FAIL makes the verdict "not a candidate (binary)"; T7 INCONCLUSIVE makes it at best "TCE, vetting inconclusive".

**Fallback, if A5 fails its acceptance level (A8):** the RUWE condition is dropped (RUWE is then recorded, not judged).

### A6. T6, version 2: catalogue snapshots and fail-closed (vetting)

**Why.** TIC 284992028's verdict changed between two runs only because SIMBAD answered the second time.

**Rule.** Before a vetting run, one step queries every catalogue T6 and T7 use (VSX through VizieR, Gaia DR3 `vari_summary`, SIMBAD, the TESS eclipsing-binary table, and the Gaia DR3 and DR4 tables of A5) for every star of the run, within `catalogue_arcsec` = 42 arcsec. It writes one snapshot file per catalogue with the query, the retrieval time (UTC) and a sha256, and records them in the run's manifest. T6 and T7 judge against the snapshot only, never a live service.

A service that does not answer gets the existing retries (3 attempts, 15 s apart), then **one further round after 1 h**. If it still does not answer, the snapshot is marked incomplete for it, and every star of the run gets **T6 = NOT RUN**: the verdict is withheld, not decided by the other tests, until a later snapshot is complete (**fail-closed**). A complete snapshot is never refreshed during a run.

No fallback; no acceptance level.

### A7. A second limit bin: radius ratio 0.05 to 0.1 (rate limit, optional)

**Rule.** The rate limit (`paper/scripts/rate_limit.py`) is also computed for radius ratios in (0.05, 0.1], with the same definitions:
- periods log-uniform over 50 to 500 d;
- at most two transits in the data;
- TESS-SPOC sectors for singles;
- 95 % Poisson upper limits.

Its recovery and keep rate are measured on the injected events of that bin, not taken from the (0.1, 0.2] bin. It is reported beside the main limit, never instead of it.

### A8. Measuring each rule's cost before adoption

All measurements use development data only: campaigns 1 and 2, the injection campaign (`campaigns/injection`), the 2,597 measured events of the triage recovery (`triage_recovery/events.parquet`), and gate fold 1. None reads campaign 21 on or fold 2. Each is run by a script committed with this file; its output goes to Part B.

| Rule | How its cost is measured | Acceptance level (fixed now) |
|---|---|---|
| A1 edge v2 | On the 2,597 events: the share newly set by short gaps, alone among the rules, among the 1,873 planet-sized events | Adopt if that share is ≤ 5 % with the 95 % upper bound ≤ 7 %; else adopt the fallback and report both |
| A2 repeating v2 | A new injection: three transits per star (periods drawn so that exactly three epochs fall in the data, radius ratios as the injection grid) into 400 stars of campaigns 1 and 2, measured as the triage recovery measures (the star's own TCEs plus the injected ones) | Kept as a vetted class if at least 80 % of recovered three-transit planets of at most 2 R_Jup are classed consistent; else the fallback |
| A3 known objects | No cost: reporting only | None |
| A4 T3 v2 | T3 fits (the vetting's own code and settings) on 150 recovered, planet-sized injected single events drawn at random (seed 20261220) from the 2,597 | Adopt the width factor 3 if at most 20 % of these become INCONCLUSIVE by the width condition alone; else factor 4, and report both. Coverage condition: reported, always adopted |
| A5 T7 | On the host stars of the confirmed planets of gate fold 1: the share T7 sets FAIL, and the share it sets INCONCLUSIVE | Adopt if FAIL ≤ 2 % and INCONCLUSIVE ≤ 25 %; else the fallback (no RUWE), and report both |
| A6 T6 v2 | No cost; tested by a run with one service blocked, which must give NOT RUN | Must pass before adoption |
| A7 second bin | Reported | None |

The development checks are reported, but they are not the reason for adoption: A1 sets TIC 284992028's event, and A2 classes TIC 207363637 as consistent or says which condition it fails.

### A9. What this cannot show

- The costs are measured on campaigns 1 and 2, whose sectors have fewer short gaps than the later ones. The edge rule's cost in later campaigns is assumed, not measured.
- A2 can keep an eclipsing binary that shows only its primary eclipses at a consistent depth; A5 and the vetting must remove it.
- A5's minimum-mass limit uses sin i = 1; for an eclipsing orbit this is close to the true mass, but for a non-eclipsing companion that is not the body that dims the star it is a lower bound.

### A10. Where the values live

Every value above is in `configs/exploratory.toml`, in sections `[prereg2.edge]`, `[prereg2.repeating]`, `[prereg2.known]`, `[prereg2.t3]`, `[prereg2.binarity]` and `[prereg2.catalogues]`, committed with this file. They are kept apart from the stage-1 sections, which stay as they were for campaigns 1 to 20. The commit's row goes into [preregistrations.md](preregistrations.md).

## Part B. Measurements

**Measured 2026-12-20 to 2026-12-21.** Label: exploratory, validation incomplete; development data only. Script: `scripts/p4_prereg2_costs.py` (commands `a1`, `a2-plan`, `a2-run`, `a2-measure`, `a4`, `a5`, `a7`); rule code `golge.campaign.prereg2`; outputs in `<data>/prereg2_costs/`. **The scripts were not committed with Part A**, as A8 said they would be: they were written after Part A's commit (`c622efa`) and before any of their output was read, and are committed with this Part B (author's decision, 2026-12-20). Intervals are 95 % Clopper–Pearson.

### B1. Edge rule v2 (A1): the rule is adopted

- On the 2,597 measured events (the stage-1 edge column recomputed from the points agrees with the stored one on all 2,597; 419 set, 16.1 %):
  - A1 sets 586 (22.6 %), 167 of them newly (6.4 %).
  - **Newly set by short gaps alone, among the 1,873 planet-sized events: 85 (4.5 %, 3.6 to 5.6 %).** Within the level (≤ 5 %, upper bound ≤ 7 %).
  - The fallback would set 38 of 1,873 newly and alone (2.0 %, 1.4 to 2.8 %). Reported, not adopted.
- Development check: TIC 284992028's event (BTJD 3266.594) lies 0.030 d after a short gap and 4.40 d from the orbit edge; **A1 sets it** (kind "short gap"; the fallback sets it too, stage 1 did not). **Campaign 17, which holds this star, was in stage 1's blind set.** It is used here only as a development check, which is acceptable because stage 1 is published; it plays no part in the adoption.

### B2. Repeating rule v2 (A2): the fallback is adopted (a list for reading)

- The injection: one planet with exactly three covered transits per star into 400 stars of each of campaigns 1 and 2 (drawn as the triage recovery draws them, seed 20261220): 758 planets (383 and 375); all searched, none failed. **The draws cover periods of about 20 to 52 d** (campaign 1: 20.0 to 52.2 d; campaign 2: median 38.6 d, 75th percentile 48.1 d, one at 778 d): only such periods give exactly three transits in these stars' data. The measurement says little about planets with transits years apart, like TIC 207363637.
- **Consistent: 17 of 187 recovered planet-sized three-transit planets (9.1 %, 5.4 to 14.2 %); 17 of 176 (9.7 %) on stars with no observed promoted TCE.** Below the 80 % level, so the fallback applies: the class is reported in a list for reading and is not passed to the vetting automatically. The rule is not changed.
- Why the rest fail (information only):
  - 58 have a periodic TCE as well, which sets the rule as written (the periodic search finds three transits 20 to 50 d apart);
  - 48 fail the depth condition: the median depth ratio is 1.19, but the search's depth errors are about 2 % of the depth, so a 10 to 20 % scatter between events exceeds 3 σ;
  - 46 fail the period condition: in each, two transits are one cycle apart and the third 10 to 36 cycles away. The rule takes P = s_min / m without fitting it to all events, so a small timing error multiplied by that many cycles exceeds the tolerance (the matched times lie within 0.03 to 0.13 durations of the injected ones);
  - 14 have a missed epoch and 4 unequal durations.
- **Sensitivity check, not adopted:** with the period fitted by least squares over all events (for each m), 77 of 187 (41 %) would be consistent, and no missed epoch remains. The periodic-TCE and depth causes are unchanged, so the fallback stands under either reading.
- Development check: **TIC 207363637** (campaign 7's triage table: three single and three duo promoted TCEs) passes conditions 1 to 3: depths 7.98 to 8.34 ppt, durations 3.1 to 3.8 h, period 69.511 d. Condition 4 (no missed epoch) is not tested: the star's light curve is not on this machine.

### B3. T3 v2 (A4): the width factor 3 is adopted

- 150 recovered, planet-sized injected single events drawn at random (seed 20261220) from the 2,597, each fitted with the vetting's own T3 code and settings (median 201 s a fit, run alone).
- **INCONCLUSIVE by the width condition alone, at factor 3: 7 of 150 (4.7 %, 1.9 to 9.4 %).** Within the level (≤ 20 %), so the factor is 3. At factor 4 it would be 6 (4.0 %); reported, not adopted.
- The 95 % width ratio radius(97.5 %) / radius(2.5 %): median 1.26; 5th, 25th, 75th and 95th percentiles 1.19, 1.22, 1.46 and 5.37.
- **Coverage condition (always adopted): 23 of 150 fail it (15.3 %, 10.0 to 22.1 %)**, 18 of them among the 120 that stage 1's T3 passed (15.0 %).
- Verdicts: stage 1 PASS 120, INCONCLUSIVE 24, FAIL 6; version 2 at factor 3 PASS 97, INCONCLUSIVE 49, FAIL 4. The two former FAILs lack coverage on one side, so version 2 does not judge their fit.
- Choice the pre-registration left open, made before the result was read: the stellar density comes from the TIC mass and radius (`tic_params.parquet` holds no density), as the vetting does when the density is missing.

### B4. T7 (A5): the rule is adopted

- The hosts of gate fold 1's confirmed planets: 327 planets (archive-confirmed, and TOIs dispositioned CP or KP) on 309 stars; fold 2 was not read. Gaia DR3 and DR4 were queried once (snapshot `a5_gaia.json`, 2026-12-20); 308 hosts have a DR3 and a DR4 source.
- **FAIL: 2 of 309 hosts (0.6 %, 0.1 to 2.3 %); INCONCLUSIVE: 37 (12.0 %, 8.6 to 16.1 %); PASS: 270.** Within the levels (FAIL ≤ 2 %, INCONCLUSIVE ≤ 25 %).
- The two FAILs are hosts of circumbinary planets, Kepler-1661 (a DR4 orbit of 28.2 d with a conjunction at the event) and Kepler-1647 (an SB2 or eclipsing-binary entry): both stars are eclipsing binaries, so T7 is right about them.
- INCONCLUSIVE causes among the planets: RUWE above 1.4 (28), an orbit inconsistent with the event or of low or unknown mass (9), an astrometric acceleration (3), radial-velocity variability (2). Without RUWE (the fallback) 12 would be INCONCLUSIVE (3.9 %). Reported, not adopted.
- Choices the pre-registration left open, made before the result was read:
  - the event is each planet's transit nearest the middle of its host's observed TESS sectors;
  - a host with several planets takes its worst verdict;
  - the minimum mass is the mass function with the TIC mass for an orbit with a semi-amplitude, otherwise the release's mass table (`m2_lower`); without either, the orbit does not count as stellar;
  - an orbit without an argument of periastron has no usable conjunction time (INCONCLUSIVE);
  - RUWE and the radial-velocity statistics of DR3 and DR4 are both judged;
  - DR3 `t_periastron` is counted from J2016.0 (BJD 2457389.0), DR4's from J2017.5, as `paper/scripts/dr4_extra.py` reads DR4.

### B5. T6 v2 (A6): passed

The snapshot step (`prereg2.catalogue_snapshot`) with one service that never answers gives an incomplete snapshot after three tries, the one-hour round and three more tries, and T6 = NOT RUN with the service named (`tests/unit/test_prereg2.py`). A complete snapshot lets T6 be judged.

### B6. Second limit bin (A7): reported beside the main limit

Same stars (35,523; 2,143 without parameters), periods 50 to 500 d, at most two transits, TESS-SPOC sectors for singles, 95 % Poisson upper limits.

| Radius ratio | Recovery (mean efficiency) | Keep rate | Effective stars | Rate limit, 0 / 1 / 2 survivors |
|---|---|---|---|---|
| (0.1, 0.2], main (recomputed, unchanged) | 0.807 | 0.768 | 22.0 | 13.6 % / 21.6 % / 28.7 % |
| (0.05, 0.1], second | 0.595 | 0.795 (400 of 503; 0.757 to 0.830) | 34.8 | 8.6 % / 13.6 % / 18.1 % |

- The second bin's recovery is measured on that bin's own injected events and its keep rate on its own 503 recovered planet-sized events, as A7 says. The main limit keeps the paper's keep rate, taken over all planet-sized events; counted on the (0.1, 0.2] bin alone it would be 0.757 (1,345 events). Information only; the paper's number is not changed.
- The second bin has more effective stars than the main one because nearly all of its events are planet-sized (planet share 0.97 against 0.58), which outweighs its lower recovery.
