# A second look at what the triage removed

**Label: exploratory, validation incomplete.** The second look is a separate report. It changes no survivor, no triage rule, no threshold and nothing in the search or in the TCE tables. Injected signals are synthetic and labelled so. No detection is called a planet; an event on the second-look list is a promoted TCE that nobody has read yet, nothing more.

This file has two parts. **Part A is a pre-registration**: it was committed before the selection was applied to any campaign's table and before it was evaluated on the injected events. **Part B holds the results** and is filled in afterwards; where a result departs from Part A, Part B says so and Part A is left as it was written.

---

## Part A. Pre-registration (2026-12-17, written before any list was made)

### A1. Why

The measurement of `docs/reports/p3-triage-recovery.md` (Part B) says that the triage in force removes about one in four of the injected transits of planetary size that the search finds and promotes, that the edge rule is set on 16 % of all measured events, and that no event within 0.45 d (plus half its duration) of an edge survives. Eleven campaigns (about 20,000 stars) have left no candidate. In each of them the star's second product also sees some of the promoted events that the triage removed; most of those were removed by the edge rule, and none was read one by one. The second look is the list of those events, made by a rule fixed beforehand, so that they can be read.

What was known when this was written, stated so that the reader can weigh it: the aggregate numbers of Part B of the recovery report (shares per rule, the table against the distance to the edge), and the operator's counts of "confirmed by the second product" in campaigns 7, 9, 10 and 11 (34, 13, 8 and 10; these count survivors and removed events alike, at the flag's level of 3). No campaign's table was filtered by the selection below, and the selection was not evaluated on the injected events.

### A2. The selection

A promoted TCE is on the second-look list when **all** of the following hold. Every quantity is a column of the campaign's triage table (`scripts/p3_campaign_triage.py`); nothing is measured again.

| # | Condition | Level | Why |
|---|---|---|---|
| 1 | The TCE is a single event or a duo | | Periodic TCEs are not the subject of this search and set the repeating rule by construction |
| 2 | The star matches no known-object table and is not set aside | `[review] max_promoted_tces` = 20, unchanged | As for survivors: a star with more than 20 promoted TCEs is a variable, not read TCE by TCE |
| 3 | The star's second product covers the event and dims there by at least **5** times its error | `[second_look] min_second_product_sigma` = 5.0 | See below |
| 4 | The depth allows a companion of at most **2 Jupiter radii** | `[triage.depth] max_radius_rjup` = 2.0, unchanged | The triage's own level; a star without a TIC radius is not judged, as in the triage, and is counted in the report |
| 5 | Neither adopted artefact rule is set: no overshoot after the event, no brightening beside it | `[triage.overshoot]`, `[triage.adjacent_brightening]`, unchanged | They were adopted within the level of the recovery measurement and removed six of twelve hand-read false events |
| 6 | The star's events do not repeat | `[triage.repeating]`, unchanged | The eclipsing binaries promoted as duos |
| 7 | No other rule in force is set: bad flux, second product shows no dimming, flux follows background | unchanged | "Removed only by the edge rule and/or the same-time rules" |
| 8 | **At least one** of the edge rule, the same-time rule and the same-time excess rule is set | unchanged | Otherwise the TCE is a survivor and has been read already |

- **The second product (3).** The report flag `cross_product_sign` asks whether the second product *contradicts* the event: no dimming of 3 times its error. The second look asks for more, a dimming the second product shows *on its own*. A campaign has 1,200 to 38,000 promoted TCEs; a 3-sigma dimming arises by chance in 0.13 % of them, which is 2 to 50 per campaign, the size of the whole list. At 5 it is under 0.02 per campaign. A promoted event has at least the search threshold in its own product, and where the two products have similar scatter a real dimming stands well above 5 in the second. For a duo the smaller of the two events' dimmings counts where both are covered; where only one is covered, that one (as the triage table reports it).
- **What 3 does not guard against.** QLP and TESS-SPOC are made from the same pixels. Scattered light, a pointing jump or a moving object dim both. The second product rules out an artefact of one pipeline's aperture or detrending, not an artefact of the image. That is why the columns of A3 are on the list.
- **The same-time excess rule (8)** is evaluated from the table's columns with the levels of `[triage.same_time_excess]` as committed (at least 5 other stars, an expected number above 12.8, an excess of at least 5), whether or not the table was written when the rule was adopted. The background-excursion rule and the no-basis rule are not adopted and do not enter the selection.

### A3. Columns, not rules

Shown for every event of the list; none of them removes or reorders anything except as stated in A4.

- `background_excursion_sigma`, `background_excursion_fraction`: the background excursion at the event (not adopted as a rule; set on most observed TCEs).
- `orbit_days_from_start`, `orbit_days_to_end`, `orbit_phase` (and `_2` for a duo's second event): where the event lies in its stretch of unbroken data.
- `event_basis_state`: the cotrending state of the event's CCD-sector.
- `same_time_stars`, `same_time_expected`, `same_time_sigma`: other stars with a detection at the same time against the expected number.
- `edge_days`, and `edge_margin_days` = `edge_days` minus half the duration (under 0.45 the edge rule is set).
- `second_look_group`: which of the rules of condition 8 are set ("edge", "same time", "edge and same time").
- **New:** `second_look_neighbours`: the number of **other stars** with an event of this campaign's second-look list in the **same CCD-sector within 1.0 d** (`[second_look] neighbour_days`), over the TCE's events; and `second_look_neighbour_tics`. 1.0 d: the two moving-object events of campaign 6 lay 17 h apart on neighbouring stars, and the ramps at orbit edges last about a day; the same-time rule's 0.25 d is the width of a pile-up of detections, a narrower thing. For 20 events spread over 30 CCD-sectors of 27 d each, an event has an unrelated neighbour by chance in about 5 % of cases.

### A4. The order of the list, and the figures

1. Events with no second-look neighbour before events with one.
2. Then by group: "edge" only, "same time" only, "edge and same time".
3. Then by the second product's dimming, the largest first.

One figure per TCE in the layout of the survivor figures (every sector; each event in both products; the background), for the first **40** of the list (`[second_look] max_figures`). 40: a list that can be read in one sitting; the lists "confirmed by the second product" of campaigns 7 to 11 hold 8 to 34 TCEs. When a campaign's list is longer, the table still holds every event, the report says that the cap was hit and how many events have no figure.

### A5. The measurement

Exactly the events of the recovery measurement (`<data>/triage_recovery/events.parquet`: 2,597 recovered and promoted injected events on stars that match no known object, their triage columns as measured with code `24620eb`). Nothing is searched or injected again.

- **Surviving today** is recomputed from the rule columns with the rules now in force (the three adopted ones included); the recovery report gives 1,423 of 2,597, and 1,423 of the 1,873 of planetary size. The recomputation must reproduce those numbers, or the measurement stops there.
- **The gain.** Denominator: the injected events of planetary size (companion at most 2 Jupiter radii, or no TIC radius) that the triage in force removes; by the recovery report 450. Numerator: those among them that the selection of A2 puts on the list. Reported with its 95 % Clopper-Pearson interval; also by group, by mode, by source, against the distance to the edge, and as the share of planetary-size events kept by the triage and the second look together.
- **The load.** The selection applied to the triage tables of campaigns 1 and 2 as observed (no injection): the number of events on the list per campaign, per 2,000 searched stars, and over both campaigns together. These events are not known to be false; nobody has read them.

**What would make the second look not worth reading** (`[second_look] min_recovered_share`, `max_events_per_2000_stars`). Either of:

> 1. **The gain is under 20 %:** the list holds fewer than one in five of the injected planetary-size events that the triage removes.
> 2. **The load is over 40 events per 2,000 stars**, campaigns 1 and 2 taken together.

- 20 %: the triage removes about a quarter of the planetary-size events; a list that returns under a fifth of that quarter adds under five points to a surviving share of 76 %, for a second reading of every campaign.
- 40: the same number as the figure cap. A list longer than what is read in one sitting will not be read, and the survivors of eleven campaigns were at most seven.
- If either holds, Part B says "not worth reading as defined", the script stays as a tool, and the list is **not** recommended for campaigns 4 to 11. A changed selection would be a new dated pre-registration here.
- If neither holds, the list is recommended for reading. That is all it means: the measurement gives the share of injected transits on the list, not the share of the list that is real.

### A6. What this cannot show

- **The second product confirms an injected transit by construction.** The recovery measurement multiplies the injected model into every product of the star. Condition 3 therefore fails on an injected event only where the second product does not cover it or is too noisy. A real transit seen through another aperture and dilution has another depth in the second product. The gain measured here is an upper limit in that respect.
- The injected events lie on stars of campaigns 1 and 2 and of the injection campaign, at high ecliptic latitude. The load is measured on campaigns 1 and 2 only; campaign 6 (+9 deg) and the campaigns with many sectors without a basis may give longer lists. The cap and the report line are there for that.
- The events of the recovery measurement were measured with code `24620eb`; the mid-time uncertainty changed in `1c1300b` (a degenerate value is reported as missing). No column used here depends on it.
- The edge rule stays a wall for the triage. The second look does not say that events at an edge are trustworthy; it says which of them the second product also sees.

---

## Part B. Results (2026-12-17)

**Label: exploratory, validation incomplete; synthetic where injected transits are meant.** Everything here was run on the development machine from data already on it. Nothing was run on TIKE, no sealed fold was opened, and the search, its thresholds, the TCE tables and the triage were not touched. Part A was committed as `74f38df` before any of this was run; the code is `93f632a`.

### B1. What was run

- `python scripts/p3_second_look.py measure` (seconds): the selection on the 2,597 measured events of `<data>/triage_recovery/events.parquet` and on the triage tables of campaigns 1 and 2. Output: `<data>/triage_recovery/second_look.json`. Run once before the code was committed and once from the committed code: the same numbers.
- The recovery measurement is reproduced from the rule columns, as A5 required: 2,597 events, 1,423 surviving the rules in force, 1,873 of planetary size, 1,423 of them surviving.
- `bash scripts/p3_second_look.sh 1-2` (17 s for both): the lists of campaigns 1 and 2 under `<data>/previews/campaign-{1,2}@93f632a/second_look/`.
- Campaign 1 had no triage table with the columns of the current triage; `scripts/p3_campaign_retriage.sh 1` wrote one before Part A was committed (`previews/campaign-1@bd55f79/`; 2,677 promoted, no survivor, as in its first report). Campaign 2's table is that of `previews/campaign-2@1c1300b/` (7,506 promoted); the same-time excess rule is evaluated from its columns with the levels now in force (A2).

### B2. The gain (synthetic)

| Set | on the list / events | share | 95 % interval |
|---|---|---|---|
| **injected events of planetary size that the triage removes** | **225 / 450** | **50.0 %** | 45.3 to 54.7 % |
| all measured events | 225 / 2,597 | 8.7 % | 7.6 to 9.8 % |
| planetary size, kept by the triage or on the list | 1,648 / 1,873 | 88.0 % | 86.4 to 89.4 % |

**The list holds half of the injected planetary-size transits that the triage removes.** Read by hand as well, the surviving share of planetary sizes would go from 76.0 % to 88.0 %. No event of the list lies outside the 450.

Where the other half goes, the conditions applied in their order to the 450:

| Condition | pass it | left after it |
|---|---|---|
| a single event or a duo; no known object, star not set aside | 450 | 450 |
| the second product covers the event and dims by at least 5 | 310 | 310 |
| the depth allows a companion within 2 Jupiter radii | 450 | 310 |
| no adopted artefact rule (overshoot, brightening) | 424 | 294 |
| the star's events do not repeat | 379 | 240 |
| no other rule in force (bad flux, the two flags) | 397 | 225 |
| the edge rule or a same-time rule is set | 360 | 225 |

- **The second product is the largest loss: 140 of 450.** For 113 it does not cover the event at all (no second product in that sector, or too few cadences); for 27 it covers the event and dims by less than 5.
- 90 of the 450 were removed by no edge or same-time rule at all (repeating events, the flags, the artefact rules); the second look is not meant for them.

| Rules set (of the edge and same-time rules) | on the list / removed planetary-size events | share | 95 % interval |
|---|---|---|---|
| edge only | 102 / 188 | 54.3 % | 46.8 to 61.5 % |
| same time only | 53 / 68 | 77.9 % | 66.2 to 87.1 % |
| edge and same time | 70 / 104 | 67.3 % | 57.4 to 76.2 % |

| Distance to the edge minus half the duration (d) | on the list / removed planetary-size events | share | 95 % interval |
|---|---|---|---|
| under 0 (the event overlaps the edge) | 26 / 77 | 33.8 % | 23.4 to 45.4 % |
| 0 to 0.15 | 31 / 49 | 63.3 % | 48.3 to 76.6 % |
| 0.15 to 0.30 | 73 / 105 | 69.5 % | 59.8 to 78.1 % |
| 0.30 to 0.45 | 42 / 61 | 68.9 % | 55.7 to 80.1 % |
| 0.45 to 1 | 18 / 39 | 46.2 % | 30.1 to 62.8 % |
| 1 to 2 | 23 / 54 | 42.6 % | 29.2 to 56.8 % |
| 2 and more | 12 / 65 | 18.5 % | 9.9 to 30.0 % |

**Behind the wall of the edge rule (under 0.45 d) the list holds 172 of 292 removed planetary-size events, 59 %.** Events that overlap the edge fare worst: the second product has too few cadences there. Beyond 0.45 d the removed events are those of the same-time rules and of rules the second look does not cover.

By mode: single 146 / 254 (57.5 %, 51.1 to 63.6 %), duo 79 / 196 (40.3 %, 33.4 to 47.5 %); a duo needs both events to pass. By source: campaign 1 141 / 188 (75.0 %), campaign 2 39 / 105 (37.1 %), injection campaign 45 / 157 (28.7 %). The sources differ by a factor of two and more; the stars of the injection campaign and of campaign 2 have fewer sectors with two products. **The 50 % is an average over three unlike samples, not a property of a campaign.**

### B3. The load (observed, campaigns 1 and 2)

| Campaign | searched stars | promoted TCEs | left for review (no known object, not set aside) | on the list | per 2,000 stars |
|---|---|---|---|---|---|
| 1 | 2,000 | 2,677 | 51 | 0 | 0.0 |
| 2 | 2,000 | 7,506 | 221 | 3 | 3.0 |
| together | 4,000 | 10,183 | 272 | 3 | **1.5** |

The three events of campaign 2, from their columns and figures (this is not the operator's reading):

| # | TIC | event (BTJD) | group | edge margin (d) | second product (sigma) | other stars at the same time (expected) | background excursion (sigma) | neighbour | what the columns show |
|---|---|---|---|---|---|---|---|---|---|
| 1 | 63169335 | 3272.85 | edge and same time | -0.01 | 7.3 | 55 (20.1) | 301.2 | none | at the end of an orbit of Sector 72; in the figure both products ramp up and fall while the background rises by 50 %: an orbit-end ramp |
| 2 | 408813027 | 3252.73 | same time | 2.74 | 7.8 | 110 (56.3) | -1.2 | TIC 63082131 | Sector 71, camera 4, CCD 3, in the pile-up of BTJD 3252.8 to 3253.2 that `[triage.same_time]` was written from |
| 3 | 63082131 | 3252.99 | same time | 3.41 | 5.8 | 217 (56.3) | -2.4 | TIC 408813027 | the same pile-up; each is the other's neighbour |

- TIC 408813027 is the survivor of campaign 2 that the same-time excess rule sets aside (recovery report, B6). With that rule evaluated as in force it leaves the survivors and appears here, beside its neighbour: the neighbour column shows the pair for what the earlier reading had called it, a systematic.
- Campaign 1 has none: 2,622 of its 2,677 promoted TCEs are on set-aside stars; of the 51 single and duo TCEs left for review (15 stars), the second product confirms 28, the depth of 5 of those allows a planetary size, one carries an artefact rule, and the last 4 are on stars whose events repeat.

### B4. Verdict against A5

| Criterion | Level | Measured | |
|---|---|---|---|
| the gain is under 20 % | 20 % | 50.0 % (interval 45.3 to 54.7 %) | not met |
| the load is over 40 per 2,000 stars | 40 | 1.5 | not met |

**Neither criterion holds: by its pre-registered definition the second look is worth reading, and it is recommended for campaigns 4 to 11.** What that means and no more: half of the injected planetary-size transits the triage removes are on a list that was three events long in two campaigns. It does not say that any event on a list is real. The three observed events of campaign 2 look like two known systematics by their columns.

### B5. The script and the command

- `python scripts/p3_second_look.py <campaign>` writes, for a finished campaign, `second_look.csv` (the list in the order of A4 with every triage column, the group, the edge margin, the event's CCD-sector and the neighbour columns), `figures/` (one per TCE, the survivor layout, at most 40), `second_look.json` and `second_look.md` (Turkish, with an empty column for the reading) under `previews/<campaign>@<commit>/second_look/`.
- It reads the campaign's newest triage table that holds the columns of the current triage: on TIKE `previews/campaign-{4,5,6}@3d8d536/` and, for campaigns 7 to 11, the first reports written by `bd55f79`. It runs no triage and no search. Without such a table it stops and names the re-triage command.
- **The cap.** When a list is longer than 40, the summary says so in its own line ("Şekil sınırı aşıldı", with the number of TCEs without a figure), the output line of the run says "CAP HIT", and `second_look.json` holds `cap_hit` and `listed_without_a_figure`. On campaigns 1 and 2 the cap was not hit (0 and 3 events).
- `bash scripts/p3_second_look.sh 4-11` runs it for a list of campaigns. A campaign that fails is logged and the next one runs; a finished second look is never written over; the last line is `### SECOND LOOK FINISHED ... Nothing is running any more: the server can be stopped.`, also after a failure.
- **Time.** 17 s for campaigns 1 and 2 here (three figures). A figure takes about three seconds here, reading the star included; with the cap, eight campaigns are at most 320 figures. Expected on TIKE: a few minutes, at most about a quarter of an hour if every campaign hits the cap. Not measured on TIKE.
- Tests: `tests/unit/test_second_look.py` (each condition alone, the groups, the excess rule from its columns, a table read back from CSV, neighbours, the order, the cap line, the refusals, the runner's last line after a failed campaign).

### B6. Limits

- Everything of A6 holds. Above all: **the second product confirms an injected transit by construction**, so the 50 % is an upper limit in that respect; and QLP and TESS-SPOC share their pixels, so the second product does not rule out an artefact of the image (both of campaign 2's kinds are such).
- **The load on TIKE is not known.** Campaigns 1 and 2 are two fields at high ecliptic latitude. Campaigns 4, 10 and 11 have 23,000 to 38,000 promoted TCEs, campaign 6 lies at +9 deg. The lists "confirmed by the second product" there hold 8 to 34 TCEs at the flag's level of 3, survivors included; the second-look lists should be shorter than those, but that is an expectation, not a measurement.
- The gain differs by a factor of two between the three sources (B2).
- A star without a TIC radius is not judged by depth (A2); none occurred on the lists of campaigns 1 and 2.
- `configs/exploratory.toml` enters the configuration hash; the new `[second_look]` table changes the hash of later runs although the search does not read it (as every change of that file does; `p3-linux-port.md`, section 7).
- Nothing of this code was run on Linux.

### B7. Campaigns 12 to 14 (operator's report and reading, 2026-12-18)

**Label: exploratory, validation incomplete.** Recorded from the operator's report of the batch 12 to 16, run on TIKE with code `fd40e0f`, the first series whose second look is written after each campaign's triage. **No file of it is on the development machine: nothing below was checked here.** Campaigns 15 and 16 did not finish (the fetch of 15 and the selection of 16 failed; see `p3-campaign-queue-fields.md`).

| Campaign | 12 | 13 | 14 |
|---|---|---|---|
| run time | 2 h 39 min | 2 h 12 min | 1 h 56 min |
| stars | | | 1,667 |
| survivors of the triage | 0 | 0 | 0 |
| events on the second-look list | 0 | 1 | 1 |

- Campaign 14 drew 1,667 stars, below the 2,000 of the target; the field table expected about 2,260 eligible (an expectation at campaign 2's eligible share, not a count).
- Campaign 13, TIC 241177057, BTJD 2581.04: a background excursion of 341.4 sigma, of the kind of the five in Part C.
- Campaign 14, TIC 393675255, BTJD 3520.26, s81-1-2: the flux is low after the mid-sector gap and recovers over about 40 h, a ramp at an orbit start. Its figure was read.

**The operator's reading: neither event is a transit.** Three more campaigns with no candidate.

---

## Part C. The second look on campaigns 4 to 11 (operator's report and reading, 2026-12-17)

**Label: exploratory, validation incomplete.** Recorded from the operator's report. The second look ran on TIKE with code `4df7ab5` (install exit 0; campaigns 4 to 11 written in 3 minutes on a Small server; last line "SECOND LOOK FINISHED"). **No file of it is on the development machine: nothing below was checked here.**

| Campaign | 4 | 5 | 6 | 7 | 8 | 9 | 10 | 11 | all |
|---|---|---|---|---|---|---|---|---|---|
| events on the list | 7 | 2 | 1 | 7 | 3 | 0 | 1 | 1 | **22** |

No figure cap was hit. That is 22 events on 16,000 stars, 2.75 per 2,000 stars, against the 1.5 measured on campaigns 1 and 2 (B3) and far below the level of 40.

**The operator's reading: none of the 22 is a transit.** The table rows of all 22 were read, and the figures of the four that looked cleanest.

| Kind | Events | What was read |
|---|---|---|
| same-time clusters | 12 | Campaign 7: six at BTJD 3374.9 to 3375.0 in s76-1-1, 0.1 d after the orbit start (119 other stars against 29.2 expected). Campaign 4: pairs at 2768.50 (TIC 441585321 and 441585326, neighbours) and at 3289.6 to 3289.8. Campaign 8: two at 3313.2 to 3313.5 in s74-1-4 (281 to 341 other stars against 42.5) |
| background excursion of 58 to 500 times the local scatter | 5 | Campaign 5 TIC 180715937 (235.6); campaign 6 TIC 348865690 (58.5); campaign 8 TIC 446125621 (501.7) and TIC 137883262 (191.8); campaign 11 TIC 335653827 (414.4) |
| ramps at an orbit start or end | 5 | |

The four figures:

- Campaign 5, TIC 22228538 (2761.38, 22.66 ppt): only the searched product dims; the second stays within -5 ppt; the background rises by 70 %.
- Campaign 4, TIC 441585321: a ramp down in the last day of Sector 53.
- Campaign 10, TIC 53017014 (2939.94) and campaign 4, TIC 312951742 (3317.81): the flux is low in the first hours of an orbit and then recovers.

**The operator's conclusion:** the edge rule removes edge effects; nothing was hidden behind it in these eight campaigns.

What this record adds to Part B, and its limits:

- The columns did what A3 put them there for: twelve of the 22 are same-time clusters and five carry a large background excursion, both visible in the table before any figure is opened. The second product did not rule them out, as A2 said it would not: both products are made from the same pixels.
- One of the four figures (TIC 22228538) shows a second product that does **not** follow the searched one although the list requires a dimming of 5 times its error. The measure compares medians inside and beside the event; on a steep background ramp it can be met without a dip of the same shape. Not changed here: a changed selection would be a new pre-registration.
- The measurement of B2 stands as it was: half of the injected planetary-size transits that the triage removes are on such a list. Eight campaigns with none real on it do not contradict that; they say that in 16,000 stars no such transit was there to be found, or none that the search promoted.
- With campaigns 1 and 2: about 20,000 stars searched, triage and second look read, **no candidate**. The operator's decision of 2026-12-17: continue to 50,000 stars. From the next series on, each campaign's second look is written after its triage (`scripts/p3_campaign_series.sh`).
