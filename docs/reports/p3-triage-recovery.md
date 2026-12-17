# What the triage costs, and the rules written after campaigns 4 to 6

**Label: exploratory, validation incomplete.** Triage is report columns only: the search, its thresholds and the TCE tables are not touched by anything here. Injected signals are synthetic and labelled so. No detection is called a planet.

This file has two parts. **Part A is a pre-registration**: it was committed before the measurement was run and before any of the new rules was applied to a campaign. **Part B holds the results** and is filled in afterwards; where a result departs from Part A, Part B says so and Part A is left as it was written.

---

## Part A. Pre-registration (2026-12-11, written before any run)

### A1. Why

Campaigns 4, 5 and 6 (2,000 stars each, searched on TIKE) left 2, 3 and 7 survivors after the triage; the operator read all twelve and none is a transit. Nothing so far says how many real transits the same rules remove. A rule that removes artefacts and real events alike is not a rule worth having, and without that number no new rule can be judged.

### A2. The measurement (Task 1)

- **Events.** Injected single events and duos that the campaign search **recovers and promotes**: a promoted single TCE at the injected time (within `[injection] match_duration_fraction` of the injected duration), or a promoted duo TCE whose two events are the injected pair. Events the search does not recover, or recovers without promoting, are not part of the measurement: the question is what the triage does to what the search hands it.
- **Where they come from.**
  1. The injection campaign already on disk (`campaigns/injection`: 265 stars, 4,986 injected single events and 4,120 duos, searched in November; 749 and 490 recovered). Its stars are few per CCD-sector, so the same-time rule has almost no other star to count there.
  2. New injections into stars of **campaigns 1 and 2**, so that the rules that look at the other stars of a CCD-sector, at the cotrending state and at a campaign's own detections are measured where campaigns are run: a seeded draw of 400 searched stars per campaign (`[triage.recovery]`: seed 20261211; stars whose observed search took at most 60 s), per star one run of single events and two duos drawn on the data, with the sizes, depths and periods of `configs/validation.toml [injection]` (radius ratio 0.02 to 0.2, log-uniform periods). They are searched with the campaign search as it ran, unchanged, with the campaign's own bases; outputs go to `<data>/triage_recovery/`, and the campaigns' directories are only read.
  - The gate folds are not used: fold 0's sealed files are not opened, and no fold holds injected searches.
- **Exactly as on observed TCEs.** For each event the star's promoted table is built as the first look builds it and passed to the triage of `scripts/p3_campaign_triage.py`, unchanged. Three choices make an injected event stand for one real transit:
  1. **One transit per star.** The table holds the star's *observed* promoted TCEs and the injected event's own TCEs, not the other injected events of the same run (a run holds up to ten, which would set the "repeating events" and "many TCEs" rules by construction).
  2. **The transit is in every product.** The triage reads the star's fetched points, which do not hold the injection. The injected model is multiplied into the normalised flux of every product of the star, so that the second product dims as it would for a real transit. The background column is left as it is.
  3. **Known objects are left out of the denominator.** A star that matches a known-object table is removed by the novelty test, by design; its events are counted and reported, not measured.
- **What is reported:** the surviving share overall; per rule, the share on which it is set and on which it is the only rule set; and the surviving share against the distance to the sector edge (minus half the duration), the duration, the depth and the cotrending state of the event's sector; all with 95 % Clopper-Pearson intervals. The same for the events whose companion is at most 2 Jupiter radii, since the depth rule removes larger ones by design.

### A3. The acceptance level for a new rule

> A new rule is adopted only if it is set on **at most 2 %** of the recovered and promoted injected events, **and** the upper end of the 95 % interval of that share is **at most 4 %** (`[triage.recovery] max_removed_fraction`, `max_removed_upper`).

- It is the rule's own share that counts, not what it adds beyond the rules in force.
- The level is applied to all measured events together; the shares by mode and by source are reported beside it.
- A rule that fails is **not adopted, whatever it does to the twelve survivors**. Its column stays in the table.
- A failed rule may be proposed again with another level only as a new pre-registration, recorded here with its date.
- **For the rules in force** (edge, bad flux, same time, depth, repeating, many TCEs, the two flags) no level is set here: this is their first measurement. Part B reports their numbers, and changing any of them is the operator's decision.

### A4. The new rules (Task 2)

Every level below is in `configs/exploratory.toml [triage]`, with `adopted = false`, and was written from the operator's description of the twelve survivors and from the arithmetic given, not from a fit: campaigns 4 to 6 are on TIKE and were not seen here. The measures are in `golge.campaign.artefacts`.

| Kind | Column | The measure | Rule set when |
|---|---|---|---|
| A | `triage_background_excursion` | The product's own background inside the event (within half a duration plus half a cadence) against a line through the background on both sides (out to 3 durations, at least 0.5 d); the largest residual inside over the robust scatter of the residuals beside | absolute value at least **5** |
| A | `triage_overshoot` | The searched product's flux in the adjacent window after the event (one duration, at least three cadences) against a line through the flux further out | its median is at least **3** of its error above the line **and** at least **0.5** of the dip |
| B | `triage_adjacent_brightening` | The brightest single cadence in the adjacent windows before and after the event, in **either** product of the event's sector | at least **5** times the scatter **and** at least **1.0** times the TCE's depth, in one product |
| C | `triage_same_time_excess` | The same-time count's excess over its expected number, in units of the Poisson scatter of that number | at least 5 other stars **and** an excess of at least **5** |
| C | `triage_no_basis` | The event lies in a QLP sector the star was searched in without a basis | always, in such a sector |

- **Why a background test of its own (A).** The correlation flag needs ten cadences in its window and found "not measured" for the two-cadence events of campaign 4; and a correlation coefficient says nothing about size: the campaign 5 events had |r| of 0.49 to 0.70, under the 0.8 level, while the background swung by 10 to 20 %.
- **Same time (C).** The three readings: 131 other stars against 69.1 expected is an excess of 7.4 (ratio 1.90); 65 against 41.5 is 3.6 (ratio 1.57); the third lies 0.63 d from an edge. The astrophysical event of TIC 63015614 in campaign 2 (23 against 11.0) has an excess of 3.6 and a ratio of 2.09. **No level of the ratio or of the excess separates the second reading from that event**, so none is proposed that would take it. An excess of 5 takes the first reading and leaves both others. The first rule (ratio 2.4) is not changed.
- **Edge.** The third reading is a matter of the edge rule (0.45 d plus half the duration). Its level is not changed here; Part B gives the surviving share against the distance, which is what a change would have to be weighed against.
- **No basis (C).** A column in every case (`event_basis_state`, `event_no_basis`). As a rule it removes every event of such a sector, so it is adopted only if the share of recovered injected events in such sectors is within the level of A3, which is not expected. **Otherwise it stays a flag.**
- **Orbit phase (C).** Columns only: the days from the start and to the end of the event's stretch of unbroken data and the phase between them (`orbit_days_from_start`, `orbit_days_to_end`, `orbit_phase`, and the same with `_2` for a duo's second event). No rule.

### A5. What this cannot show

- The measurement gives the **cost** of a rule. Whether a rule **catches** the twelve survivors can only be seen by running the triage again on campaigns 4 to 6, on TIKE (`scripts/p3_campaign_retriage.sh`). That run is the first application of the rules to those campaigns.
- Injected transits are box-like limb-darkened dips on a quiet model: no stellar variability is added beyond the star's own. A real transit on a flaring or spotted star may set the overshoot and brightening rules more often than measured here.
- The injected signal is put into the second product by multiplication; a second product with another aperture and dilution would in truth show another depth.
- Only campaigns 1 and 2 are on this machine. Their fields are at high ecliptic latitude; the field of campaign 6 lies at +9 deg, where moving objects are common. The cost of rule B there is not measured.

---

## Part A2. Second pre-registration (2026-12-12, after the first measurement, before any further look)

The first measurement (Part B) put two rules above the level of A3: the background excursion at 5 (4.6 %) and the same-time excess (6.9 %). Under A3 neither is adopted, and each may be proposed again only as a new pre-registration. This is that pre-registration. It was committed after the shares of Part B were seen and **before** the distribution of either measure among the injected events was looked at; the campaigns on TIKE were not seen.

**Background excursion: a level chosen on one half and tested on the other.**

- The measured events are split by star: **calibration half, even TIC numbers; test half, odd TIC numbers.**
- The level is the **smallest** value of the grid **6, 8, 10, 12, 15, 20, 30** at which the rule is set on **at most 1 %** of the calibration half (half the acceptance level, for margin). If none of the grid does, the rule is not proposed again.
- That level is then judged on the **test half alone** with the level of A3 (at most 2 %, upper end of the 95 % interval at most 4 %). If it passes, `[triage.background_excursion] min_sigma` is set to it and the rule is adopted; if not, it is not adopted.
- Whatever the level, the two-cadence spikes read in campaign 4 (2 to 3.5 % of the background) are caught only if they exceed it; that is seen on TIKE, not here.

**Same-time excess: only where it is the less demanding of the two same-time rules.**

- The first rule asks for 2.4 times the expected number, the excess rule for the expected number plus 5 times its square root. Below an expected number of (5 / 1.4)^2 = 12.8 the first rule is the less demanding one and already applies; above it the excess rule is. The excess rule is therefore proposed again **only for an expected number above 12.8** (`[triage.same_time_excess] min_expected`), with the same level of 5. Nothing is tuned: 12.8 follows from the two levels.
- It is judged on **all** measured events with the level of A3.

**Not proposed again:** the no-basis rule. It was set on 52 of 2,597 events (2.002 %), a hair above the 2 % share, and it removes every event of such a sector whatever the event looks like. It stays a flag, as A4 expected.

---

## Part B. Results (2026-12-12)

**Label: exploratory, validation incomplete; synthetic (injected transits).** Everything here was run on the PC from data already on it. Nothing was run on TIKE, no sealed fold was opened, the search, its thresholds and the TCE tables were not touched.

### B1. What was run

- Code `24620eb` as a frozen copy, detached, idle priority, 2 workers: `scripts/p3_triage_recovery.sh run measure report`. 2,256 injected searches (campaign 1: 382 stars, 1,146 jobs; campaign 2: 376 stars, 1,110 jobs), 0 failed, 44 minutes; plus the finished jobs of the existing injection campaign (265 stars). Ended 2026-12-11T21:07Z, exit 0.
- Injected: campaign 1, 1,580 single and 764 duo events; campaign 2, 2,294 and 734; injection campaign, 4,986 and 4,120.
- **Recovered and promoted: 2,601 events.** 4 lie on stars that match a known object and are left out. **Measured: 2,597** (campaign 1: 692 single, 415 duo; campaign 2: 380, 182; injection campaign: 438, 490).
- Outputs: `<data>/triage_recovery/` (`events.parquet`, `recovery.md`, `recovery.json`, and `recovery_a2.json` for Part A2).

### B2. What the triage in force costs (Task 1)

| Set | survive / events | share | 95 % interval |
|---|---|---|---|
| all recovered and promoted injected events | 1,439 / 2,597 | 55.4 % | 53.5 to 57.3 % |
| companion of at most 2 Jupiter radii | 1,439 / 1,873 | 76.8 % | 74.8 to 78.7 % |

The second row is the one that speaks of planets: 724 of the injected events are deeper than a companion of 2 Jupiter radii allows on their star, and the depth rule sets them aside by design. **Of the injected transits of planetary size that the search finds and promotes, the triage in force removes about one in four.**

| Rule in force | set / 2,597 | share | the only rule set | share |
|---|---|---|---|---|
| many TCEs on the star | 7 | 0.3 % | 0 | 0.0 % |
| repeating events | 114 | 4.4 % | 58 | 2.2 % |
| bad flux | 0 | 0.0 % | 0 | 0.0 % |
| edge | 419 | 16.1 % | 161 | 6.2 % |
| same time on other stars | 225 | 8.7 % | 60 | 2.3 % |
| stellar depth | 724 | 27.9 % | 533 | 20.5 % |
| second product shows no dimming | 24 | 0.9 % | 9 | 0.3 % |
| flux follows background | 50 | 1.9 % | 5 | 0.2 % |

Surviving share against the four quantities asked for:

| Distance to the sector edge minus half the duration (d) | survive / events | share | 95 % interval |
|---|---|---|---|
| under 0.45 | 0 / 419 | 0.0 % | 0.0 to 0.9 % |
| 0.45 to 1 | 248 / 399 | 62.2 % | 57.2 to 66.9 % |
| 1 to 2 | 397 / 625 | 63.5 % | 59.6 to 67.3 % |
| 2 to 4 | 551 / 823 | 67.0 % | 63.6 to 70.2 % |
| 4 and more | 243 / 331 | 73.4 % | 68.3 to 78.1 % |

| Duration (h) | survive / events | share | 95 % interval |
|---|---|---|---|
| under 2 | 11 / 40 | 27.5 % | 14.6 to 43.9 % |
| 2 to 4 | 166 / 250 | 66.4 % | 60.2 to 72.2 % |
| 4 to 8 | 623 / 941 | 66.2 % | 63.1 to 69.2 % |
| 8 to 16 | 493 / 934 | 52.8 % | 49.5 to 56.0 % |
| 16 and more | 146 / 432 | 33.8 % | 29.3 to 38.5 % |

| Depth (ppt) | survive / events | share | 95 % interval |
|---|---|---|---|
| under 1 | 1 / 2 | 50.0 % | 1.3 to 98.7 % |
| 1 to 2 | 7 / 11 | 63.6 % | 30.8 to 89.1 % |
| 2 to 5 | 178 / 219 | 81.3 % | 75.5 to 86.2 % |
| 5 to 10 | 324 / 442 | 73.3 % | 68.9 to 77.4 % |
| 10 and more | 929 / 1,923 | 48.3 % | 46.1 to 50.6 % |

| Cotrending state of the event's sector(s) | survive / events | share | 95 % interval |
|---|---|---|---|
| basis | 135 / 268 | 50.4 % | 44.2 to 56.5 % |
| not a cotrended product (TESS-SPOC) | 1,159 / 1,974 | 58.7 % | 56.5 to 60.9 % |
| not a cotrended product (TGLC) | 60 / 122 | 49.2 % | 40.0 to 58.4 % |
| TESS-SPOC and basis (duo over two sectors) | 74 / 160 | 46.2 % | 38.3 to 54.3 % |
| any state with a "no basis" sector | 8 / 52 | 15.4 % | 6.9 to 28.1 % |
| other mixed states | 3 / 21 | 14.3 % | 3.0 to 36.3 % |

By mode: single 870 / 1,510 (57.6 %), duo 569 / 1,087 (52.3 %). By source: campaign 1 62.3 %, campaign 2 49.1 %, injection campaign 51.0 %. The full tables are in `recovery.md`.

What the numbers say, and no more:

- **The edge rule is a wall, not a slope.** Every one of the 419 events within 0.45 d of an edge is removed, and for 161 it is the only rule set (6.2 % of all). Beyond 0.45 d the surviving share is flat (62 to 67 %) up to 4 d. The third reading of kind C (0.63 d from an edge) lies where two injected transits in three survive; a wider edge zone would cost about 15 % of the events (399 of 2,597 lie between 0.45 and 1 d). **The edge level is not changed.**
- **Short events are few and fare badly:** 11 of 40 under two hours survive. The sample is small (interval 15 to 44 %).
- **Long events** (16 h and more) survive in one case in three; most of those are the deep, long events of large companions.
- **Sectors without a basis:** 8 of 52 survive, against about one in two elsewhere. The numbers are small, but they point the same way as the operator's reading of sector 26.
- The three largest costs are rules already in force: depth (by design, see above), edge and same time. Whether those levels are right is the operator's decision; this report only measures them.

### B3. The proposed rules against the level (Task 2, first pre-registration)

Level (A3): set on at most 2 % of the measured events, upper end of the 95 % interval at most 4 %.

| Rule | set / 2,597 | share | 95 % interval | set on events that survive today (of 1,439) | within the level |
|---|---|---|---|---|---|
| background excursion at the event, level 5 | 120 | 4.6 % | 3.8 to 5.5 % | 15 | **no** |
| overshoot after the event | 17 | 0.7 % | 0.4 to 1.0 % | 3 | **yes** |
| brightening beside the event | 23 | 0.9 % | 0.6 to 1.3 % | 13 | **yes** |
| same-time excess, any expected number | 178 | 6.9 % | 5.9 to 7.9 % | 0 | **no** |
| sector searched without a basis | 52 | 2.002 % | 1.5 to 2.6 % | 8 | **no** |

### B4. The second pre-registration (Part A2), evaluated as written

Evaluated on the same measured events with `recovery_a2.json`; the levels of 5 reproduce the columns of the first run (120 and 178), so the recomputation reads the same quantities.

**Background excursion.** Calibration half (even TIC numbers, 1,235 events):

| Level | set | share |
|---|---|---|
| 6 | 45 | 3.6 % |
| 8 | 36 | 2.9 % |
| 10 | 32 | 2.6 % |
| 12 | 31 | 2.5 % |
| 15 | 27 | 2.2 % |
| 20 | 27 | 2.2 % |
| 30 | 25 | 2.0 % |

No level of the grid comes under 1 %. **As written in A2 the rule is not proposed again; the test half was not evaluated; the rule is not adopted.** The share does not fall with the level: about 2 % of the injected events sit on background excursions of 30 times the local scatter and more. Seen after the fact, and therefore an observation and not a result: over both halves 46 events (46 different stars) are at 30 and above, and none of the 46 survives the rules in force; at the level of 5, 15 of the 1,439 events that survive today are set. So the rule's cost falls almost entirely on events the triage already removes, but A3 judges a rule on all measured events, and by that it fails. A rule judged on today's survivors would be a third pre-registration; it is not made here.

**Same-time excess, only for an expected number above 12.8.** Set on 29 of 2,597 (1.1 %, interval 0.7 to 1.6 %): **within the level.** 24 of the 29 are set aside by the first same-time rule as well; none of the 29 survives the other rules in force.

The weakness of this second round is stated plainly: it used the same events as the first, after their shares were known. The split by halves guards the background level against that; the same-time form has no free level, but its form was chosen after a failure.

### B5. Decisions

| Rule | Decision | In `configs/exploratory.toml` |
|---|---|---|
| A: background excursion | **not adopted.** The columns (`background_excursion_state`, `_sigma`, `_fraction`) stay in the triage table for the reader | `[triage.background_excursion] adopted = false` |
| A: overshoot after the event | **adopted** | `[triage.overshoot] adopted = true` |
| B: brightening beside the event | **adopted** | `[triage.adjacent_brightening] adopted = true` |
| C: same-time excess | **adopted only above an expected number of 12.8** | `[triage.same_time_excess] adopted = true`, `min_expected = 12.8` |
| C: no basis | **a flag, not a rule**; columns `event_basis_state`, `event_no_basis` | `[triage.no_basis] adopted = false` |
| C: edge level | unchanged (B2) | |
| C: orbit phase | columns only: `orbit_days_from_start`, `orbit_days_to_end` | |

With the three adopted rules together, 69 of the 2,597 measured events have at least one of them set, 16 of them among today's 1,439 survivors: **the surviving share goes from 55.4 % to 54.8 % (1,423 / 2,597), among planetary sizes from 76.8 % to 76.0 % (1,423 / 1,873).**

### B6. What the adopted rules do to an observed campaign (campaign 2, on the PC)

`scripts/p3_campaign_retriage.sh 2` on code `1c1300b` (12 minutes; report in `<data>/previews/campaign-2@1c1300b`, the first report untouched): 7,506 promoted, the same four survivors as before (TIC 63015614, TIC 386838610 twice, TIC 408813027). That run had no new rule in force; its columns show what the adopted ones will do:

- overshoot: set on 7 promoted TCEs, brightening beside: on 34; **neither on any of the four survivors.**
- same-time excess: **set on the survivor TIC 408813027** (110 other stars against 56.3 expected, 7.2 scatters, expected above 12.8), which the earlier reading had called a systematic. TIC 63015614 (3.6) is not set. **With the adopted rules campaign 2 therefore goes from four survivors to three.** This was not run again with the final configuration.
- background excursion (not adopted): set on 4,814 of the 7,506 promoted TCEs. On observed TCEs it is anything but rare.

### B7. Limits

- **Whether the adopted rules catch the twelve survivors of campaigns 4, 5 and 6 is not known.** Their data are on TIKE only. Of the six readings of kind A, the two with an overshoot (campaign 5) can be caught by the adopted overshoot rule; the two-cadence spikes of campaign 4 and the bump of campaign 6 were aimed at by the background rule, which was not adopted, and will show in its columns only. The re-triage on TIKE answers this.
- Injected transits are clean box-like dips multiplied into real light curves. They measure what a rule does to a real transit on real noise; they say nothing about how many artefacts a rule removes.
- The level of A3 was met by each adopted rule singly; together they remove 0.6 % of all measured events, also within it.
- Fields near the ecliptic (kind B, +9 deg) are not in campaigns 1 and 2. The brightening rule's cost was measured where moving objects are rare.
- Events under two hours: 40 in the sample. Kind A of campaign 4 (1.0 to 1.2 h) lies where the measurement is thinnest.
- The stars were drawn from those searched in under 60 s (A2); stars with many sectors are under-represented.

---

## Part C. The adopted rules on campaigns 4, 5 and 6 (operator's report of 2026-12-12)

**Label: exploratory, validation incomplete.** Recorded from the operator's report. The re-triage ran on TIKE with code `3d8d536` (`scripts/p3_campaign_retriage.sh`; campaign 4 in 30 minutes, campaign 5 in 6, campaign 6 in 22; all exit 0). The reports are on TIKE under `previews/campaign-{4,5,6}@3d8d536/`; the first reports were not touched. **No file of them is on the development machine: nothing below was checked here.**

| Campaign | Survivors, rules before | Survivors, adopted rules | Removed, and by which rule |
|---|---|---|---|
| 4 | 2 | 1 | TIC 441575761 (brightening beside the event) |
| 5 | 3 | 1 | TIC 22227717 and TIC 10659994 at 2015.11 (overshoot after the event) |
| 6 | 7 | 4 | TIC 35227005, TIC 35226658, TIC 349386433 (overshoot 1, brightening 2) |

No new survivor appeared. **Six of the twelve events the operator had read as not a transit are now removed by a rule.**

**Still surviving, all read by the operator as not a transit:**

| Campaign | Star | What the columns show |
|---|---|---|
| 4 | TIC 441573915 | background excursion 43.8 times the local scatter; that rule was not adopted (B4) |
| 5 | TIC 10659994 at 2028.15 | overshoot ratio 0.47 (level 0.5), brightening ratio 0.56 (level 1.0): under both |
| 6 | TIC 348765779 | 65 other stars at the same time against 41.5 expected (3.6 scatters, level 5); background excursion 5.4 |
| 6 | TIC 348888257 | background excursion 7.1 |
| 6 | TIC 407928279 | 0.63 d from a sector edge (edge level 0.45 d, unchanged, B2) |
| 6 | TIC 94609703 | stellar variability; second product 22.4 sigma: a real dimming of the star, no rule is meant to remove it |

**The same-time excess rule removed nothing in any of the three campaigns.** It is set on 5,030, 651 and 2,718 promoted TCEs of campaigns 4, 5 and 6, and on 98, 23 and 93 of those left for review, but on none of them alone: every TCE it is set on is set aside by another rule as well. On the injected events it behaved the same way (set on 29, none of them a survivor, B4). **So far the rule has cost nothing and gained nothing.** Its one expected effect is on campaign 2 (TIC 408813027, B6), which was not run with the rule in force. **Whether it stays adopted is the operator's decision, and that decision has not been made**; until then `[triage.same_time_excess] adopted = true` stands as committed in `3d8d536`.

What this record shows about the limits of Part B:

- The two events the adopted overshoot and brightening rules were written for in campaign 5 and campaign 6 are caught; the second event of TIC 10659994 misses the overshoot level by 0.03. The levels were fixed before the measurement and are not moved here.
- Four of the six that remain show a background excursion of 5 or more (43.8, 5.4, 7.1; TIC 10659994 not reported). The background rule failed the level of A3 on all measured events while costing almost nothing among today's survivors (15 of 1,439 at 5, none of 46 at 30, B4). A rule judged on the survivors only would need a third pre-registration; it is still not made here.

---

## Part D. Campaigns 7 to 11 (operator's report of 2026-12-17)

**Label: exploratory, validation incomplete.** Recorded from the operator's report. Campaigns 7 to 11 ran on TIKE as one series with code `bd55f79` (2,000 stars each, all five finished, 0 failed, 22 h 26 min), with the adopted rules in force from the start. **No file of them is on the development machine: nothing below was checked here.**

| Campaign | Promoted TCEs | Survivors | The survivors, as read by the operator |
|---|---|---|---|
| 7 | 6,537 | 2 | TIC 198152175: spotted rotator, 2 to 4 % modulation in every sector, second product 39.4 sigma. TIC 207363651: level shift after a gap in sector 76 on a background ramp |
| 8 | 2,222 | 0 | |
| 9 | 1,236 | 0 | |
| 10 | 27,081 | 0 | |
| 11 | 23,333 | 1 | TIC 73243990: stellar variability in every sector, measured depth -0.29 ppt |

Every survivor was read by eye; none is a transit. Campaign 7 matched 7 promoted TCEs to known-object tables, campaigns 8 and 11 none. About 20,000 stars have been searched in all; there is no candidate.

**The same-time excess rule, kept up to date.** By the operator's reports it has removed nothing in campaigns 4 to 11: every TCE it is set on is set aside by another rule as well (Part C for campaigns 4 to 6; the operator's statement of 2026-12-17 for 7 to 11). On the injected events it is set on 29 of 2,597, none of them a survivor (B4). Its one expected effect remains campaign 2 (TIC 408813027, B6), not run with the rule in force. **Eight campaigns: no cost seen and no gain seen. Whether it stays adopted is the operator's decision, and that decision has not been made**; `[triage.same_time_excess] adopted = true` stands as committed in `3d8d536` and is not changed here.

The lists "confirmed by the second product" hold 34, 13, 8 and 10 TCEs in campaigns 7, 9, 10 and 11 (campaign 8 not read). Most of them were removed by the edge rule and none was read one by one; `docs/reports/p3-second-look.md` is the pre-registered way to read them.
