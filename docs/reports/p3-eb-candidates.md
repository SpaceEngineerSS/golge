# Long-period eclipsing-binary candidates from what the planet search already found

**Label: exploratory, validation incomplete.** A side report. It changes nothing in the planet search, its triage, its survivors or any threshold, and it searches nothing. It reads the triage tables, the light curves and the known-object tables that already exist. Nothing here is called confirmed: **an event on the list is a candidate long-period eclipsing binary until someone checks it.**

## Part A. Pre-registration (2026-12-18, written before any list was made)

### A1. Why

The triage removes a promoted TCE as "stellar depth" when its depth and the star's TIC radius imply a companion larger than 2 Jupiter radii (`[triage.depth] max_radius_rjup`). Such a companion is a star, so the event is most likely an eclipse. Single eclipses and cross-year pairs of eclipses on FFI-only stars belong to long-period binaries (P > 20 d), and those are under-represented in eclipsing-binary catalogues, which are built mostly from periodic signals in 2-minute data. This report lists them by a rule fixed beforehand, marks each as known or not known, and measures how many known eclipsing binaries among the searched stars the rule recovers.

What was known when this was written, so that the reader can weigh it: the rule levels of the triage and of the second look, the triage's column definitions (`scripts/p3_campaign_triage.py`), and the aggregate counts in earlier reports (the triage recovery report, the second look). **No campaign's triage table was filtered by the selection below, no known-binary list of a campaign was made, and the stellar-depth TCEs of no campaign were looked at for this report.**

### A2. The selection

A promoted TCE is a **candidate long-period eclipsing binary** when **all** of the following hold. Every quantity is a column of the campaign's triage table; nothing is measured again.

| # | Condition | Level | Why |
|---|---|---|---|
| 1 | A single event or a duo | | Periodic TCEs are not long-period by the search's own definition |
| 2 | The stellar-depth rule is set: the companion is larger than **2 Jupiter radii** | `[triage.depth] max_radius_rjup` = 2.0, unchanged | "Depth too large for a planet" in the triage's own measure. A star without a TIC radius is not judged by that rule, so it cannot be on the list; the report counts such TCEs |
| 3 | The star is not set aside | `[review] max_promoted_tces` = 20, unchanged | A star with more than 20 promoted TCEs is a variable of another kind or a bad light curve |
| 4 | The second product covers the event and dims there by at least **5** times its error | `[eb_candidates] min_second_product_sigma` = 5.0 | As the second look: a 5-sigma dimming arises by chance on fewer than 0.02 of a campaign's promoted TCEs. A deep eclipse passes easily; an artefact of one pipeline's aperture does not |
| 5 | Neither adopted artefact rule is set: no overshoot after the event, no brightening beside it | `[triage.overshoot]`, `[triage.adjacent_brightening]`, unchanged | Adopted within the level of the recovery measurement; they mark ramps and moving objects |
| 6 | No other artefact rule is set: no bad flux, flux does not follow the background, the second product does not contradict the event | unchanged | The other rules in force that speak against a real dimming of the star |
| 7 | **Repeating, within what a long-period binary allows:** the star's promoted TCEs hold at most **4** distinct event times, and the star has no periodic TCE with a period of **20 d** or less | `[eb_candidates] max_distinct_events` = 4, `min_period_days` = 20.0 | The triage's repeating rule allows 2 (a single or a duo). A long-period binary can show a primary and a secondary eclipse, each in two seasons. A periodic TCE at 20 d or less is a short-period binary, out of scope |
| 8 | Neither the edge rule nor a same-time rule is set (the same-time rule, and the same-time excess rule with the levels of `[triage.same_time_excess]`) | unchanged | Edges and same-time clusters are where the artefacts of the image are; those events are the second look's subject |

- **Known objects are not removed.** Unlike the second look, a TCE on a star that matches a known-object table stays on the list and is marked (A3). The validation (A5) needs the known binaries on the list.
- **The distinct event times** are the triage's column `distinct_events_on_star` (the star's promoted TCEs, times further apart than the longest of their durations). In a table without that column they are recomputed from the table's own TCEs with the same function (`golge.campaign.explore.distinct_events`); the inputs are the same, so the count is the same.
- **The period of a periodic TCE** is the table's `period_days`.
- **Duos.** For condition 4, the smaller of the two events' dimmings counts where both are covered, as the triage table reports it.
- **What 4 does not guard against:** QLP and TESS-SPOC are made from the same pixels. A nearby eclipsing binary that dilutes into the aperture dims both products. The candidate is then an eclipse *in the aperture*, not necessarily on the target star. The cross-match radius (A3) catches only the catalogued neighbours.

### A3. Known or not known

Each listed event's star is cross-matched, **by TIC number or within 42 arcsec** (`[eb_candidates] match_arcsec`; two TESS pixels, the first look's radius), with:

- the tables already kept in `<data>/known/` with their recorded retrieval dates: ExoFOP TOIs, ExoFOP CTOIs, the NASA Exoplanet Archive (`pscomppars`, `TOI`), and `tess_ebs`;
- **`tess_ebs` is the catalogue of Prša et al. (2022)**: "TESS Eclipsing Binary Stars. I. Short-cadence Observations of 4584 Eclipsing Binaries in Sectors 1–26", ApJS 258, 16 (verified against the Crossref record of DOI 10.3847/1538-4365/ac324a, 2026-12-18; MAST HLSP "TESS-EBs", Primary Investigator A. Prša, v1.0, released 2022-06-29). VizieR holds the same catalogue as J/ApJS/258/16 ("TESS Eclipsing Binary stars. I. Sectors 1-26"). **It is not added a second time.** It is built from 2-minute targets, and every searched star is FFI-only (never a 2-minute target), so it can match our stars **only by position**: a catalogued binary within 42 arcsec;
- **VSX**, the AAVSO International Variable Star Index, VizieR B/vsx/vsx, read from the CfA mirror of VizieR in ASU tab-separated form (`configs/endpoints.toml [vizier] asu_tsv`; CDS reported degraded access in Strasbourg). One cone of the field's radius plus 0.1 deg per campaign, kept with its retrieval date under the report's directory. A VSX match counts as a **known eclipsing binary** when its type is one VSX lists as eclipsing (`[eb_candidates] vsx_eclipsing_types`: E, EA, EB, EW, EC, ED, ESD, E-DO, WCO/E, WWC/E; read from the VSX type list on 2026-12-18), and as a **known variable** otherwise.

Each event is marked **known** (with the tables and the kind of match) or **not known**. "Not known" means not in these tables on the retrieval date; nothing more.

### A4. The list, the table and the figures

- Order: not known before known; then by companion radius, the largest first (the deepest eclipses first). No neighbour columns.
- One figure per event in the layout of the survivor figures (every sector; each event in both products; the background) for the first **40** of the list (`[eb_candidates] max_figures`); the table holds every event and the summary says when the cap was hit.
- Columns shown: TIC, kind, times, depth, duration, Tmag, TIC radius and effective temperature, companion radius, second-product sigma, distinct events on the star, periodic TCEs of the star and their periods, the known-object matches and their kind, and for a duo the separation of the two events.
- Output: `<data>/previews/campaign-<N>@<commit>/eb_candidates/` (`eb_candidates.csv`, `known_binaries.csv`, `vsx_cone.csv`, `eb_candidates.json`, `eb_candidates.md`, `figures/`). A finished report there is never written over.

### A5. Validation: the known eclipsing binaries among the searched stars

Per campaign, the **known binaries** are the searched stars (those with a search summary) that lie within 42 arcsec of a `tess_ebs` entry or of a VSX star of an eclipsing type. Each is put in one class by the catalogue period: **at most 20 d**, **more than 20 d**, or **no period**. Then:

- **Recovered:** at least one TCE of the star is on the list.
- **Missed**, with the first reason that applies, in this order: no promoted TCE on the star; the star is set aside; only periodic TCEs; then, for the star's TCE that passes the most conditions of A2 in their written order, the first condition it fails.

Reported per campaign and summed: the counts per class, the recovered share with its 95 % Clopper-Pearson interval, and the reasons for the missed ones.

- **What is expected before looking**, so that the result is read against it: binaries of 20 d or less are found by the periodic search or repeat, so they should be missed by condition 1 or 7. That is the selection working as designed, not a loss. The share that matters is that of the binaries **longer than 20 d and without a period**. It is limited by the data: an eclipse must fall in an observed sector to be found at all, and the cadence of a long-period binary's eclipses is not known for most VSX entries. **No level is set for "good enough"**: the report states the numbers and what limits them.
- **The binaries on the list that were not known** cannot be validated here; they stay candidates.

### A6. What this cannot show

- The stellar-depth rule uses the TIC radius with no limb darkening, no dilution and a full eclipse (a lower limit of the companion's size). A giant star with a wrong TIC radius, or a planet transit diluted the other way, can fall on either side of 2 Jupiter radii. A companion between 1 and 2 Jupiter radii (a brown dwarf or a low-mass star) is not on the list.
- The light curves are from FFIs with 200 s to 30 min cadence; ingress and egress shapes are not measured, and nothing here separates a grazing eclipse from a deep transit.
- A blended binary within the aperture (A2, condition 4) is not separated from the target. A dossier would need pixel-level centroids, which this report does not compute.
- Campaigns 1 and 2 are read on this machine. Campaigns 4 to 14 and later exist only on TIKE: their lists are written there and nothing of them is checked here.

---

## Part B. Campaigns 1 and 2 (2026-12-18)

**Label: exploratory, validation incomplete.** Run on the development machine with `bash scripts/p3_eb_candidates.sh 1 2` (code `0f605e4`; about 10 s per campaign). Part A was committed as `cabed93` before the script existed and before any campaign table was read for this report. The code was committed as `2cfa405`. Its first run stopped on a column clash in the output table, fixed in `0f605e4`, which leaves the selection unchanged. The outputs of the failed and of one uncommitted run were removed; the reports are under `<data>/previews/campaign-{1,2}@0f605e4/eb_candidates/`. VSX was read on 2026-12-18 from the CfA mirror (2,378 rows in the cone of campaign 1, 142 of an eclipsing type; 1,719 and 337 for campaign 2).

### B1. The selection

| Condition, in order | campaign 1: pass / left | campaign 2: pass / left |
|---|---|---|
| a single event or a duo | 2,669 / 2,669 | 7,487 / 7,487 |
| the stellar-depth rule is set | 2,661 / 2,655 | 7,327 / 7,311 |
| the star is not set aside | 55 / 37 | 230 / 97 |
| the second product confirms the event (5 sigma) | 2,363 / 23 | 1,742 / 3 |
| no adopted artefact rule | 2,672 / 23 | 7,471 / 3 |
| no other artefact rule | 2,030 / 23 | 2,713 / 3 |
| repeating within a long-period binary | 19 / **1** | 161 / 3 |
| neither the edge rule nor a same-time rule | 2,200 / **1** | 5,874 / **3** |

- Almost every promoted TCE is on a set-aside star, and almost all of those are deep (2,655 of 2,669 in campaign 1): the stars with more than 20 promoted TCEs are variables whose dips imply a stellar companion. **Condition 3 does most of the work; condition 7 does the rest in campaign 1** (22 of 23 TCEs on stars with more than 4 distinct events or a periodic TCE of 20 d or less).
- 53 promoted TCEs of campaign 2 have no TIC radius and cannot be judged by the stellar-depth rule; none of campaign 1.

### B2. The list: two stars, neither known

| Campaign | TIC | Events (BTJD) | Depth | Duration | Tmag | R★ (R☉), Teff (K) | Companion ≥ (R_Jup) | Second product (sigma) | Known |
|---|---|---|---|---|---|---|---|---|---|
| 1 | 166832381 | 1433.10 (Sector 4) | 46.6 ppt | 6.0 h | 12.97 | 1.13, 6038 | 2.4 | 90 | not known |
| 2 | 386881917 | 3279.60 and 3279.66 (Sector 72; one eclipse found twice), 2556.17 (Sector 46) | 143 ppt, 49 ppt; 58 ppt | 2.4 h, 2.0 h; 14.6 h | 10.06 | 2.66, 7086 | 9.8, 5.8; 6.3 | 717, 183; 27 | not known |

"Not known" means: no match by TIC or within 42 arcsec in ExoFOP TOIs and CTOIs, the NASA Exoplanet Archive (`pscomppars`, `TOI`), `tess_ebs` or VSX on the retrieval dates in the reports' JSON files.

**What the figures show, as read on 2026-12-18. This is a reading, not a check; both stay candidates.**

- **TIC 166832381:** one symmetric dip of about 60 ppt and 6 h, the same in both products, with the background rising by about 0.7 % across it; Sector 31 holds nothing. The implied companion of at least 2.4 Jupiter radii is just above the line, so a grazing eclipse by a low-mass star and a large companion that only just exceeds the limit are both open. Campaign 1's sectors are all among those Hawthorn et al. (2024) used, so this star offers no new baseline.
- **TIC 386881917:** deep, flat-bottomed-looking eclipses in Sectors 46 (about 20 %) and 72 (about 20 %; the data start inside the eclipse, so its ingress is not seen) and a third, about 10 %, near BTJD 3249.5 in Sector 71 that is **not** on the list (a TCE of that event, if promoted, was removed by another rule; not examined). 3279.6 − 3249.5 ≈ 30 d and 3279.6 − 2556.2 = 723.4 d ≈ 24 × 30.1 d, so a period near 30 d (or a fraction of it, if secondary eclipses are unseen) fits the three times. **That is arithmetic on three times, not a fit.** If it holds, this is a long-period eclipsing binary that no catalogue used here lists.

### B3. Validation on campaigns 1 and 2

| | campaign 1 | campaign 2 |
|---|---|---|
| searched stars within 42 arcsec of a known eclipsing binary | 10 (all VSX) | 21 (all VSX) |
| catalogue period at most 20 d | 10 (0.29 to 4.63 d) | 21 (0.24 to 5.35 d) |
| more than 20 d, or no period | **0** | **0** |
| recovered | 0 | 0 |
| missed: no promoted TCE on the star | 8 | 14 |
| missed: set aside | 2 | 5 |
| missed: only periodic TCEs | 0 | 1 |
| missed: the second product does not confirm (best TCE) | 0 | 1 |

- **Every known binary among the 4,000 searched stars has a period under 6 d, and the selection misses all 31, as A5 expected.** Most have no promoted TCE: the search looks for P > 20 d and its detrending window removes much of a short-period signal. The others are set aside as variables.
- **The recovery of long-period binaries cannot be measured on these two campaigns: there is no known one in them.** No `tess_ebs` entry lies within 42 arcsec of any searched star, as expected for a catalogue of 2-minute targets.
- The campaigns on TIKE (4 to 14 and later) give about 25,000 more searched stars. Their reports will say whether any known binary longer than 20 d is among them.

### B4. On TIKE

`bash ~/golge-port/scripts/p3_eb_candidates.sh 4-14` writes the reports of campaigns 4 to 14 (minutes per campaign; one VizieR query per field; figures capped at 40 per campaign). Its last line says that it has finished and that nothing is running. In a series the report is written after each campaign's second look (`scripts/p3_campaign_series.sh`); a failure there is logged and stops nothing. `scripts/tike_pack_back.sh` takes the `eb_candidates` folders.

## Part C. Campaigns 17 to 20 (2026-12-19, the operator's count from TIKE)

Campaigns 17 to 20 gave **41** candidates, against one or two per earlier campaign. All four fields lie in the ecliptic band (|β| < 20°). The operator reads the excess as most likely noise from the band (scattered light, moving objects), not as more binaries. Nothing in the selection changes for it; it is a reading, not a rule.

- From code `e82f712` the table has two more columns: `ecl_lat_deg`, the ecliptic latitude of the star, and `in_ecliptic_band`, whether it lies within `[field_rule] min_abs_ecl_lat_deg` (20°) of the ecliptic. `eb_candidates.json` counts the listed events in the band (`listed_in_ecliptic_band`), and the Turkish summary gives the latitude in its table.
- The campaign 20 report failed with `3c9ee73` ("AttributeError: Can only use .str accessor with string values"). An empty list made the known-object columns numbers, not text. Fixed in `e82f712` (`known_columns`, with `test_an_empty_list_keeps_its_text_columns`). Write it again with `bash scripts/p3_eb_candidates.sh 20`. Reports of 17 to 19 written with `3c9ee73` lack the two columns; `bash scripts/p3_eb_candidates.sh 17-20` writes all four under the new commit, beside the old ones.
