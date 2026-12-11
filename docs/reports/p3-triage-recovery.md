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

## Part B. Results

*Not run yet at the time of the pre-registration commit.*
