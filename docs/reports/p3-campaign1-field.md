# Exploratory campaign 1: the field

2026-12-02. Label of everything that follows from this choice: **exploratory, validation incomplete**.

## The rule (operator, 2026-12-02)

Among the pilot's six fields outside the continuous viewing zones, take the one with the fewest missing bases among those with |galactic latitude| of at least 15°, at least two seasons and at least 600 QLP targets per CCD-sector. Only if none qualifies, take (150, −45) and flag every output "crowded field". The rule and its numbers are in `configs/exploratory.toml [field_choice]`.

## The table

Computed by `scripts/p3_campaign1_fields.py`. Sectors and CCDs are those of the field centre, from the TESScut record of the pilot stars there (no new query). "QLP sectors" are the sectors with an official QLP bulk script (Sectors 1–104 on 2026-12-02); a basis is "missing" when a QLP CCD-sector has none on disk. Seasons are runs of QLP sectors less than 60 days apart. The star counts are within 1.5° of the centre: TIC stars of Tmag 10–13.5 (one filtered TIC query per field), and those among them that the QLP index of one sector names.

| Field (RA, Dec) | Gal. lat. | QLP sectors | Seasons | Existing bases | Missing bases | TIC stars, 1.5° | QLP stars, 1.5° (sector) | Qualifies |
|---|---|---|---|---|---|---|---|---|
| 200, +40 | +75.8° | 22, 23, 49, 76 | 3 | 0 | 4 | 587 | 587 (S22) | no: 587 < 600 |
| 120, +20 | +23.7° | 44, 45, 46, 71, 72 | 3 | 3 | 2 | 1,852 | 1,574 (S44) | yes |
| 20, +50 | −12.6° | 17, 18, 58, 85 | 3 | 1 | 3 | 3,772 | 3,772 (S58) | no: latitude |
| **60, −30** | **−48.8°** | **4, 5, 31** | **2** | **2** | **1** | 918 | **705 (S5)** | **yes** |
| 150, −45 | +8.0° | 9, 36, 62, 63, 89, 90, 99 | 5 | 5 | 2 | 6,776 | 5,782 (S62) | no: latitude |
| 330, −40 | −52.5° | 1, 28, 68, 95 | 4 | 1 | 3 | 1,072 | 1,065 (S95) | yes |

Notes on the table:
- (60, −30) was also observed in Sectors 105–108 and (330, −40) in 105–106; QLP has no bulk script for them yet, and TESS-SPOC scripts end at Sector 86. (120, +20) was observed in the non-regular entry 1751, which QLP does not cover.
- In Sector 71 the pilot stars of (120, +20) lie on two CCDs; the table counts the CCD with most of them.
- The 600-star test is applied to the QLP stars within 1.5° in the one sector counted, as a lower bound on the QLP targets of the field's CCD-sector.

## The choice

**(60, −30)**: three fields qualify, with 1, 2 and 3 missing bases; (60, −30) has the fewest. No flag.

What this field costs, stated plainly:
- **Three or four sectors in two seasons only** (Sectors 4 and 5 in 2018, 31 and, for the eastern part, 32 in 2020). A duo needs one transit in each season; a third transit that would turn a duo into a period is unlikely to be in the data. (150, −45) has five seasons and would have given far more duo and periodic coverage, at 8° from the galactic plane.
- **Few stars near the centre.** 918 TIC stars of Tmag 10–13.5 lie within 1.5°, and the two existing bases drew 1,320 basis and retention stars from the same area, which are held out. Only 24 eligible stars are left within 1.5°, so the field is widened to a radius of 4° (`[field] radius_deg`). At that size the field leaves single CCDs: Sector 5 covers only its eastern part (and partly on camera 3), Sector 32 only its eastern edge.
- **Bases.** Sector 4 (camera 2, CCD 2) has no basis and is built before the search; CCD-sectors reached only by the widened field get a basis when at least 100 campaign stars are searched there (`[bases] min_stars`), and stay uncotrended, with the uncotrended thresholds, otherwise. Targets cannot be basis stars: the basis code excludes every campaign star, and basis and retention stars are excluded from the targets.

## The targets

`golge explore-select`, 2026-12-02: 6,353 TIC stars of Tmag 10-13.5 lie within 4 deg. Not eligible: 964 giants, 106 not usable TIC stars, 580 not FFI-only by the official target lists, 621 held out (validation, basis or retention stars), 83 with light curves in one season only. **3,999 are eligible; 2,000 are drawn at random** (seed in `[targets]`). Their light curves: 8,698 files (5,458 QLP, 3,240 TESS-SPOC) in Sectors 4, 5, 31 and 32. TGLC is not fetched.

The draw is the first 2,000 of a fixed random order of the eligible stars, so a larger number later would contain these 2,000.

## A gap in the field rule, and campaign 2 (operator, 2026-12-02)

**The gap.** The rule above ranks fields by galactic latitude, seasons, QLP star count and missing bases. It does not ask whether the field's baselines are new. (60, -30) has QLP light curves in Sectors 4, 5, 31 and 32 only, and every one of them is among the sectors Hawthorn et al. (2024) used (Sectors 1-13 and 27-39, with 42; `configs/selection.toml [novelty] hawthorn_sectors`). Novelty axis 3 of ADR 0001, a baseline they could not have, is therefore empty for the whole of campaign 1.

**Decision.**
- **Campaign 1 stays at 2,000 stars** and is not expanded. It runs as the end-to-end shake-down of the fetch path, the bases, the search and the first-look report.
- **Campaign 2** is added where the baselines are new: field **(120, +20)**, northern sky, galactic latitude +23.7 deg; Sectors 44, 45, 46 (late 2021), 71 and 72 (late 2023), none in the Hawthorn-used set, three seasons by the table above. Three bases exist (Sectors 44, 45, 46); those of Sectors 71 and 72 are built first, through the indexed path, and the same 100-star rule decides the CCD-sectors of the field's edge.
- **Same rules as campaign 1:** FFI-only by the official target lists, Tmag 10-13.5, about 2,000 stars, the same label and locks, the same cap of 20 promoted TCEs per star, the same first-look report (`previews/campaign-2/`).
- **Radius 3 deg** (`[fields.campaign-2]`). The three existing bases hold out the stars near the centre: 223 eligible stars lie within 1.5 deg, 1,034 within 2 deg, 2,230 within 2.5 deg and 3,695 within 3 deg (counted in Sector 44 before the two-season test). The final counts are in the chain's log line of `explore-select` and in the journal.
- **Sequence.** Campaign 2 has its own directory, lock, chain (`scripts/p3_campaign2_chain.sh`) and watcher. Its target draw and fetch start when campaign 1's fetch has ended; its bases wait for campaign 1's bases step, its search for the end of campaign 1's chain.
- **Novelty tags in both first-look reports.** Every promoted TCE carries `event_outside_hawthorn_sectors` (one of its sectors is outside the Hawthorn-used set: axis 3 at the level of the event), `star_has_tess_spoc` (the star has a TESS-SPOC light curve, the product of their sample) and `star_in_hawthorn_sample` (it has one in a sector they used, or is one of their candidates).

