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

## Part B. Results

To be filled in after the pre-registration is committed.
