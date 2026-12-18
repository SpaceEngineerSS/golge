# Fields of the campaign queue after campaign 2 (2026-12-06)

**Label of everything these campaigns produce: exploratory, validation incomplete.** Written before any fetch of campaign 3. The rule is the operator's (2026-12-06); the numbers are in `configs/exploratory.toml [field_rule]`, the script is `scripts/p3_campaign_fields.py`, and its output of 2026-12-06T00:50Z is the table below.

## The field rule

1. At least two seasons of QLP sectors, all outside the sectors Hawthorn et al. (2024) used (1-13, 27-39, 42; `configs/selection.toml [novelty] hawthorn_sectors`).
2. |galactic latitude| of at least 15 deg; not in a continuous viewing zone; no overlap with campaigns 1 and 2.
3. At least 600 QLP targets per CCD-sector where possible.
4. Among the qualifying candidates, the fewest CCD-sectors with a recorded "no basis" decision first, then the most sectors.

The campaigns themselves follow the rules of campaign 2: FFI-only by the official target lists, Tmag 10-13.5, about 2,000 stars, the label and the locks, the cap of 20 promoted TCEs per star, the non-regular sector entries excluded (`non_regular_sectors`), bases by the existing policy, the global MAST limit and the 20 GB raw budget.

## How the candidate list was built

Deterministic: the same configuration and the same service answers give the same list. **Not fully offline**, stated plainly: no pointing model is installed, so which sectors cover a position comes from a service.

- **The grid (computed, no service):** field centres every 30 deg in RA at declinations -15 to 75 deg in steps of 15 deg: 84 candidates.
- **Cuts computed without a service:** galactic latitude; the continuous viewing zones (a centre within 12 + 4 deg of an ecliptic pole); ecliptic latitude below -6 deg (the southern survey of Sectors 1-13 and 27-39, all Hawthorn-used: such a field cannot pass rule 1 and was not queried); overlap with (60, -30) radius 4 deg and (120, +20) radius 3 deg; the RA 0/360 boundary, which the TIC box query does not handle.
- **One TESScut sector query per remaining centre** (the query the campaign itself uses) for the (sector, camera, CCD) placements of the centre; the QLP bulk-script page for which sectors have QLP light curves; the sector table for the seasons; the bases directory for recorded decisions. No light curve was read.
- **One filtered TIC query per field that passed rules 1 and 2:** the stars of Tmag 10-13.5 within 1.5 deg. QLP extracts every such star on silicon, so the count stands for the QLP targets of rule 3; the exact number per CCD-sector is known only from a sector's QLP index, which the campaign builds when it draws its targets.
- **Ranking:** rule 4, ties broken by the larger star count, then RA, then Dec. A field overlapping one ranked above it would be skipped (none was).
- **Radius:** the smallest multiple of 0.5 deg expected to hold the 2,000 targets, taking 47 % of the TIC stars as eligible (3,497 of 7,401 in campaign 2), at most 4 deg.

Limits of the table: the placements are those of the field centre, not of every star (a field of 2 to 4 deg reaches neighbouring CCDs and sometimes further sectors); a "no basis" decision is counted only on the centre's CCD-sectors; the eligible count is an expectation, not a measurement.

## Candidates that do not qualify

| Reason | Candidates |
|---|---|
| a QLP sector among the Hawthorn-used sectors | 4 |
| continuous viewing zone | 6 |
| fewer TIC stars in the count radius than the QLP target minimum | 4 |
| fewer than two seasons of QLP sectors | 6 |
| galactic latitude | 18 |
| on the RA 0/360 boundary or at a pole (the TIC box query) | 4 |
| overlaps an earlier campaign | 0 |
| southern survey (Hawthorn-used sectors); not queried | 10 |

## The ranked list

| Rank | RA, Dec (deg) | Gal. lat. | Ecl. lat. | QLP sectors | Sectors | Seasons | Recorded "no basis" | CCD-sectors with a basis / undecided | TIC stars within 1.5 deg | Radius (deg) | Expected eligible |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 330, +75 | +15.8 | +69.7 | 17, 18, 19, 24, 25, 52, 57, 58, 59, 73, 77, 78, 79, 84, 85, 86 | 16 | 7 | 0 | 0 / 16 | 2164 | 2.5 | 2825 |
| 2 | 210, +75 | +41.3 | +69.7 | 14, 15, 20, 21, 22, 40, 41, 47, 48, 53, 60, 74, 75 | 13 | 7 | 0 | 0 / 13 | 966 | 3.5 | 2472 |
| 3 | 270, +45 | +27.5 | +68.4 | 25, 26, 40, 52, 53, 54, 74, 79, 80, 81 | 10 | 5 | 0 | 0 / 10 | 1893 | 2.5 | 2471 |
| 4 | 90, +75 | +22.9 | +51.6 | 19, 20, 26, 40, 53, 59, 60, 73, 79, 86 | 10 | 8 | 0 | 0 / 10 | 1816 | 2.5 | 2371 |
| 5 | 180, +75 | +41.7 | +62.4 | 14, 20, 21, 40, 41, 47, 48, 60, 74, 75 | 10 | 6 | 0 | 0 / 10 | 980 | 3.5 | 2508 |
| 6 | 60, +75 | +16.5 | +52.9 | 19, 25, 26, 52, 53, 59, 73, 79, 86 | 9 | 7 | 0 | 0 / 9 | 2532 | 2.0 | 2116 |
| 7 | 150, +75 | +37.5 | +56.6 | 14, 20, 21, 40, 41, 47, 53, 60, 74 | 9 | 7 | 0 | 0 / 9 | 1087 | 3.0 | 2044 |
| 8 | 120, +75 | +30.6 | +52.9 | 20, 26, 40, 47, 53, 60, 73, 74 | 8 | 7 | 0 | 0 / 8 | 1427 | 3.0 | 2683 |
| 9 | 240, +45 | +48.6 | +63.2 | 23, 24, 25, 50, 51, 77, 78 | 7 | 3 | 0 | 0 / 7 | 934 | 3.5 | 2390 |
| 10 | 210, +60 | +55.1 | +63.4 | 15, 16, 22, 48, 49, 75, 76 | 7 | 4 | 0 | 0 / 7 | 762 | 4.0 | 2547 |
| 11 | 270, +30 | +23.5 | +53.4 | 26, 40, 52, 53, 79, 80 | 6 | 4 | 0 | 0 / 6 | 2500 | 2.0 | 2089 |
| 12 | 60, +30 | -17.2 | +9.2 | 18, 43, 44, 70, 71, 86 | 6 | 4 | 0 | 0 / 6 | 1972 | 2.5 | 2575 |
| 13 | 180, +60 | +56.0 | +52.6 | 14, 15, 21, 41, 48, 75 | 6 | 5 | 0 | 0 / 6 | 750 | 4.0 | 2507 |
| 14 | 210, +45 | +67.5 | +52.1 | 16, 23, 49, 50, 76, 77 | 6 | 4 | 0 | 0 / 6 | 622 | 4.0 | 2079 |
| 15 | 150, +60 | +46.1 | +44.0 | 21, 47, 48, 74, 75 | 5 | 3 | 0 | 0 / 5 | 848 | 3.5 | 2170 |
| 16 | 330, +30 | -19.7 | +39.1 | 15, 56, 82, 83 | 4 | 3 | 0 | 0 / 4 | 2838 | 2.0 | 2371 |
| 17 | 90, +60 | +17.2 | +36.6 | 19, 59, 60, 73 | 4 | 3 | 0 | 0 / 4 | 2462 | 2.0 | 2057 |
| 18 | 120, +60 | +31.7 | +38.5 | 20, 47, 60, 74 | 4 | 4 | 0 | 0 / 4 | 1266 | 3.0 | 2380 |
| 19 | 240, +30 | +48.8 | +49.2 | 24, 25, 51, 78 | 4 | 3 | 0 | 0 / 4 | 881 | 3.5 | 2254 |
| 20 | 270, +15 | +18.0 | +38.4 | 26, 53, 80 | 3 | 3 | 0 | 0 / 3 | 3693 | 2.0 | 3086 |
| 21 | 30, +30 | -30.6 | +16.6 | 17, 58, 85 | 3 | 3 | 0 | 0 / 3 | 1420 | 3.0 | 2670 |
| 22 | 120, +45 | +30.5 | +23.9 | 20, 47, 60 | 3 | 3 | 0 | 0 / 3 | 1319 | 3.0 | 2480 |
| 23 | 150, +15 | +48.4 | +2.6 | 45, 46, 72 | 3 | 3 | 0 | 0 / 3 | 812 | 3.5 | 2078 |
| 24 | 300, +0 | -15.2 | +20.2 | 54, 81 | 2 | 2 | 0 | 0 / 2 | 4809 | 1.5 | 2260 |
| 25 | 330, +15 | -30.8 | +25.4 | 55, 82 | 2 | 2 | 0 | 0 / 2 | 1749 | 2.5 | 2283 |
| 26 | 150, +45 | +51.6 | +30.5 | 21, 48 | 2 | 2 | 0 | 0 / 2 | 758 | 4.0 | 2533 |
| 27 | 210, +0 | +58.3 | +11.5 | 50, 91 | 2 | 2 | 0 | 0 / 2 | 726 | 4.0 | 2426 |
| 28 | 150, +30 | +52.5 | +16.6 | 21, 48 | 2 | 2 | 0 | 0 / 2 | 700 | 4.0 | 2340 |
| 29 | 210, +15 | +70.0 | +25.4 | 23, 50 | 2 | 2 | 0 | 0 / 2 | 646 | 4.0 | 2159 |
| 30 | 30, +45 | -16.2 | +30.5 | 18, 58, 85 | 3 | 3 | 1 | 0 / 2 | 3183 | 2.0 | 2660 |
| 31 | 120, +30 | +27.1 | +9.2 | 20, 44, 45, 46, 47, 60, 71, 72 | 8 | 5 | 2 | 3 / 3 | 1583 | 2.5 | 2067 |

## The choice and the queue

- **campaign-3: (330, +75)**, radius 2.5 deg: rank 1; 16 QLP sectors in 7 seasons, none Hawthorn-used; galactic latitude +15.8 deg, ecliptic latitude +69.7 deg (20.3 deg from the pole, outside the 12 deg zone); 2164 TIC stars within 1.5 deg; no recorded "no basis" decision, 0 of its 16 centre CCD-sectors with a basis.
- **campaign-4: (210, +75)**, radius 3.5 deg: rank 2; 13 QLP sectors in 7 seasons, none Hawthorn-used; galactic latitude +41.3 deg, ecliptic latitude +69.7 deg (20.3 deg from the pole, outside the 12 deg zone); 966 TIC stars within 1.5 deg; no recorded "no basis" decision, 0 of its 13 centre CCD-sectors with a basis.
- **campaign-5: (270, +45)**, radius 2.5 deg: rank 3; 10 QLP sectors in 5 seasons, none Hawthorn-used; galactic latitude +27.5 deg, ecliptic latitude +68.4 deg (21.6 deg from the pole, outside the 12 deg zone); 1893 TIC stars within 1.5 deg; no recorded "no basis" decision, 0 of its 10 centre CCD-sectors with a basis.
- **campaign-6: (90, +75)**, radius 2.5 deg: rank 4; 10 QLP sectors in 8 seasons, none Hawthorn-used; galactic latitude +22.9 deg, ecliptic latitude +51.6 deg (38.4 deg from the pole, outside the 12 deg zone); 1816 TIC stars within 1.5 deg; no recorded "no basis" decision, 0 of its 10 centre CCD-sectors with a basis.
- **Queued behind them, in rank order:** (180, +75) rank 5; (60, +75) rank 6; (150, +75) rank 7; (120, +75) rank 8; (240, +45) rank 9; (210, +60) rank 10. Only campaigns 3 to 6 have a `[fields.campaign-N]` entry; a later one is added from this table when the queue reaches it.

What the rule costs, stated plainly:

- **Rule 4 prefers the most sectors, so the first fields are the largest campaigns.** campaign-3 has 16 sectors against the 5 of campaign 2, whose 2,000 stars took 5.5 h (fetch 1.5 h for 11,456 files, nine bases 2.5 h, search 1.3 h). The fetch and the search grow with the number of star-sectors (about three times), and every QLP CCD-sector with at least 100 campaign stars and no basis gets one (15 to 30 min each; none of the centre CCD-sectors of campaigns 3 and 4 has a basis). **campaign-3 is expected to take most of a day, not a night**; campaign-4 then does not start before the deadline of `[queue] start_deadline_utc`.
- **No field of the list has a recorded "no basis" decision except ranks 30 and 31,** so rule 4 is decided by the number of sectors almost everywhere. Fields without any basis rank the same as fields with all bases: the rule counts refusals, not the bases still to build.
- **High ecliptic latitude.** The first eight fields lie 20 to 38 deg from the ecliptic pole: outside the continuous viewing zone, but observed in 8 to 16 sectors. The search time per star grows slowly with the sector count (`docs/reports/p3-injection-interim.md`: median 7 s for 9-16 sectors); its heavy tail (single stars of hours) is not bounded and is a risk for these campaigns.
- **campaign-4 and (180, +75)** have about 970 TIC stars within 1.5 deg, hence the radius of 3.5 deg: their stars spread over more CCDs.

## The queue under the cost terms (2026-12-09; written before any fetch of campaign 4)

Operator rule of 2026-12-09, added to the rule above: a field may have **at most 8 QLP sectors** and **at most a third of its QLP CCD-sectors at the 30-minute cadence** (Sectors 1 to 26). Reason: the first ranking preferred the most sectors, so campaign 3 has 18 sectors and 24 bases to build, about a day; and of its five 30-minute CCD-sectors decided by 2026-12-06 one got a basis and four had no measurable retention.

**How the list was built.** Offline, by `scripts/p3_campaign_requeue.py` from the candidate table of 2026-12-06 (`<data>/runs/p3_campaign_fields_20261206.json`: the same 84 candidates, their sectors, CCD-sectors, basis decisions and star counts; no new query). Kept: the 31 qualifying fields that meet the two cost terms (`configs/exploratory.toml [field_rule] max_qlp_sectors`, `max_fraction_30min`, `last_30min_sector`); order as before (fewest "no basis" decisions, most sectors, most stars); a field that overlaps campaign 1, 2 or 3, or a field queued above it, is skipped. Output: `<data>/runs/p3_campaign_requeue_20261209.json`. **The counts are those of a field's centre**: the ring of a field can add sectors (campaign 3: 16 at the centre, 18 with the ring), so campaign 4 may be searched in 9 or 10 sectors; the target draw reports the number.

| Place | Field (RA, Dec) | Radius | QLP sectors | CCD-sectors at 30 min | Seasons | TIC stars in 1.5 deg | Rank of 2026-12-06 |
|---|---|---|---|---|---|---|---|
| 1 | 120, +75 | 3.0 | 20, 26, 40, 47, 53, 60, 73, 74 | 2 of 8 | 7 | 1427 | 8 |
| 2 | 270, +30 | 2.0 | 26, 40, 52, 53, 79, 80 | 1 of 6 | 4 | 2500 | 11 |
| 3 | 60, +30 | 2.5 | 18, 43, 44, 70, 71, 86 | 1 of 6 | 4 | 1972 | 12 |
| 4 | 210, +45 | 4.0 | 16, 23, 49, 50, 76, 77 | 2 of 6 | 4 | 622 | 14 |
| 5 | 150, +60 | 3.5 | 21, 47, 48, 74, 75 | 1 of 5 | 3 | 848 | 15 |
| 6 | 330, +30 | 2.0 | 15, 56, 82, 83 | 1 of 4 | 3 | 2838 | 16 |
| 7 | 90, +60 | 2.0 | 19, 59, 60, 73 | 1 of 4 | 3 | 2462 | 17 |
| 8 | 120, +60 | 3.0 | 20, 47, 60, 74 | 1 of 4 | 4 | 1266 | 18 |

Nine more fields follow (2 or 3 sectors each, and the two with recorded "no basis" decisions last); the full list is in the output file.

- **campaign-4 is now (120, +75)**, radius 3.0 deg: 8 QLP sectors in 7 seasons, none Hawthorn-used; galactic latitude +30.6 deg, ecliptic latitude +52.9 deg; no basis exists for any of its CCD-sectors, so 8 or more are to be built (about 10 min each on the development machine). **campaign-5 is (270, +30)** and **campaign-6 is (60, +30)**.
- **The fields named campaign-4, 5 and 6 on 2026-12-06** ((210, +75), (270, +45), (90, +75)) were never drawn and nothing of them was fetched; they fail the cost terms (13, 10 and 10 sectors) and leave the queue. Campaign 3 keeps its field: it is drawn and fetched.
- **Nothing is started by this change.** The queue stays disabled in the configuration (`[queue] enabled = false`); a campaign starts only by the operator's explicit command (`scripts/p3_campaign_continue.sh`).

## Campaigns 7 to 11: two terms added to the ranking (2026-12-12; written before the ranking was run)

**Label: exploratory, validation incomplete.**

Operator instruction of 2026-12-12: five more campaigns (7 to 11) for one unattended run on TIKE, chosen with the existing field rule (novelty included: no Hawthorn-used sector), and two terms added to the ranking from what campaigns 4 to 6 showed. This section was committed before `scripts/p3_campaign_requeue.py` was run with the new terms.

**What campaigns 4 to 6 showed** (operator's readings; their outputs are on TIKE only):

- campaign 5: all three survivors of the triage lay in Sector 26, searched without a basis on two CCDs; campaign 6: Sector 18, camera 1, CCD 4 without a basis, 765 stars.
- campaign 6, at ecliptic latitude +9.2 deg: moving objects (a brightening beside the dip in both products).

**The two terms** (`configs/exploratory.toml [field_rule]`):

1. **Ecliptic latitude.** A field whose centre is nearer the ecliptic than `min_abs_ecl_lat_deg` = 20 deg is ranked after every other field. It is not left out. 20 deg is twice the latitude of campaign 6 plus its radius; that most main-belt orbits are inclined by less is stated from memory and UNVERIFIED.
2. **Share of CCD-sectors expected to have no basis.** For each QLP CCD-sector of the field's centre: 0 if it has a basis, 1 if it has a recorded "no basis" decision, otherwise the share measured for its cadence: **0.75 at the 30-minute cadence** (24 of 32 decided CCD-sectors of Sectors 1 to 26 on the development machine have no basis) and **0.21 at the faster cadences** (29 of 136). The field's share is the mean. In the ranking, "the most sectors" becomes "the most sectors expected to have a basis" (CCD-sectors times one minus the share).

**The order, as before with the two terms in it:** fields at 20 deg and more from the ecliptic first; then the fewest recorded "no basis" decisions; then the most sectors expected to have a basis; then the most TIC stars within 1.5 deg. The cost terms of 2026-12-09 (at most 8 QLP sectors, at most a third at 30 min) and the overlap test stay; campaigns 4, 5 and 6 are now among the fields a new one must not overlap.

**What is known when this is written, stated plainly:**

- The candidate table of 2026-12-06 and its queue of 2026-12-09 (places 4 to 8 above) were in view when the terms were chosen. The terms were not tuned on them, but this is not a blind choice.
- The basis decisions made on TIKE in campaigns 4 to 6 are not on this machine. The states used are those of the development machine; a CCD-sector decided on TIKE counts here as undecided.
- The share is counted at a field's centre. A field with few stars per square degree needs a large radius, its stars spread over more CCDs, and a CCD-sector with fewer than 100 campaign stars gets no basis whatever its cadence (`[bases] min_stars`). The term does not see that; the report gives the radius beside it.
- No new query of the candidates: sectors, CCD-sectors and star counts are those of 2026-12-06. Sectors observed or released since then are not in the table.

## Campaigns 7 to 11: the ranking and the five fields (2026-12-12)

**Label: exploratory, validation incomplete.** Run after the commit of the section above (`5d2ddf9`): `scripts/p3_campaign_requeue.py` on the candidate table of 2026-12-06, offline; output `<data>/runs/p3_campaign_requeue_20261212.json`. 14 fields pass the cost terms and do not overlap campaigns 1 to 6. Then one TESScut sector query at the centre and at eight points on the edge of each of the five fields, of campaign 6's field and of the two fields next in the ranking (72 queries; `<data>/runs/p3_campaign_ring_sectors_20261212.json` and `..._alternates_20261212.json`). Nothing was fetched and no star was drawn.

**The first ten places:**

| Place | Field (RA, Dec) | Ecl. lat. | QLP sectors at the centre | At 30 min | Share without a basis, expected | Sectors with a basis, expected | TIC stars in 1.5 deg |
|---|---|---|---|---|---|---|---|
| 1 | 210, +45 | +52.1 | 16, 23, 49, 50, 76, 77 | 2 of 6 | 0.39 | 3.66 | 622 |
| 2 | 150, +60 | +44.0 | 21, 47, 48, 74, 75 | 1 of 5 | 0.32 | 3.41 | 848 |
| 3 | 330, +30 | +39.1 | 15, 56, 82, 83 | 1 of 4 | 0.34 | 2.62 | 2838 |
| 4 | 90, +60 | +36.6 | 19, 59, 60, 73 | 1 of 4 | 0.34 | 2.62 | 2462 |
| 5 | 120, +60 | +38.5 | 20, 47, 60, 74 | 1 of 4 | 0.34 | 2.62 | 1266 |
| 6 | 270, +15 | +38.4 | 26, 53, 80 | 1 of 3 | 0.39 | 1.83 | 3693 |
| 7 | 120, +45 | +23.9 | 20, 47, 60 | 1 of 3 | 0.39 | 1.83 | 1319 |
| 8 | 300, +0 | +20.2 | 54, 81 | 0 of 2 | 0.21 | 1.58 | 4809 |
| 9 | 330, +15 | +25.4 | 55, 82 | 0 of 2 | 0.21 | 1.58 | 1749 |
| 10 | 30, +45 | +30.5 | 18, 58, 85 | 1 of 3 | 0.47 | 1.58 | 3183 |

Ranked last by the ecliptic term: (150, +15) at +2.6 deg, (30, +30) at +16.6, (210, +0) at +11.5 and (120, +30) at +9.2 deg. The last of these has the most sectors of all (8) and would have been place 1 by the sector count alone, were it not for its two recorded "no basis" decisions. None of the first five has a basis or a decision for any CCD-sector of its centre on this machine: every share above is the cadence rate, nothing more.

**The five fields, with the real sector counts** (centre and ring; this is what `explore-select` will index):

| Campaign | Field (RA, Dec) | Radius (deg) | Gal. lat. | Ecl. lat. | QLP sectors at the centre | Added by the ring | Sectors indexed | At 30 min | Share without a basis, expected (centre) | TIC stars in 1.5 deg | Eligible stars expected |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 7 | 210, +45 | 4.0 | +67.5 | +52.1 | 16, 23, 49, 50, 76, 77 | 22 | **7** | 3 of 7 (16, 22, 23) | 0.39 | 622 | 2079 |
| 8 | 150, +60 | 3.5 | +46.1 | +44.0 | 21, 47, 48, 74, 75 | 14, 20, 40, 41 | **9** | 3 of 9 (14, 20, 21) | 0.32 | 848 | 2170 |
| 9 | 330, +30 | 2.0 | -19.7 | +39.1 | 15, 56, 82, 83 | 16 | **5** | 2 of 5 (15, 16) | 0.34 | 2838 | 2371 |
| 10 | 90, +60 | 2.0 | +17.2 | +36.6 | 19, 59, 60, 73 | 20 | **5** | 2 of 5 (19, 20) | 0.34 | 2462 | 2057 |
| 11 | 120, +60 | 3.0 | +31.7 | +38.5 | 20, 47, 60, 74 | none | **4** | 1 of 4 (20) | 0.34 | 1266 | 2380 |

No sector of any of the five, ring included, is among the Hawthorn-used ones. Every indexed sector has both a QLP and a TESS-SPOC script.

**Expected star counts.** 2,000 are drawn where at least 2,000 are eligible. "Eligible stars expected" is the TIC count scaled to the field's area times 0.47, the eligible share of campaign 2; the shares of campaigns 4 to 6 are on TIKE and were not used. **Campaigns 7 and 10 are expected only 4 and 3 % above the target (2,079 and 2,057): either may come out below 2,000 stars.** Campaign 7 is already at the largest radius the rule allows. A campaign with fewer stars runs as it is; its count is in the first line of its chain log.

**What the real counts change, stated plainly:**

- **Campaign 8 has 9 sectors with its ring, above the limit of 8** that the cost term sets, and 3 of 9 at 30 min. The cost terms are written for the centre's count ("at its centre, as the candidate table counts them"), and by that count the field passes with 5. It is kept, because the rule was fixed before the ranking and the ring was queried after. The four added sectors each touch one or two of the eight edge points, so few stars carry them. If the limit is meant for the real count, campaign 8 has to be replaced by place 6, (270, +15), radius 2.0: 3 sectors at the centre, 5 with the ring (26, 40, 53, 79, 80). That is the operator's decision; it is one `[fields.campaign-8]` entry.
- **With the ring, the 30-minute share is above a third in campaigns 7 (3 of 7), 9 (2 of 5) and 10 (2 of 5).** The added 30-minute sectors (22, 16, 20) touch four, four and three of the nine points: they are not a thin edge. By the experience of campaign 5, the events of those sectors are where false survivors are expected. The triage table now carries `event_basis_state` for exactly this.
- **Campaign 7 (210, +45) is place 1 and the weakest in stars:** 622 TIC stars within 1.5 deg, hence the radius of 4 deg, the stars spread over 12 CCD-sectors (6 at the centre), and a CCD-sector with fewer than 100 campaign stars gets no basis. The ranking does not see this; it was said before the ranking and it applies here.

### Campaign 6: six sectors in the configuration, ten indexed

The comment of `[fields.campaign-6]` gave "QLP sectors 18, 43, 44, 70, 71, 86". Those are the sectors of the field's **centre**, as the candidate table counts them. `explore-select` asks TESScut at the centre and at eight points on the field's edge (`ring = 8`, radius 2.5 deg) and indexes every sector any of them returns. Asked again on 2026-12-12, the ring adds **19, 42, 58 and 59**: ten sectors, as the run on TIKE reported (18 covers six of the nine points, 19 one, 42 two, 58 one, 59 two). The comment was not wrong about the centre and said nothing about the ring; it is corrected in the configuration.

**One of the four is Sector 42, which is among the Hawthorn-used sectors** (`configs/selection.toml [novelty]`). The novelty test of the field rule is made on the centre's sectors, so it did not see it. Stars on that edge of campaign 6 were searched in Sector 42 as well. The first look tags every TCE with `event_outside_hawthorn_sectors` and `star_in_hawthorn_sample`, so the events can be told apart in campaign 6's tables; whether any promoted TCE of campaign 6 lies in Sector 42 can only be read on TIKE. **For campaigns 7 to 11 the ring was checked: no Hawthorn-used sector.** The field rule itself still tests the centre only; a test of the ring belongs in `scripts/p3_campaign_fields.py` the next time candidates are queried.

### The run on TIKE: time, disk, one code version

- **One code version.** `scripts/p3_campaign_series.sh` records the commit of the code when a list of campaigns is first started and refuses to continue that list with another commit (`GOLGE_SERIES_NEW_CODE=1` overrides, and the change is written into the series log). Each chain also runs from a frozen copy of that commit. The search code of this series differs from that of campaigns 4 to 6 in one point: a degenerate mid-time uncertainty is reported as missing (`1c1300b`).
- **Workers.** Four, as before: the settings file on TIKE gives `GOLGE_CHAIN_NIGHT=1` (four workers while 8 GiB of the container's memory are free, two below 3 GiB). Nothing was changed.
- **Time.** Campaigns 4, 5 and 6 took about 5, 4 and 5 hours with 8, 6 and 10 sectors. Campaigns 7 to 11 index 7, 9, 5, 5 and 4 sectors: about **20 hours** together if they behave alike. This is an extrapolation from three runs, and no basis exists for any of their CCD-sectors, so each builds its own.
- **Raw data: bounded by the existing rule.** The raw light-curve files are kept under `[disk] raw_budget_gb` = 20 GB by the fetch and the bases steps themselves: once the raw cache is above the budget, the oldest raw files that can be fetched again (complete manifest entry, matching size) are removed, and nothing else (ADR 0006). A campaign's raw files are about 0.58 MB each (measured on this machine), 6 to 7 GB for five sectors of 2,000 stars; five campaigns pass about 40 GB of raw files through the cache, and **the cache stays at about 20 GB at most** whatever the number of campaigns. After campaigns 4 to 6 it is probably at that size already.
- **What does grow: the tables.** The light-curve tables of a campaign are kept: 1.9 GB for campaign 2 (5 sectors), 0.6 GB for campaign 1 (3 sectors), about 0.4 GB per sector of 2,000 stars; search outputs 0.2 GB, reports 0.1 GB per campaign. For the 30 indexed sectors of campaigns 7 to 11 that is **at most about 13 GB more**, less where a ring sector reaches few stars. No rule bounds this; nothing removes tables.
- **The guard.** A campaign does not start with less than 25 GiB free on the data disk (`[queue] min_free_disk_gb`); its chain then ends "not started", the series logs it and goes on to the next, which meets the same test. **The size of the TIKE home directory is not known here.** The first line of `scripts/p3_campaign_status.sh` prints the free space: before the start it should show 25 GiB plus the 13 GB above.

## The next series: campaigns 12 to 20 (2026-12-17)

**Label: exploratory, validation incomplete.** The operator asked for fifteen fields (campaigns 12 to 26, towards 50,000 stars) with the field rule as it stands after `5d2ddf9`, and for the novelty test to see the ring. Run offline on the candidate table of 2026-12-06 (84 candidates) with `scripts/p3_campaign_requeue.py`; the rings were asked of TESScut on 2026-12-17 (`scripts/p3_campaign_ring_sectors.py`). Outputs: `<data>/runs/p3_campaign_requeue_20261217.json`, `p3_campaign_rings_20261217.json`.

### Nine fields pass the rule, not fifteen

**Stated plainly: after campaigns 1 to 11 the rule leaves nine fields, and four of the nine lie nearer the ecliptic than 20 deg.** The rule was not relaxed. Campaigns 12 to 20 are defined; 21 to 26 are not.

Of the 84 candidates of the grid, 31 qualify before the cost terms; 14 pass the cost terms without overlapping one another; five of those became campaigns 7 to 11. The nine that remain, in the rule's order:

| Campaign | Field (RA, Dec) | Radius (deg) | Gal. lat. | Ecl. lat. | QLP sectors at the centre | Added by the ring | Sectors indexed | At 30 min (share) | Share without a basis, expected (centre) | TIC stars in 1.5 deg | Eligible stars expected |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 12 | 270, +15 | 2.0 | +18.0 | +38.4 | 26, 53, 80 | 40, 79 | **5** | 1 of 5 (0.20): 26 | 0.39 | 3693 | 3086 |
| 13 | 120, +45 | 3.0 | +30.5 | +23.9 | 20, 47, 60 | none | **3** | 1 of 3 (0.33): 20 | 0.39 | 1319 | 2480 |
| 14 | 300, +0 | 1.5 | -15.2 | +20.2 | 54, 81 | none | **2** | 0 of 2 (0.00) | 0.21 | 4809 | 2260 |
| 15 | 330, +15 | 2.5 | -30.8 | +25.4 | 55, 82 | 56 | **3** | 0 of 3 (0.00) | 0.21 | 1749 | 2283 |
| 16 | 30, +45 | 2.0 | -16.2 | +30.5 | 18, 58, 85 | none | **3** | 1 of 3 (0.33): 18 | 0.47 | 3183 | 2660 |
| 17 | 150, +15 | 3.5 | +48.4 | **+2.6** | 45, 46, 72 | none | **3** | 0 of 3 (0.00) | 0.21 | 812 | 2078 |
| 18 | 30, +30 | 3.0 | -30.6 | **+16.6** | 17, 58, 85 | 18 | **4** | 2 of 4 (0.50): 17, 18 | 0.39 | 1420 | 2670 |
| 19 | 210, +0 | 4.0 | +58.3 | **+11.5** | 50, 91 | 23 | **3** | 1 of 3 (0.33): 23 | 0.21 | 726 | 2426 |
| 20 | 120, +30 | 2.5 | +27.1 | **+9.2** | 20, 44, 45, 46, 47, 60, 71, 72 | none | **8** | 1 of 8 (0.13): 20 | 0.40 | 1583 | 2067 |

- "Sectors indexed" is the real count: every regular sector observed at the centre or at one of the eight ring points that has a QLP light-curve script. Every one of them has a TESS-SPOC script as well, except Sector 91 of campaign 19.
- **No sector of any of the nine, ring included, is Hawthorn-used.**
- **Campaigns 17 to 20 are inside the ecliptic band** (+2.6, +16.6, +11.5 and +9.2 deg). The rule ranks such fields last; it does not leave them out. Campaign 6 at +9.2 deg was dominated by moving objects, and the brightening rule adopted since then removed two of its seven false survivors. Whether these four are run at all is for the operator to say between the batches: the first batch of five (12 to 16) is exactly the five fields clear of the band.
- **Campaign 18 has 2 of 4 sectors at 30 min with its ring**, above the third that the cost term allows at the centre (1 of 3). As with campaign 8 before, the rule counts the centre and the field passes; it is said here so that it is not a surprise.
- Campaign 14 lies at ecliptic latitude +20.2 deg, just outside the band, and at galactic latitude -15.2 deg, just outside that limit: the most crowded of the nine (4,809 TIC stars within 1.5 deg).
- Campaigns 17, 19 and 20 are expected 4, 21 and 3 % above the target: 17 and 20 may come out below 2,000 stars.
- Galactic and ecliptic latitudes are those of the candidate table. The fields were not drawn; the star counts are expectations at the eligible share of campaign 2 (0.47).

### What the rule would have to give up to reach fifteen

Counted offline on the same candidate table, without basis states and without ring queries for the added fields (so each number is an upper limit until the rings are asked):

| The rule gives up | Fields that pass, not overlapping campaigns 1 to 11 or one another | Added fields |
|---|---|---|
| nothing (as it stands) | **9** | |
| the limit of 8 QLP sectors (to 12, or none: the same) | 14 | (270, +45), (90, +75), (180, +75), (60, +75), (150, +75): 9 to 10 sectors each, about a day per campaign as campaign 3 |
| the limit of a third at 30 min (to a half, or none: the same) | **16** | (240, +45), (210, +60), (180, +60), (240, +30), (150, +45), (210, +15), (150, +30): 2 to 7 sectors, half or nearly half of them at 30 min |
| both | 21 to 22 | the two lists, and (210, +75) with 13 sectors |

- **Only the 30-minute term reaches fifteen by itself** (16 fields). Its price is the one the term was written for: three of four 30-minute CCD-sectors end without a basis (0.75 measured here), and the events of such sectors are where campaign 5's false survivors came from. (150, +30) of that list is also inside the ecliptic band.
- Not giving up the sector limit costs nothing in fields beyond the five it would add; giving it up costs about a day per campaign.
- **Other ways to more stars that do not touch the rule's tests**, none of them tried: (a) a finer candidate grid than 30 x 15 deg (new TESScut and TIC queries; fields between the present ones that overlap none of them); (b) the four candidates left out for a technical reason, "on the RA 0/360 boundary or at a pole (the TIC box query)", which the cone path added in `0c334f2` could now evaluate; (c) a second draw of 2,000 from fields that hold more eligible stars than were drawn: the nine above are expected to hold 2,067 to 3,086, so there is room for about 1,100 more in campaign 12 and for a few hundred in each of 13, 16, 18 and 19: about 3,000 stars in all, not six campaigns. Of these, (a) is the one that could yield the six missing fields.
- The limits on galactic latitude (18 candidates fail), the continuous viewing zones (6), two seasons (6) and the novelty of the centre (4, plus the southern survey) are the rule's substance and are not listed as options.

### The novelty test now sees the ring

`[field_rule] novelty_ring = 8`: a field is queued only when a ring table holds it and its sectors at the centre and on the ring include no Hawthorn-used sector; a field without a ring entry is not queued ("ring not queried"). The cost terms stay on the centre's count, as written; the ring's real counts are reported beside them. Test: `tests/unit/test_campaign_requeue.py`.

**Campaigns already run, by the same test** (TESScut, 2026-12-12 for 6 to 11, 2026-12-17 for 1 to 5):

| Campaign | Sectors indexed (centre and ring) | Hawthorn-used among them |
|---|---|---|
| 1 | 4, 5, 31, 32 | **all four**: 4, 5 and 31 at the centre, 32 on the ring |
| 2 | 44, 45, 46, 71, 72 | none |
| 3 | 18 sectors | none |
| 4 | 19, 20, 26, 40, 47, 53, 60, 73, 74 | none |
| 5 | 26, 40, 52, 53, 79, 80 | none |
| 6 | 18, 19, 42, 43, 44, 58, 59, 70, 71, 86 | **42**, on the ring only |
| 7 to 11 | 7, 9, 5, 5 and 4 sectors | none |

- **Campaign 1 is the pilot field**, chosen on 2026-12-02 by the first rule (`[field_choice]`), before the field rule and its sector test existed. Its field lies in the southern survey that Hawthorn et al. used; this was known and is why the first look tags every TCE with `event_outside_hawthorn_sectors` and `star_in_hawthorn_sample`. It is not a failure of the ring test, but it is the answer to the question asked.
- **Campaign 6 is the only one the ring test would have changed.** How many of its promoted TCEs name Sector 42 can be read on TIKE with one command, which writes nothing:

```bash
bash ~/golge-port/scripts/p3_campaign_sector_tces.sh 6 42
```

  It reads the campaign's newest triage table and prints the promoted TCEs whose `sectors` column names Sector 42, by kind, how many of them are on set-aside stars, left for review or survivors, and how many are on stars with a TESS-SPOC light curve or of the Hawthorn sample.

### Batches, time and disk

- **The queue** is `[queue] series` (7 to 20) with `batch = 5`. The notebook's prompt offers the next five campaigns of it that are not finished, as the series runner judges it; an empty answer continues where the queue stands. On TIKE, where 7 to 11 are finished, the first prompt offers `12 13 14 15 16`, the second `17 18 19 20`.
- **Time.** Campaigns 7 to 11 indexed 30 sectors and took 22 h 26 min. Campaigns 12 to 16 index 16 sectors and 17 to 20 index 18: roughly half to two thirds of that per batch if they behave alike, less what the fetch step gains (`p3-fetch-step-time.md`). An extrapolation, not a measurement.
- **Disk.** At about 0.4 GB per sector of 2,000 stars the nine campaigns add about 14 GB of tables. See `p3-table-retention-proposal.md` for what could be removed; nothing is removed.
- **Search version.** No file of the search, the detrending, the cotrending, the readers or the fetch differs from `bd55f79`, the code of campaigns 7 to 11 (`git diff bd55f79 -- src configs`: `configs/exploratory.toml`, the second-look module, the raw-cache eviction and one printed line). `configs/exploratory.toml` enters the configuration hash, so the hash recorded with campaigns 12 to 20 differs from that of 7 to 11 although the search reads nothing of what changed.
## The denser candidate grid (2026-12-18)

**Label: exploratory, validation incomplete.** The operator asked for six more fields: query a finer candidate grid without relaxing the rule (option (a) above). Campaigns 17 to 20 are to be run as they are.

**What changed.** Only the grid: `[field_rule] ra_step` 30 -> 15 deg and `dec_step` 15 -> 7.5 deg, 312 centres instead of 84. It holds every centre of the old grid. `earlier_campaigns` now also lists campaigns 12 to 20, so a new field may not overlap them. All tests a field must pass, the cost terms and the ring test are unchanged. `configs/exploratory.toml` enters the configuration hash, so campaigns started after this commit record a new hash although their search reads nothing of what changed.

**Run here** on 2026-12-18 between 07:30Z and about 09:30Z (MAST: TESScut, TIC; the QLP bulk-script page):

1. `scripts/p3_campaign_fields.py` -> `<data>/runs/p3_campaign_fields_20261218.json`. Of 312 centres, 81 fail the galactic latitude, 36 lie in the southern survey, 18 near a continuous viewing zone, 31 overlap an earlier campaign (campaigns 1 to 20), and 7 lie on the RA 0/360 boundary or at a pole; that leaves 139 asked of TESScut. Of those, 16 have a Hawthorn-used QLP sector at the centre, 20 have fewer than two seasons, and 7 have fewer TIC stars than the QLP minimum. **96 qualify before the cost terms.** (The script's own summary line prints 0 for the overlaps: it counts reasons by exact text, and that reason carries the field's coordinates. The count above is from the table.)
2. `scripts/p3_campaign_requeue.py` without rings -> `..._requeue_20261218_a.json`: 47 fields pass the cost terms without overlapping campaigns 1 to 20 or one another.
3. `scripts/p3_campaign_ring_sectors.py` for those 47 (423 TESScut queries) -> `p3_campaign_rings_20261218.json`.
4. `scripts/p3_campaign_requeue.py` with the rings -> `..._requeue_20261218_b.json`. Three are left out for a Hawthorn-used sector on the ring: (165, +0) with 9, 35, 36; (15, +22.5) and (345, +7.5) with 42. No field moved up into the queue without a ring entry, so the queue is final.

### 44 fields pass, 28 of them clear of the ecliptic band

**Stated plainly: the denser grid gives 44 fields that pass the rule as it stands, far more than six.** 28 lie at ecliptic latitude 20 deg or more and 16 inside the band (ranked last, as the rule does). **No campaign is defined from them here.** Which six (or more) become campaigns 21 to 26 is the operator's choice; the rule's order is the table's.

| Queue | Field (RA, Dec) | Radius | Gal. lat. | Ecl. lat. | QLP sectors, centre | Sectors with ring | At 30 min with ring | Eligible expected |
|---|---|---|---|---|---|---|---|---|
| 1 | 270, +37.5 | 2.5 | +25.8 | +60.9 | 7 | 9 | 2 of 9 | 2794 |
| 2 | 165, +67.5 | 3.5 | +46.3 | +53.9 | 7 | **11** | **4 of 11** | 2132 |
| 3 | 195, +60 | 4.0 | +57.1 | +57.8 | 7 | **10** | **5 of 10** | 2276 |
| 4 | 135, +67.5 | 3.5 | +37.0 | +47.7 | 6 | **10** | **4 of 10** | 2500 |
| 5 | 270, +22.5 | 2.0 | +20.9 | +45.9 | 5 | 6 | 1 of 6 | 2505 |
| 6 | 255, +37.5 | 3.0 | +37.4 | +59.7 | 5 | 8 | **3 of 8** | 2436 |
| 7 | 225, +30 | 4.0 | +61.7 | +44.6 | 5 | 6 | 2 of 6 | 2340 |
| 8 | 315, +22.5 | 2.0 | -15.2 | +37.7 | 4 | 5 | **2 of 5** | 3376 |
| 9 | 75, +67.5 | 2.0 | +15.2 | +44.5 | 4 | 7 | 2 of 7 | 2451 |
| 10 | 345, +37.5 | 2.0 | -20.3 | +39.8 | 4 | 5 | 1 of 5 | 2106 |
| 11 | 105, +52.5 | 2.5 | +22.5 | +29.6 | 4 | 4 | 1 of 4 | 2546 |
| 12 | 105, +60 | 2.5 | +24.3 | +37.0 | 4 | 5 | 1 of 5 | 2362 |
| 13 | 105, +67.5 | 2.5 | +25.7 | +44.5 | 4 | **9** | 3 of 9 | 2225 |
| 14 | 330, +22.5 | 2.5 | -25.4 | +32.3 | 3 | 4 | 0 of 4 | 2829 |
| 15 | 105, +45 | 2.5 | +20.2 | +22.2 | 3 | 4 | 1 of 4 | 2871 |
| 16 | 30, +37.5 | 2.5 | -23.4 | +23.6 | 3 | 4 | **2 of 4** | 2766 |
| 17 | 15, +37.5 | 2.5 | -25.3 | +28.5 | 3 | 3 | 1 of 3 | 2499 |
| 18 | 255, +15 | 2.5 | +31.3 | +37.5 | 3 | 3 | 1 of 3 | 2205 |
| 19 | 255, +22.5 | 3.0 | +34.0 | +44.9 | 3 | 4 | **2 of 4** | 2777 |
| 20 | 255, +30 | 3.0 | +36.0 | +52.3 | 3 | 6 | 2 of 6 | 2589 |
| 21 | 15, +30 | 3.0 | -32.8 | +21.7 | 3 | 3 | 1 of 3 | 2523 |
| 22 | 120, +52.5 | 3.0 | +31.4 | +31.2 | 3 | 3 | 1 of 3 | 2384 |
| 23 | 315, +15 | 2.0 | -19.8 | +30.6 | 2 | 2 | 0 of 2 | 2700 |
| 24 | 315, +7.5 | 2.0 | -24.2 | +23.5 | 2 | 3 | 0 of 3 | 2111 |
| 25 | 345, +30 | 2.5 | -27.0 | +33.2 | 2 | 2 | 0 of 2 | 2499 |
| 26 | 345, +22.5 | 3.0 | -33.5 | +26.5 | 2 | 2 | 0 of 2 | 2568 |
| 27 | 165, +52.5 | 4.0 | +57.2 | +41.7 | 2 | 3 | 1 of 3 | 2306 |
| 28 | 15, +45 | 2.0 | -17.8 | +35.2 | 4 | 5 | 1 of 5 | 2272 |
| 29 to 44 | inside the band: (165, +15), (150, +22.5), (135, +15), (135, +22.5), (135, +30), (300, -7.5), (315, +0), (315, -7.5), (180, +7.5), (105, +37.5), (120, +37.5), (195, +7.5), (330, +7.5), (345, +15), (225, -7.5), (195, -7.5) | | | -2.0 to +19.7 | 2 to 5 | 2 to 8 | | 2066 to 3322 |

- **"Sectors with ring"** is the count of regular sectors with a QLP script at the centre or the eight ring points: what `explore-select` would index. **The rule applies the cost terms to the centre**, as before. With the ring, some fields go past a limit (bold): more than 8 sectors for 2, 3, 4 and 13; more than a third at 30 min for 2, 3, 4, 6, 8, 16 and 19. The rule passes them; it is said here so that it is not a surprise (as for campaigns 8 and 18).
- **Neighbours share sectors.** Fields 11, 12, 13, 15 and 22 (RA 105 to 120, Dec +45 to +67.5) share Sectors 20, 47, 60 and often the same cameras. 16, 17, 21 and 28 share 17, 57 and 84. 23 to 26 share 55/56 and 82/83. Their stars do not overlap (the fields are apart by at least the sum of their radii), but their bases do: one CCD-sector basis serves several of them.
- The expected eligible counts use campaign 2's share (0.47), and campaign 14 drew 1,667 where about 2,260 were expected. Read them as upper estimates.
- **The basis states used by the ranking are those on this machine.** The decisions made on TIKE since campaign 4 are not here; the order could change a little with them, and the pass or fail of a field cannot (the states enter only the order).
- Hawthorn-used sectors: none at the centre or on the ring of the 44.

## Queue rules (`configs/exploratory.toml [queue]`, `scripts/p3_campaign_chain.sh`)

- One chain, one lock and one watcher per campaign; campaign N starts when campaign N-1's chain has ended (done or failed with its last line written) and its watcher has written the reports.
- A campaign that has not begun does not start after 2026-12-06 09:00 local time (06:00Z), nor with less than 25 GB free on the data disk; its chain then ends with "not started", and so does every chain queued behind it.
- Each watcher writes the first-look report and the triage into `<data>/previews/campaign-N/` without a session.
